import Foundation

// The log format deliberately accepts only fixed route names, byte counts and JSON field names.
// Never pass a raw URL, header, JSON value, error description or media body to the sink.
struct APILog {
    static func route(_ path: String) -> String {
        let path = String(path.prefix(while: { $0 != "?" }))
        switch path {
        case "effect-catalog", "paypal/config", "auth/session", "auth/logout", "wallet",
             "uploads/images", "video-tasks", "users/me", "users/me/deletion-policy",
             "users/me/deletion-request":
            return "/api/v1/app/" + path
        default:
            if path.hasPrefix("video-tasks/"), path.dropFirst("video-tasks/".count).split(separator: "/").count == 1 {
                return "/api/v1/app/video-tasks/:id"
            }
            if path.hasPrefix("video-tasks/"), path.hasSuffix("/download"),
               path.dropFirst("video-tasks/".count).split(separator: "/").count == 2 {
                return "/api/v1/app/video-tasks/:id/download"
            }
            return "/api/v1/app/[redacted]"
        }
    }
    static func requestSummary(_ body: Data?, contentType: String) -> String {
        guard let body else { return "none" }
        return "\(contentType.hasPrefix("multipart/") ? "multipart" : "json") \(body.count)B"
    }
    static func responseSummary(_ data: Data) -> String {
        guard data.count <= 16 * 1024 else { return "\(data.count)B" }
        guard let object = try? JSONSerialization.jsonObject(with: data),
              let fields = object as? [String: Any] else { return "\(data.count)B" }
        let allowed: Set<String> = ["categories", "balance", "items", "tasks", "total", "status",
                                    "region_allowed", "uploads_enabled", "generation_enabled", "detail"]
        let names = fields.keys.filter { allowed.contains($0) }.sorted().joined(separator: ",")
        return names.isEmpty ? "json \(data.count)B" : "json \(data.count)B fields=[\(names)]"
    }
    static func errorCode(_ error: Error) -> String {
        if error is CancellationError { return "cancelled" }
        if let error = error as? URLError { return "URL(\(error.code.rawValue))" }
        return "transport failure"
    }
    static func line(id: String, environment: String, method: String, path: String, attempt: Int,
                     started: Date, status: Int? = nil, error: String? = nil,
                     request: String, response: String) -> String {
        let milliseconds = max(0, Int(Date().timeIntervalSince(started) * 1_000))
        let speed: String
        if error != nil || !(200..<300).contains(status ?? 0) { speed = "verySlow" }
        else if milliseconds <= 300 { speed = "fast" }
        else if milliseconds <= 800 { speed = "normal" }
        else if milliseconds <= 1_500 { speed = "slow" }
        else { speed = "verySlow" }
        let result = status.map(String.init) ?? (error ?? "no HTTP response")
        return "[Vireal API] \(Date().formatted(.iso8601)) env=\(environment) id=\(id) attempt=\(attempt) \(method) \(route(path)) status=\(result) \(milliseconds)ms \(speed) request=\(request) response=\(response)"
    }
}

@MainActor protocol VirealAPI: AnyObject, Sendable {
    func catalog() async throws -> Catalog
    func availability() async throws -> Availability
    func initializeSession() async throws -> AppSession
    func wallet() async throws -> Wallet
    func upload(_ jpeg: Data, effectId: String) async throws -> UploadedImage
    func uploadStatus(id: String) async throws -> UploadedImage
    func createTask(_ request: GenerationRequest, key: String) async throws -> VideoTask
    func tasks(skip: Int) async throws -> TaskPage
    func task(id: String) async throws -> VideoTask
    func download(id: String) async throws -> URL
    func deleteTask(id: String) async throws
    func logout() async throws
    func rename(_ nickname: String) async throws -> AppUser
    func accountDeletionPolicy() async throws -> AccountDeletionPolicy
    func accountDeletionRequest() async throws -> AccountDeletionRequest?
    func requestAccountDeletion() async throws -> AccountDeletionRequest
    func publicURL(_ path: String?) -> URL?
}

final class APIRedirectPolicy: NSObject, URLSessionTaskDelegate, Sendable {
    func urlSession(_ session: URLSession, task: URLSessionTask, willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest, completionHandler: @escaping @Sendable (URLRequest?) -> Void) {
        let original = task.originalRequest?.url
        let next = request.url
        let safe = original?.scheme == "https" && next?.scheme == "https" && original?.host == next?.host && original?.port == next?.port
        completionHandler(safe ? request : nil)
    }
}

@MainActor final class HTTPAPI: VirealAPI {
    let origin: URL
    private let auth: any Authentication
    private let session: URLSession
    private let logSink: (String) -> Void

