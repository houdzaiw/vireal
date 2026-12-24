import UIKit
import SafariServices

@MainActor final class AccountController: StackController {
    private let state: AppState
    private weak var coordinator: AppCoordinator?
    init(state: AppState, coordinator: AppCoordinator) { self.state = state; self.coordinator = coordinator; super.init(nibName: nil, bundle: nil) }
    required init?(coder: NSCoder) { fatalError("Programmatic UI") }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "我的"
        NotificationCenter.default.addObserver(self, selector: #selector(render), name: AppState.didChange, object: state)
    }
    override func viewWillAppear(_ animated: Bool) {
        super.viewWillAppear(animated); render()
        work = Task { [weak self] in
            guard let self else { return }
            let signedIn = state.user != nil
            do {
                if !signedIn { try await state.refreshPublicAvailability() }
                else { try await state.refreshAccount() }
            } catch { if signedIn { showError(error, state: state) } }
        }
    }
    @objc private func render() {
        clear()
        if let user = state.user {
            add(user.nickname ?? "灵感创作者", style: .title1); add(user.identity?.email ?? "已登录账户", color: Theme.muted)
            add("我的金币 · ✦ \(state.wallet?.balance.description ?? "—")", style: .title2)
            stack.addArrangedSubview(Theme.button("金币明细", primary: false, id: "account.wallet") { [weak self] in
                guard let self else { return }
                let destination = WalletController(state: state)
                destination.hidesBottomBarWhenPushed = true
                navigationController?.pushViewController(destination, animated: true)
            })
            stack.addArrangedSubview(Theme.button("修改昵称", primary: false, id: "account.rename") { [weak self] in self?.rename() })
            stack.addArrangedSubview(Theme.button("退出当前账户", primary: false, id: "account.logout") { [weak self] in self?.logout() })
            stack.addArrangedSubview(Theme.button("删除账户与个人数据", primary: false, id: "account.delete") { [weak self] in
                guard let self else { return }
                let destination = AccountDeletionController(state: state)
                destination.hidesBottomBarWhenPushed = true
                navigationController?.pushViewController(destination, animated: true)
            })
        } else {
            add("每一面，都属于你。", style: .title1)
            stack.addArrangedSubview(Theme.button("登录 Vireal", id: "account.login") { [weak self] in
                guard let self else { return }; coordinator?.login(from: self) { [weak self] in self?.render() }
            })
        }
        stack.addArrangedSubview(Theme.button("隐私与支持", primary: false, id: "account.privacy") { [weak self] in
            guard let self else { return }
            let info = StackController(); info.title = "隐私与支持"; info.loadViewIfNeeded()
            info.add("照片与视频", style: .title2)
            info.add("你选择的照片先在本机处理。确认生成并明确同意后，照片会上传至 Vireal，并可能交由第三方 AI 服务商 Replicate 及其模型提供方处理。生成作品仅在登录账户中展示，可在作品页面删除记录。")
            info.add("服务状态", style: .title2)
            if let availability = state.availability {
                info.add(availability.uploadsEnabled == true && availability.generationEnabled == true
                         ? "照片上传与生成仍需通过账户、地区和额度校验。"
                         : "当前服务尚未开放照片上传与视频生成。", color: Theme.muted)
            } else { info.add("服务状态暂不可用，请稍后重试。", color: Theme.muted) }
            if let url = AppConfiguration.privacyPolicyURL() {
                info.stack.addArrangedSubview(Theme.button("查看正式隐私政策", primary: false, id: "account.privacyPolicy") { [weak info] in
                    info?.present(SFSafariViewController(url: url), animated: true)
                })
            } else {
                info.add("正式隐私政策尚未发布；以上仅为数据处理摘要。", style: .footnote, color: Theme.muted)
            }
            if let email = state.availability?.supportEmail, let url = Self.supportURL(email: email) {
                info.add("联系支持：\(email)", style: .footnote, color: Theme.muted)
                info.stack.addArrangedSubview(Theme.button("联系支持", primary: false, id: "account.support") {
                    UIApplication.shared.open(url)
                })
            }
            info.hidesBottomBarWhenPushed = true
            navigationController?.pushViewController(info, animated: true)
        })
        add("服务按账户与地区开放 · 充值暂未开放", style: .footnote, color: Theme.muted)
    }
    static func supportURL(email: String) -> URL? {
        let parts = email.split(separator: "@", omittingEmptySubsequences: false)
        guard parts.count == 2, !parts[0].isEmpty, parts[1].contains("."),
              !email.contains(where: { $0.isWhitespace || "/?#<>".contains($0) }) else { return nil }
        var components = URLComponents(); components.scheme = "mailto"; components.path = email
        return components.url
    }
    private func rename() {
        let alert = UIAlertController(title: "修改昵称", message: nil, preferredStyle: .alert)
        alert.addTextField { [weak self] field in field.text = self?.state.user?.nickname; field.placeholder = "昵称（最多 50 字）" }
        alert.addAction(UIAlertAction(title: "取消", style: .cancel))
        alert.addAction(UIAlertAction(title: "保存", style: .default) { [weak self, weak alert] _ in
            guard let self, let name = alert?.textFields?.first?.text?.trimmingCharacters(in: .whitespacesAndNewlines), !name.isEmpty, name.count <= 50 else { return }
            work = Task { [weak self] in
                guard let self else { return }; do { try await state.rename(name) } catch { showError(error, state: state) }
            }
        }); present(alert, animated: true)
    }
    private func logout() {
        confirm(title: "退出当前 App 会话？", message: "网页或其他设备的会话不受影响。临时照片和下载会在本机清理。") { [weak self] in
            guard let self else { return }
            work = Task { [weak self] in
                guard let self else { return }
                if let warning = await state.signOut() { showError(ClientError.backend(503, warning)) }
                try? await state.refreshPublicAvailability()
            }
        }
    }
}

