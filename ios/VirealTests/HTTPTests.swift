import XCTest
import os
@testable import Vireal

private struct StubState: Sendable {
    var replies: [(Int, Data)] = []
    var requests: [URLRequest] = []
    var contentType = "application/json"
    var failWithTimeout = false
}
// URLProtocol's inherited unchecked conformance is restated; added state is lock-protected.
private final class StubProtocol: URLProtocol, @unchecked Sendable {
    static let state = OSAllocatedUnfairLock(initialState: StubState())
    override class func canInit(with request: URLRequest) -> Bool { true }
    override class func canonicalRequest(for request: URLRequest) -> URLRequest { request }
    override func startLoading() {
        let (reply, contentType, failWithTimeout) = Self.state.withLock { state in
            state.requests.append(request)
            return (state.replies.isEmpty ? (500, Data()) : state.replies.removeFirst(), state.contentType, state.failWithTimeout)
        }
        if failWithTimeout {
            client?.urlProtocol(self, didFailWithError: URLError(.timedOut))
            return
        }
        let response = HTTPURLResponse(url: request.url!, statusCode: reply.0, httpVersion: "HTTP/1.1", headerFields: ["Content-Type":contentType])!
        client?.urlProtocol(self, didReceive: response, cacheStoragePolicy: .notAllowed)
        client?.urlProtocol(self, didLoad: reply.1)
        client?.urlProtocolDidFinishLoading(self)
    }
    override func stopLoading() { }
}