    init(origin: URL, auth: any Authentication, session: URLSession? = nil,
         logSink: @escaping (String) -> Void = { Swift.print($0) }) {
        self.origin = origin; self.auth = auth
        self.logSink = logSink
        let configuration = URLSessionConfiguration.ephemeral
        configuration.timeoutIntervalForRequest = 30
        configuration.timeoutIntervalForResource = 180
        configuration.urlCache = nil
        configuration.httpCookieStorage = nil
        self.session = session ?? URLSession(configuration: configuration, delegate: APIRedirectPolicy(), delegateQueue: nil)
    }
    func publicURL(_ path: String?) -> URL? {
        guard let path, let url = URL(string: path, relativeTo: origin)?.absoluteURL,
              url.scheme == "https", url.user == nil, url.password == nil else { return nil }
        return url
    }
    private func endpoint(_ path: String) -> URL {
        // All path components here are server UUIDs or fixed literals, never media URLs.
        URL(string: "/api/v1/app/" + path, relativeTo: origin)!.absoluteURL
    }
    private func error(data: Data, response: HTTPURLResponse) -> ClientError {
        let payload = try? JSONSerialization.jsonObject(with: data) as? [String: Any]
        let detail = payload?["detail"] as? String
        return .backend(response.statusCode, detail ?? "服务暂不可用（\(response.statusCode)），请稍后重试。")
    }
    private var logEnvironment: String {
        switch origin.host {
        case AppEnvironment.staging.apiHost: "staging"
        case AppEnvironment.production.apiHost: "production"
        default: "custom"
        }
    }
    private func log(id: String, method: String, path: String, attempt: Int, started: Date,
                     status: Int? = nil, error: String? = nil, request: String, response: String) {
        #if DEBUG
        logSink(APILog.line(id: id, environment: logEnvironment, method: method, path: path,
                            attempt: attempt, started: started, status: status, error: error,
                            request: request, response: response))
        #endif
    }
    private func data(_ path: String, method: String = "GET", body: Data? = nil,
                      contentType: String = "application/json", authenticated: Bool = true, key: String? = nil) async throws -> Data {
        let owner = authenticated ? auth.sessionID : nil
        if authenticated && owner == nil { throw ClientError.signedOut }
        let logID = String(UUID().uuidString.prefix(8))
        for attempt in 0...1 {
            var request = URLRequest(url: endpoint(path))
            request.httpMethod = method
            request.httpBody = body
            request.setValue("application/json", forHTTPHeaderField: "Accept")
            request.setValue("Vireal-iOS/0.1", forHTTPHeaderField: "User-Agent")
            if body != nil { request.setValue(contentType, forHTTPHeaderField: "Content-Type") }
            if let key { request.setValue(key, forHTTPHeaderField: "Idempotency-Key") }
            if authenticated {
                request.setValue("Bearer \(try await auth.token(forceRefresh: attempt > 0))", forHTTPHeaderField: "Authorization")
                guard owner == auth.sessionID else { throw ClientError.sessionChanged }
            }
            let started = Date()
            let data: Data
            let rawResponse: URLResponse
            do {
                (data, rawResponse) = try await session.data(for: request)
                log(id: logID, method: method, path: path, attempt: attempt + 1, started: started,
                    status: (rawResponse as? HTTPURLResponse)?.statusCode,
                    request: APILog.requestSummary(body, contentType: contentType),
                    response: APILog.responseSummary(data))
            } catch {
                log(id: logID, method: method, path: path, attempt: attempt + 1, started: started,
                    error: APILog.errorCode(error), request: APILog.requestSummary(body, contentType: contentType),
                    response: "none")
                throw error
            }
            try Task.checkCancellation()
            guard !authenticated || owner == auth.sessionID else { throw ClientError.sessionChanged }
            guard let response = rawResponse as? HTTPURLResponse else { throw ClientError.invalidMedia }
            if (200..<300).contains(response.statusCode) { return data }
            let failure = error(data: data, response: response)
            if authenticated && attempt == 0 && failure.canRefreshToken { continue }
            throw failure
        }
        throw ClientError.signedOut
    }
    private func get<T: Decodable>(_ path: String, authenticated: Bool = true) async throws -> T {
        try JSONCoding.decoder().decode(T.self, from: await data(path, authenticated: authenticated))
    }
    func catalog() async throws -> Catalog { try await get("effect-catalog", authenticated: false) }
    func availability() async throws -> Availability { try await get("paypal/config", authenticated: auth.sessionID != nil) }
    func initializeSession() async throws -> AppSession {
        try JSONCoding.decoder().decode(AppSession.self, from: await data("auth/session", method: "POST"))
    }
    func wallet() async throws -> Wallet { try await get("wallet") }
    func upload(_ jpeg: Data, effectId: String) async throws -> UploadedImage {
        guard jpeg.count <= 5 * 1024 * 1024 else { throw ClientError.photoTooLarge }
        let boundary = "Vireal-" + UUID().uuidString
        var body = Data("--\(boundary)\r\nContent-Disposition: form-data; name=\"rights_confirmed\"\r\n\r\ntrue\r\n--\(boundary)\r\nContent-Disposition: form-data; name=\"effect_id\"\r\n\r\n\(effectId)\r\n--\(boundary)\r\nContent-Disposition: form-data; name=\"file\"; filename=\"photo.jpg\"\r\nContent-Type: image/jpeg\r\n\r\n".utf8)
        body.append(jpeg); body.append(Data("\r\n--\(boundary)--\r\n".utf8))
        return try JSONCoding.decoder().decode(UploadedImage.self, from: await data("uploads/images", method: "POST", body: body, contentType: "multipart/form-data; boundary=\(boundary)"))
    }
    func uploadStatus(id: String) async throws -> UploadedImage { try await get("uploads/\(id)") }
    func createTask(_ request: GenerationRequest, key: String) async throws -> VideoTask {
        let body = try JSONCoding.encoder().encode(request)
        return try JSONCoding.decoder().decode(VideoTask.self, from: await data("video-tasks", method: "POST", body: body, key: key))
    }
    func tasks(skip: Int) async throws -> TaskPage { try await get("video-tasks?skip=\(max(0, skip))&limit=50") }
    func task(id: String) async throws -> VideoTask { try await get("video-tasks/\(id)") }
    func deleteTask(id: String) async throws { _ = try await data("video-tasks/\(id)", method: "DELETE") }
    func logout() async throws { _ = try await data("auth/logout", method: "POST") }
    func rename(_ nickname: String) async throws -> AppUser {
        struct Body: Encodable { let nickname: String }
        return try JSONCoding.decoder().decode(AppUser.self, from: await data("users/me", method: "PATCH", body: JSONCoding.encoder().encode(Body(nickname: nickname))))
    }
    func accountDeletionPolicy() async throws -> AccountDeletionPolicy {
        try await get("users/me/deletion-policy")
    }
    func accountDeletionRequest() async throws -> AccountDeletionRequest? {
        do { return try await get("users/me/deletion-request") }
        catch ClientError.backend(404, _) { return nil }
    }
    func requestAccountDeletion() async throws -> AccountDeletionRequest {
        struct Body: Encodable { let confirm: Bool }
        let body = try JSONCoding.encoder().encode(Body(confirm: true))
        return try JSONCoding.decoder().decode(AccountDeletionRequest.self,
            from: await data("users/me/deletion-request", method: "POST", body: body))
    }
    func download(id: String) async throws -> URL {
        let owner = auth.sessionID
        guard owner != nil else { throw ClientError.signedOut }
        let logID = String(UUID().uuidString.prefix(8))
        var request = URLRequest(url: endpoint("video-tasks/\(id)/download"))
        request.setValue("Vireal-iOS/0.1", forHTTPHeaderField: "User-Agent")
        request.setValue("Bearer \(try await auth.token(forceRefresh: false))", forHTTPHeaderField: "Authorization")
        guard owner == auth.sessionID else { throw ClientError.sessionChanged }
        let started = Date()
        let temporary: URL
        let raw: URLResponse
        do {
            (temporary, raw) = try await session.download(for: request)
        } catch {
            log(id: logID, method: "GET", path: "video-tasks/\(id)/download",
                attempt: 1, started: started, error: APILog.errorCode(error), request: "none", response: "none")
            throw error
        }
        defer { try? FileManager.default.removeItem(at: temporary) }
        let status = (raw as? HTTPURLResponse)?.statusCode
        let errorBody = status.map({ (200..<300).contains($0) }) == false ? (try? Data(contentsOf: temporary)) : nil
        let responseSummary: String
        if let errorBody {
            responseSummary = APILog.responseSummary(errorBody)
        } else {
            let bytes = (try? temporary.resourceValues(forKeys: [.fileSizeKey]).fileSize) ?? 0
            responseSummary = "video \(bytes)B"
        }
        log(id: logID, method: "GET", path: "video-tasks/\(id)/download",
            attempt: 1, started: started, status: status, request: "none", response: responseSummary)
        guard owner == auth.sessionID else { throw ClientError.sessionChanged }
        try Task.checkCancellation()
        guard let response = raw as? HTTPURLResponse else { throw ClientError.invalidMedia }
        guard (200..<300).contains(response.statusCode) else {
            throw error(data: errorBody ?? Data(), response: response)
        }
        guard response.mimeType == "video/mp4" else { throw ClientError.invalidMedia }
        let directory = FileManager.default.temporaryDirectory.appendingPathComponent("VirealMedia", isDirectory: true)
        try FileManager.default.createDirectory(at: directory, withIntermediateDirectories: true)
        let destination = directory.appendingPathComponent(UUID().uuidString + ".mp4")
        try FileManager.default.moveItem(at: temporary, to: destination)
        try FileManager.default.setAttributes([.protectionKey: FileProtectionType.complete], ofItemAtPath: destination.path)
        return destination
    }
}