@MainActor final class AccountDeletionController: StackController {
    private let state: AppState
    init(state: AppState) { self.state = state; super.init(nibName: nil, bundle: nil) }
    required init?(coder: NSCoder) { fatalError("Programmatic UI") }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "删除账户"
        busy(true)
        work = Task { [weak self] in
            guard let self else { return }; defer { busy(false) }
            do {
                if let request = try await state.api.accountDeletionRequest() {
                    show(request: request)
                } else {
                    show(policy: try await state.api.accountDeletionPolicy())
                }
            } catch { showError(error, state: state) }
        }
    }
    private func show(policy: AccountDeletionPolicy) {
        clear()
        add("申请删除账户与个人数据", style: .title2)
        add("提交后将停止新的充值、照片上传、内容发布和视频生成；已经产生的订单和退款仍会继续处理。")
        add("预计在 \(policy.processingDays) 天内完成删除。完成后会向你确认；申请回执不代表账户已删除。")
        add("需要保留的信息", style: .headline)
        add(policy.retentionNotice, color: Theme.muted)
        stack.addArrangedSubview(Theme.button("确认申请删除账户", id: "account.delete.confirm") { [weak self] in
            self?.confirm(title: "申请删除整个账户？", message: "提交后将暂停新的交易和生成。账户及个人数据会按上述时限处理。", destructive: true) { [weak self] in
                self?.submit()
            }
        })
    }
    private func show(request: AccountDeletionRequest) {
        clear()
        add(request.status == "completed" ? "账户删除已完成" : "删除申请已提交，尚未完成删除", style: .title2)
        add("申请时间：\(request.requestedAt.formatted(date: .abbreviated, time: .shortened))")
        add("预计完成：\(request.dueAt.formatted(date: .abbreviated, time: .shortened))")
        add("需要保留的信息", style: .headline)
        add(request.retentionNotice, color: Theme.muted)
    }
    private func submit() {
        busy(true)
        work = Task { [weak self] in
            guard let self else { return }; defer { busy(false) }
            do {
                let request = try await state.api.requestAccountDeletion()
                show(request: request)
                try? await state.refreshAccount()
            } catch { showError(error, state: state) }
        }
    }
}

@MainActor final class WalletController: StackController {
    private let state: AppState
    init(state: AppState) { self.state = state; super.init(nibName: nil, bundle: nil) }
    required init?(coder: NSCoder) { fatalError("Programmatic UI") }
    override func viewDidLoad() {
        super.viewDidLoad(); title = "我的金币"; busy(true)
        work = Task { [weak self] in
            guard let self else { return }; defer { busy(false) }
            do {
                try await state.refreshAccount(); try Task.checkCancellation()
                guard let wallet = state.wallet else { return }
                add("✦ \(wallet.balance)", style: .largeTitle, color: Theme.accent)
                add("充值暂未开放", style: .headline)
                add("今日个人剩余 \(wallet.dailyRemaining) 次 · 全站剩余 \(wallet.globalRealRemaining) 次", style: .footnote, color: Theme.muted)
                add("额度重置：\(wallet.resetsAt.formatted(date: .abbreviated, time: .shortened))", style: .footnote, color: Theme.muted)
                add("金币明细", style: .title2)
                if wallet.ledger.isEmpty { add("暂无金币变动", color: Theme.muted) }
                for entry in wallet.ledger { add("\(entry.delta > 0 ? "+" : "")\(entry.delta) · \(entry.reason)"); if let date = entry.createdAt { add(date.formatted(), style: .caption1, color: Theme.muted) } }
            } catch { showError(error, state: state) }
        }
    }
}
