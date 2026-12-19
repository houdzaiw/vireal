import UIKit

@MainActor final class AppCoordinator {
    let state: AppState
    private let window: UIWindow
    private let tabs = UITabBarController()
    private var previousUser: String?
    private var restoration: Task<Void, Never>?

    init(window: UIWindow, state: AppState) { self.window = window; self.state = state }
    func start() {
        let discover = CatalogController(state: state, coordinator: self)
        let works = WorksController(state: state, coordinator: self)
        let account = AccountController(state: state, coordinator: self)
        tabs.tabBar.tintColor = Theme.accent
        tabs.tabBar.unselectedItemTintColor = Theme.muted
        let tabAppearance = UITabBarAppearance()
        tabAppearance.configureWithDefaultBackground()
        tabAppearance.backgroundColor = Theme.panel
        tabs.tabBar.standardAppearance = tabAppearance
        tabs.tabBar.scrollEdgeAppearance = tabAppearance
        tabs.viewControllers = [discover, works, account].enumerated().map { index, controller in
            let nav = UINavigationController(rootViewController: controller)
            nav.navigationBar.prefersLargeTitles = true
            nav.navigationBar.tintColor = Theme.accent
            let appearance = UINavigationBarAppearance()
            appearance.configureWithDefaultBackground()
            appearance.backgroundColor = Theme.background
            appearance.largeTitleTextAttributes = [.foregroundColor: UIColor.white]
            appearance.titleTextAttributes = [.foregroundColor: UIColor.white]
            nav.navigationBar.standardAppearance = appearance
            nav.navigationBar.scrollEdgeAppearance = appearance
            nav.navigationBar.compactAppearance = appearance
            nav.tabBarItem = UITabBarItem(title: ["发现", "作品", "我的"][index], image: UIImage(systemName: ["square.grid.2x2", "play.rectangle.on.rectangle", "person.crop.circle"][index]), tag: index)
            return nav
        }
        window.rootViewController = tabs
        NotificationCenter.default.addObserver(self, selector: #selector(identityChanged), name: AppState.didChange, object: state)
        restoration = Task { [weak self] in
            guard let self else { return }
            do { try await state.restore() }
            catch { discover.showError(error, state: state) }
        }
    }
    @objc private func identityChanged() {
        let current = state.user?.id
        if previousUser != nil && previousUser != current {
            tabs.dismiss(animated: false)
            for case let navigation as UINavigationController in tabs.viewControllers ?? [] { navigation.popToRootViewController(animated: false) }
        }
        previousUser = current
    }
    func login(from controller: UIViewController, then action: @escaping @MainActor () -> Void) {
        if state.user != nil { action(); return }
        let login = LoginController(state: state) { [weak controller] in
            controller?.dismiss(animated: true, completion: action)
        }
        controller.present(UINavigationController(rootViewController: login), animated: true)
    }
    func create(effect: Effect, from controller: UIViewController) {
        login(from: controller) { [weak self, weak controller] in
            guard let self else { return }
            let destination = CreateController(effect: effect, state: state, coordinator: self)
            destination.hidesBottomBarWhenPushed = true
            controller?.navigationController?.pushViewController(destination, animated: true)
        }
    }
    func openTask(_ task: VideoTask, from controller: UIViewController) {
        let destination = TaskController(task: task, state: state)
        destination.hidesBottomBarWhenPushed = true
        controller.navigationController?.pushViewController(destination, animated: true)
    }
    func showWorks() { tabs.selectedIndex = 1 }
    func becameActive() {
        guard state.user != nil else { return }
        Task { [weak self] in
            guard let self else { return }
            do { try await state.refreshAccount() } catch { state.invalidateIfNeeded(error) }
        }
    }
    func resignedActive() { }
}