@MainActor final class HTTPTests: XCTestCase {
    private func api(replies: [(Int, String)], logSink: @escaping (String) -> Void = { _ in }) async throws -> HTTPAPI {
        StubProtocol.state.withLock { $0 = StubState(replies: replies.map { ($0.0, Data($0.1.utf8)) }) }
        let auth = FixtureAuthentication(); try await auth.verifyCode("123456")
        let config = URLSessionConfiguration.ephemeral; config.protocolClasses = [StubProtocol.self]
        return HTTPAPI(origin: URL(string: "https://api.example.test")!, auth: auth,
                       session: URLSession(configuration: config), logSink: logSink)
    }
    func testPublicCatalogDoesNotSendBearer() async throws {
        let api = try await api(replies: [(200, #"{"categories":[]}"#)])
        _ = try await api.catalog()
        let requests = StubProtocol.state.withLock { $0.requests }
        XCTAssertEqual(requests.count, 1); XCTAssertNil(requests[0].value(forHTTPHeaderField: "Authorization"))
        XCTAssertEqual(requests[0].value(forHTTPHeaderField: "User-Agent"), "Vireal-iOS/0.1")
    }
    func testRegistrationClosedIsNotRetried() async throws {
        let api = try await api(replies: [(403, #"{"detail":"Registration is not yet open"}"#)])
        do { _ = try await api.initializeSession(); XCTFail("Expected closed registration") }
        catch { XCTAssertFalse((error as? ClientError)?.isAuthenticationFailure ?? true) }
        XCTAssertEqual(StubProtocol.state.withLock { $0.requests.count }, 1)
    }
    func testAccountDeletionRequiresExplicitPostAndKeepsRequestPending() async throws {
        let receipt = #"{"id":"request-1","status":"requested","retention_notice":"Payment records may be retained.","requested_at":"2026-12-12T00:00:00Z","due_at":"2026-12-26T00:00:00Z","completed_at":null}"#
        let api = try await api(replies: [
            (404, #"{"detail":"Account deletion request not found"}"#),
            (200, #"{"processing_days":14,"retention_notice":"Payment records may be retained."}"#),
            (200, receipt),
        ])
        let previous = try await api.accountDeletionRequest()
        XCTAssertNil(previous)
        let policy = try await api.accountDeletionPolicy()
        XCTAssertEqual(policy.processingDays, 14)
        let request = try await api.requestAccountDeletion()
        XCTAssertEqual(request.status, "requested")
        XCTAssertNil(request.completedAt)
        let sent = StubProtocol.state.withLock { $0.requests }
        XCTAssertEqual(sent.map { $0.httpMethod }, ["GET", "GET", "POST"])
        XCTAssertTrue(sent[2].url?.path.hasSuffix("/users/me/deletion-request") == true)
        if let body = sent[2].httpBody {
            let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: body) as? [String: Any])
            XCTAssertEqual(fields["confirm"] as? Bool, true)
        }
    }
    func testCredentialRefreshRetriesWithSameBodyAndIdempotencyKey() async throws {
        let result = #"{"id":"task-1","status":"pending","effect_title":null,"duration":5,"expires_at":"2027-01-01T00:00:00Z"}"#
        let api = try await api(replies: [(403, #"{"detail":"Could not validate app credentials"}"#), (202, result)])
        let request = GenerationRequest(effectId: "e", variantId: "v", uploadIds: ["u"])
        let task = try await api.createTask(request, key: "immutable-key")
        XCTAssertEqual(task.id, "task-1")
        let sent = StubProtocol.state.withLock { $0.requests }
        XCTAssertEqual(sent.count, 2)
        XCTAssertEqual(sent.map { $0.value(forHTTPHeaderField: "Idempotency-Key") }, ["immutable-key", "immutable-key"])
        // URLSession may stream the body in URLProtocol; confirm wire keys when accessible.
        if let data = sent[0].httpBody {
            let fields = try XCTUnwrap(JSONSerialization.jsonObject(with: data) as? [String: Any])
            XCTAssertEqual(fields["effect_id"] as? String, "e")
            XCTAssertNil(fields["coin_cost"])
        }
    }
    func testUploadIsMultipartAndNeverAutoRetriesServerError() async throws {
        let api = try await api(replies: [(503, #"{"detail":"Storage unavailable"}"#)])
        do { _ = try await api.upload(Data([1,2,3]), effectId: "22222222-2222-4222-8222-222222222222"); XCTFail("Expected upload error") } catch { }
        let sent = StubProtocol.state.withLock { $0.requests }
        XCTAssertEqual(sent.count,1)
        XCTAssertTrue(sent[0].value(forHTTPHeaderField: "Content-Type")?.hasPrefix("multipart/form-data; boundary=") == true)
    }
    func testLogsRedactResponseValuesAndPrivateRouteComponents() async throws {
        let logs = OSAllocatedUnfairLock(initialState: [String]())
        let api = try await api(replies: [(403, #"{"detail":"secret@example.com token-value"}"#)],
                                logSink: { line in logs.withLock { $0.append(line) } })
        do { _ = try await api.deleteTask(id: "private-task-id"); XCTFail("Expected error") } catch { }
        let line = try XCTUnwrap(logs.withLock { $0.first })
        XCTAssertTrue(line.contains("DELETE /api/v1/app/video-tasks/:id status=403"))
        XCTAssertTrue(line.contains("fields=[detail]"))
        XCTAssertFalse(line.contains("private-task-id"))
        XCTAssertFalse(line.contains("secret@example.com"))
        XCTAssertFalse(line.contains("token-value"))
        XCTAssertFalse(line.contains("Bearer"))
    }
    func testLogsBothRefreshAttemptsWithSameRequestID() async throws {
        let logs = OSAllocatedUnfairLock(initialState: [String]())
        let result = #"{"id":"private-task-id","status":"pending","effect_title":null,"duration":5,"expires_at":"2027-01-01T00:00:00Z"}"#
        let api = try await api(replies: [(403, #"{"detail":"Could not validate app credentials"}"#), (202, result)],
                                logSink: { line in logs.withLock { $0.append(line) } })
        _ = try await api.createTask(.init(effectId: "secret-effect", variantId: "variant", uploadIds: ["upload"]), key: "private-key")
        let lines = logs.withLock { $0 }
        XCTAssertEqual(lines.count, 2)
        XCTAssertTrue(lines[0].contains("attempt=1"))
        XCTAssertTrue(lines[1].contains("attempt=2"))
        let ids = lines.compactMap { $0.split(separator: " ").first(where: { $0.hasPrefix("id=") }) }
        XCTAssertEqual(ids.count, 2)
        XCTAssertEqual(ids[0], ids[1])
        for line in lines {
            XCTAssertFalse(line.contains("private-key"))
            XCTAssertFalse(line.contains("secret-effect"))
            XCTAssertFalse(line.contains("private-task-id"))
        }
    }
    func testLogsTimeoutWithoutLeakingURLOrToken() async throws {
        let logs = OSAllocatedUnfairLock(initialState: [String]())
        let api = try await api(replies: [], logSink: { line in logs.withLock { $0.append(line) } })
        StubProtocol.state.withLock { $0.failWithTimeout = true }
        do { _ = try await api.catalog(); XCTFail("Expected timeout") } catch { }
        let line = try XCTUnwrap(logs.withLock { $0.first })
        XCTAssertTrue(line.contains("status=URL(-1001)"))
        XCTAssertTrue(line.contains("response=none"))
        XCTAssertFalse(line.contains("api.example.test"))
    }
    func testDownloadLogContainsOnlyBytesAndRedactedRoute() async throws {
        let logs = OSAllocatedUnfairLock(initialState: [String]())
        let api = try await api(replies: [], logSink: { line in logs.withLock { $0.append(line) } })
        StubProtocol.state.withLock {
            $0.replies = [(200, Data([0, 1, 2, 3]))]
            $0.contentType = "video/mp4"
        }
        let file = try await api.download(id: "private-video-id")
        defer { try? FileManager.default.removeItem(at: file) }
        let line = try XCTUnwrap(logs.withLock { $0.first })
        XCTAssertTrue(line.contains("/api/v1/app/video-tasks/:id/download status=200"))
        XCTAssertTrue(line.contains("response=video 4B"))
        XCTAssertFalse(line.contains("private-video-id"))
    }
}
