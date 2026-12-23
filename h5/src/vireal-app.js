(() => {
  "use strict"

  const apiOrigin = (document.querySelector('meta[name="vireal-api-base-url"]')?.content || "").replace(/\/+$/, "")
  const API = apiOrigin.startsWith("__VIREAL_") ? "http://localhost:8000" : apiOrigin
  const creativePreviewOnly = document.querySelector('meta[name="vireal-creative-preview-only"]')?.content === "1"
  const POLL_MS = 3500
  const AUTH_WAIT_MS = 15000
  const CONFIG_WAIT_MS = 10000
  const terminalStatuses = new Set(["succeeded", "failed", "canceled", "expired"])
  const invitationLanding = new URLSearchParams(location.search).get("controlled_registration") === "1"
  const pilotLanding = new URLSearchParams(location.search).get("pilot") === "1"
  const invitationPresent = invitationLanding && new URLSearchParams(location.search).has("__clerk_ticket")
  const internalAcceptanceLanding = new URLSearchParams(location.search).get("internal_acceptance") === "1"
  const paymentOnlyLanding = new URLSearchParams(location.search).get("payment_only_acceptance") === "1"
  const generationAcceptanceLanding = new URLSearchParams(location.search).get("generation_acceptance") === "1"
  const accountSetupLoginLanding = new URLSearchParams(location.search).get("controlled_account_setup") === "1"
  const stagingLoginLanding = location.hash.split("?")[0].replace(/\/+$/, "") === "#staging-login"
    || new URLSearchParams(location.search).get("staging_login_acceptance") === "1"
  const stagingLoginHeader = "x-vireal-staging-login-acceptance"
  // A private URL can only restrict UI; server identity checks grant payment.
  const paymentOnlyRestricted = () => paymentOnlyLanding || state.commerce?.payment_only_acceptance_mode === true
  const accountSetupRestricted = () => state.commerce?.controlled_account_setup_mode === true
  const generationAcceptanceRestricted = () => generationAcceptanceLanding || state.commerce?.generation_acceptance_mode === true
  function generationAcceptanceAllowed() {
    const remaining = Date.parse(state.commerce?.generation_acceptance_expires_at) - Date.now()
    return Boolean(state.appUser && state.commerce?.generation_acceptance_mode === true
      && state.commerce.generation_acceptance_allowed === true && state.commerce.country === "CN"
      && remaining > 0 && remaining <= 2 * 3600 * 1000)
  }
  const signupRoutes = ["register", "controlled-register"]
  const icons = {
    play: '<svg viewBox="0 0 24 24" fill="currentColor" aria-hidden="true"><path d="m9 6 9 6-9 6V6Z"/></svg>',
    layers: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m12 3 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 16l9 5 9-5" stroke-linejoin="round"/></svg>',
    warning: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M12 3 2.8 20h18.4L12 3Z" stroke-linejoin="round"/><path d="M12 9v5m0 3h.01" stroke-linecap="round"/></svg>',

    home: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="m4 10 8-6 8 6v9a1 1 0 0 1-1 1h-5v-6h-4v6H5a1 1 0 0 1-1-1v-9Z" stroke-linejoin="round"/></svg>',
    works: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="4" y="4" width="16" height="16" rx="3"/><path d="m10 9 6 3-6 3V9Z" stroke-linejoin="round"/></svg>',
    user: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><circle cx="12" cy="8" r="4"/><path d="M5 20a7 7 0 0 1 14 0" stroke-linecap="round"/></svg>',
    back: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    arrow: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M5 12h14m-7-7 7 7-7 7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    plus: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M12 5v14M5 12h14" stroke-linecap="round"/></svg>',
    trash: '<svg viewBox="0 0 24 24" fill="none"><path d="M5 7h14M9 7V4h6v3m2 0-1 13H8L7 7" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" aria-hidden="true"><path d="m5 12 4 4L19 6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
  }

  const state = {
    catalog: null,
    catalogError: "",
    categorySlug: "",
    wallet: null,
    tasks: [],
    appUser: null,
    deletion: { status: "idle", policy: null, request: null, error: "" },
    internalGenerationAllowed: false,
    authReady: false,
    authErrorCode: "",
    authSyncing: false,
    authSyncedSessionId: "",
    uploads: [],
    uploadEffectSlug: "",
    uploadNotice: "",
    uploadReviewIssues: [],
    uploadReviewRefreshing: false,
    rightsConfirmed: false,
    selectedVariants: {},
    generationAttempt: null,
    isSubmitting: false,
    currentTask: null,
    polling: null,
    pollingVersion: 0,
    pollingErrors: 0,
    pollingError: "",
    playbackTimer: null,
    playbackRefreshing: false,
    playbackErrors: 0,
    playbackRetryUrl: new Map(),
    savingTaskId: null,
    reportingTaskId: null,
    commerce: null,
    commerceStatus: "loading",
    commerceError: "",
    authView: stagingLoginLanding ? "staging-login" : invitationLanding ? "controlled-register" : "login",
    rechargeOrders: [],
    rechargeProduct: "coins_100",
    paymentPolling: null,
    checkoutActive: false,
    paymentRecovery: new Map(),
    paymentRecoveryBusy: null,
    accountSetupTimer: null,
    generationAcceptanceTimer: null,
    stagingLoginTimer: null,
  }
  const observedClerks = new WeakSet()
  const clerkResources = new WeakMap()
  let authLoadTimer
  let authMountTimer
  let authMountObserver
  let commerceVersion = 0
  let authSyncVersion = 0
  let syncingSessionId = ""
  let renderedPage = null
  let requestedActionFocus = null

  function currentAuth() {
    const clerk = window.VirealClerk
    // Listener emissions are a coherent SDK snapshot. Do not mix their session
    // with getters that may still describe the previous authentication state.
    return clerkResources.get(clerk) || { session: clerk?.session, user: clerk?.user }
  }

  function observeClerk(clerk) {
    clearTimeout(authLoadTimer)
    state.authErrorCode = ""
    if (!observedClerks.has(clerk)) {
      observedClerks.add(clerk)
      clerk.addListener((resources) => {
        if (window.VirealClerk !== clerk) return
        if (resources && Object.hasOwn(resources, "session")) {
          clerkResources.set(clerk, { session: resources.session, user: resources.user })
        }
        void syncSession()
      })
    }
    void syncSession()
    if (authViewVisible()) render()
  }

  const app = () => document.getElementById("app")
  const esc = (value = "") => String(value).replace(/[&<>'"]/g, (char) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[char])
  const supportEmail = () => {
    const raw = state.commerce?.support_email
    const value = typeof raw === "string" ? raw.trim() : ""
    return /^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$/.test(value) ? value : "li522903183@gmail.com"
  }
  const reviewAppealLink = (kind, id) => {
    const label = kind === "upload" ? "素材" : "作品"
    const query = new URLSearchParams({ subject: `Vireal ${label}审核复核`, body: `${label} ID: ${id}\n请说明复核理由和可提供的使用权证据；请勿在邮件中发送敏感原图。` })
    return `<a class="review-appeal-link" href="${esc(`mailto:${supportEmail()}?${query}`)}">申请人工复核</a>`
  }
  const apiUrl = (path) => new URL(path, `${API}/`).toString()
  const mediaUrl = (path) => path ? new URL(path, `${API}/`).toString() : ""
  const formatDate = (value) => value ? new Intl.DateTimeFormat("zh-CN", { month: "short", day: "numeric", hour: "2-digit", minute: "2-digit" }).format(new Date(value)) : ""
  const statusText = (status) => ({ submitting: "正在提交", pending: "排队中", running: "生成中", rendering_demo: "生成中", saving: "保存中", succeeded: "已完成", failed: "生成失败", canceled: "已取消", submission_unknown: "服务商确认中", expired: "作品已过期/删除" })[status] || status
  const reviewAwareStatusText = (task) => ({ pending: "作品审核中", rejected: "未通过审核", expired: "审核超时" })[task?.content_review_status] || statusText(task?.status)

  function route() {
    if (creativePreviewOnly) {
      const [path, query = ""] = (location.hash.slice(1) || "home").split("?")
      return { name: ["concept", "terms", "privacy", "acceptable-use", "refunds"].includes(path) ? path : "home", params: new URLSearchParams(query) }
    }
    if (!location.hash && invitationLanding) return { name: "controlled-register", params: new URLSearchParams() }
    const raw = location.hash.slice(1) || "home"
    // Clerk's supported hash router owns slash-prefixed paths such as
    // #/factor-one. They must stay inside the mounted login component.
    if (raw.startsWith("/")) return { name: state.authView, params: new URLSearchParams() }
    const [path, query = ""] = raw.split("?")
    // Clerk appends a slash to its sign-in/sign-up links; keep those links
    // on the app's auth pages without changing Clerk's internal hash routes.
    const name = path.replace(/\/+$/, "")
    return { name: name === "create" ? "generate" : name, params: new URLSearchParams(query) }
  }

  function navigate(name, params = {}) {
    const query = new URLSearchParams(params).toString()
    location.hash = `${name}${query ? `?${query}` : ""}`
  }

  function stagingLoginView() { return route().name === "staging-login" }

  function syncStagingLoginURL() {
    // Non-secret routing context survives a refresh on Clerk's #/factor steps.
    // It is never an authorization: the API checks the token and exact identity.
    if (typeof history === "undefined") return
    const query = new URLSearchParams(location.search)
    const before = query.toString()
    if (stagingLoginView()) query.set("staging_login_acceptance", "1")
    else query.delete("staging_login_acceptance")
    if (query.toString() !== before) history.replaceState(null, "", `${location.pathname || "/"}${query.toString() ? `?${query}` : ""}${location.hash}`)
  }

  function stagingSignInWindowOpen() {
    const config = state.commerce
    const remaining = Date.parse(config?.staging_sign_in_expires_at) - Date.now()
    return Boolean(config?.staging_sign_in_enabled === true && config.country === "CN"
      && config.region_allowed === false && remaining > 0 && remaining <= 30 * 60 * 1000
      && ["registration_enabled", "controlled_registration_enabled", "recharge_enabled",
        "uploads_enabled", "generation_enabled", "generation_acceptance_mode",
        "controlled_account_setup_mode", "payment_only_acceptance_mode",
        "internal_sign_in_enabled", "generation_acceptance_sign_in_enabled",
        "generation_acceptance_read_allowed", "generation_acceptance_allowed",
        "controlled_account_setup_enabled", "payment_only_sign_in_enabled",
        "payment_only_acceptance_allowed", "payment_only_order_created"].every(key => config[key] === false))
  }

  function stagingSignInAllowed() {
    return stagingLoginView() && state.commerceStatus === "ready" && stagingSignInWindowOpen()
  }

  function toast(message, error = false) {
    const root = document.getElementById("toastRoot")
    root.innerHTML = `<div class="toast"${error ? ' style="border-color:rgba(255,159,159,.35);color:#ffd0d0"' : ""}>${esc(message)}</div>`
    clearTimeout(toast.timer)
    toast.timer = setTimeout(() => { root.innerHTML = "" }, 2800)
  }

  function errorDetail(error) {
    return error instanceof Error ? error.message : String(error)
  }

  async function parseResponse(response) {
    if (response.ok) return response.status === 204 ? null : response.json()
    let detail = `${response.status} ${response.statusText}`
    try {
      const payload = await response.json()
      detail = typeof payload.detail === "string" ? payload.detail : detail
    } catch (_) {}
    throw new Error(detail)
  }

  async function withDeadline(action, milliseconds) {
    const controller = new AbortController()
    let timer
    try {
      return await Promise.race([
        action(controller.signal),
        new Promise((_, reject) => {
          timer = setTimeout(() => {
            controller.abort()
            reject(new Error("REQUEST_TIMEOUT"))
          }, milliseconds)
        }),
      ])
    } finally {
      clearTimeout(timer)
    }
  }

  // Ordinary hints cannot override raw private-mode restrictions. Special
  // generation uses only the previously accepted server identity/window grant.
  function capabilityAllowed(field) {
    if (state.commerceStatus !== "ready" || paymentOnlyRestricted() || accountSetupRestricted()) return false
    if (!pilotCommerceAllowed()) return false
    if (generationAcceptanceRestricted()) return generationAcceptanceAllowed()
      && !state.commerce.generation_acceptance_task_id
      && Boolean(selectedVariant(effectBySlug(route().params.get("video")) || allEffects()[0]))
    if (state.internalGenerationAllowed && state.appUser && state.commerce?.country === "CN"
      && state.commerce.internal_sign_in_enabled === true) return true
    return state.commerce?.region_allowed === true && state.commerce[field] === true
  }

  function uploadsAllowed() { return capabilityAllowed("uploads_enabled") }
  function generationAllowed() { return capabilityAllowed("generation_enabled") }

  function pilotCommerceAllowed() {
    return state.commerce?.pilot_mode !== true
      || Boolean(state.appUser && state.commerce.pilot_access_allowed === true)
  }

  function authViewVisible() {
    return ["login", "staging-login", ...signupRoutes].includes(route().name)
      || (!state.appUser && ["generation", "works", "wallet", "account", "delete-account"].includes(route().name))
  }

  async function token() {
    const current = currentAuth().session
    if (!current) throw new Error("请先登录")
    const value = await current.getToken()
    if (!value) throw new Error("登录状态已失效")
    return value
  }

  async function authFetch(path, options = {}) {
    const sessionId = currentAuth().session?.id
    const sessionToken = await token()
    if (options.signal?.aborted || currentAuth().session?.id !== sessionId) throw new Error("REQUEST_CANCELLED")
    if (path === "/api/v1/app/auth/session" && options.headers?.[stagingLoginHeader]
      && !stagingSignInAllowed()) throw new Error("REQUEST_CANCELLED")
    // Availability can change while token acquisition is in flight. Recheck
    // at the request boundary, not just when the old button was rendered.
    if (options.method === "POST" && (
      (path === "/api/v1/app/uploads/images" && !uploadsAllowed())
      || (path === "/api/v1/app/video-tasks" && !generationAllowed())
    )) throw new Error("New uploads or generation are unavailable")
    const response = await fetch(apiUrl(path), {
      ...options,
      headers: { ...options.headers, Authorization: `Bearer ${sessionToken}` },
    })
    if (currentAuth().session?.id === sessionId && (response.status === 401 || (response.status === 403 && path === "/api/v1/app/auth/session"))) state.appUser = null
    return response
  }

  async function loadCatalog() {
    state.catalogError = ""
    try {
      state.catalog = await parseResponse(await fetch(apiUrl("/api/v1/app/effect-catalog"), { headers: { Accept: "application/json" } }))
      if (!state.categorySlug) state.categorySlug = state.catalog.categories[0]?.slug || ""
    } catch (error) {
      state.catalogError = errorDetail(error)
    }
    render()
  }

  const paymentText = (zh, en) => /^zh\b/i.test(navigator.language) ? zh : en
  // Refunded describes the payment, not an unresolved case. Review availability
  // is shown separately using the wallet's current payment_hold flag.
  const paymentStatus = (order) => order.fulfilled_at && order.status === "paid"
    ? paymentText("已到账", "Credits received")
    : ({ created: paymentText("等待支付", "Awaiting payment"), approved: paymentText("正在确认", "Confirming payment"), capture_pending: paymentText("支付待确认", "Payment pending"), payment_review: paymentText("人工审核中", "Under review"), refunded: paymentText("已退款", "Refunded"), reversed: paymentText("付款已撤销", "Payment reversed"), canceled: paymentText("已取消", "Cancelled"), failed: paymentText("支付失败", "Payment failed") })[order.status] || paymentText("待确认", "Pending confirmation")

  function originalPaymentOrder() {
    if (accountSetupRestricted()) return null
    const config = state.commerce
    if (!state.appUser || state.wallet?.payment_hold || !config?.payment_only_acceptance_mode
      || !config.payment_only_acceptance_allowed || !config.payment_only_order_created
      || !(Date.parse(config.payment_only_expires_at) > Date.now())
      || config.payment_only_replacement_original_id) return null
    const selected = config.payment_only_checkout_order_id
    if (!selected && state.rechargeOrders.length !== 1) return null
    const order = selected ? state.rechargeOrders.find(item => item.id === selected) : state.rechargeOrders[0]
    if (!order) return null
    const inspection = state.paymentRecovery.get(`${state.appUser.id}:${order.id}`)
    if (inspection && inspection.resume_allowed !== true) return null
    return order.app_user_id === state.appUser.id && order.provider === "paypal" && order.payment_environment === "live"
      && order.product_id === "coins_100" && order.amount === 599 && order.currency === "USD" && order.coin_quantity === 100
      && order.status === "created" && order.provider_order_id && !order.fulfilled_at && !order.paid_at && !order.capture_id && !order.transaction_id
      ? order : null
  }

  function paymentCheckout() {
    if (!pilotCommerceAllowed()) return null
    if (generationAcceptanceRestricted()) return null
    if (accountSetupRestricted() || !state.appUser || state.wallet?.payment_hold) return null
    const resumeOrder = originalPaymentOrder()
    if (resumeOrder) return { resumeOrder }
    const config = state.commerce
    const replacement = config?.payment_only_replacement_original_id
    if (replacement && config.payment_only_acceptance_mode && config.payment_only_acceptance_allowed && config.global_real_remaining > 0
      && Date.parse(config.payment_only_expires_at) > Date.now() && state.rechargeOrders.length === 1) {
      const old = state.rechargeOrders[0]
      if (old.id === replacement && old.app_user_id === state.appUser.id && old.provider === "paypal"
        && old.payment_environment === "live" && old.product_id === "coins_100"
        && old.amount === 599 && old.currency === "USD" && old.coin_quantity === 100
        && ["created", "canceled"].includes(old.status) && !old.capture_id && !old.transaction_id && !old.paid_at && !old.fulfilled_at) {
        return {resumeOrder: null, replacementOf: replacement}
      }
    }
    if (!config?.recharge_enabled || (config.payment_only_acceptance_mode
      && (!config.payment_only_acceptance_allowed || config.payment_only_order_created))) return null
    return { resumeOrder: null }
  }

  async function loadCommerce(redraw = true) {
    const version = ++commerceVersion
    clearTimeout(state.accountSetupTimer)
    clearTimeout(state.generationAcceptanceTimer)
    clearTimeout(state.stagingLoginTimer)
    // Keep restrictions and SDK-owned checkout while revalidating. New
    // uploads/generation and new auth mounts fail closed on loading status.
    state.commerceStatus = "loading"
    if (route().name === "generate") render()
    try {
      const config = await withDeadline(async (signal) => {
        const headers = currentAuth().session ? { Authorization: `Bearer ${await token()}` } : {}
        return parseResponse(await fetch(apiUrl("/api/v1/app/paypal/config"), { cache: "no-store", headers, signal }))
      }, CONFIG_WAIT_MS)
      if (version !== commerceVersion) return
      if (!config || typeof config !== "object" || Array.isArray(config)
        || typeof config.region_allowed !== "boolean") throw new Error("INVALID_CONFIG")
      state.commerce = config
      state.commerceStatus = "ready"
      if (state.commerce.payment_only_acceptance_mode) state.rechargeProduct = "coins_100"
      state.commerceError = ""
      if (controlledAccountSetupAllowed()) state.accountSetupTimer = setTimeout(() => render(),
        Math.max(0, Date.parse(state.commerce.controlled_account_setup_expires_at) - Date.now()) + 10)
      if (generationAcceptanceAllowed()) state.generationAcceptanceTimer = setTimeout(() => render(),
        Math.max(0, Date.parse(state.commerce.generation_acceptance_expires_at) - Date.now()) + 10)
      if (stagingSignInWindowOpen()) state.stagingLoginTimer = setTimeout(() => {
        if (stagingLoginView()) render()
      }, Math.max(0, Date.parse(state.commerce.staging_sign_in_expires_at) - Date.now()) + 10)
    } catch (_) {
      if (version !== commerceVersion) return
      // Retain kill-switch modes on failure, never their stale action grants.
      state.commerce = state.commerce ? { ...state.commerce, region_allowed: false,
        registration_enabled: false, controlled_registration_enabled: false,
        controlled_account_setup_enabled: false, recharge_enabled: false,
        uploads_enabled: false, generation_enabled: false, internal_sign_in_enabled: false,
        payment_only_acceptance_allowed: false, generation_acceptance_allowed: false,
        staging_sign_in_enabled: false, staging_sign_in_expires_at: null } : null
      state.commerceStatus = "error"
      state.commerceError = paymentText("暂时无法确认服务地区和充值状态", "Service availability could not be confirmed")
    }
    // Even a non-wallet redraw refresh must continue a login waiting for config.
    if (redraw || authViewVisible() || route().name === "generate") render()
  }

  async function loadRechargeOrders() {
    if (!state.appUser) return
    const owner = state.appUser.id
    const version = authSyncVersion
    try {
      const result = await parseResponse(await authFetch("/api/v1/app/orders?limit=20"))
      if (version !== authSyncVersion || state.appUser?.id !== owner) return
      state.rechargeOrders = result.data.filter(order => order.provider === "paypal")
    } catch (_) {}
  }

  async function refreshPayments() {
    await Promise.all([loadCommerce(false), loadWallet(false), loadRechargeOrders()])
    if (route().name === "wallet" && !state.checkoutActive) render()
    clearTimeout(state.paymentPolling)
    if (route().name === "wallet" && state.rechargeOrders.some(order => !order.fulfilled_at && ["created", "approved", "capture_pending", "payment_review"].includes(order.status))) {
      state.paymentPolling = setTimeout(refreshPayments, 10000)
    }
  }

  function recoveryText(result) {
    if (result?.decision === "credited") return paymentText("此单金币已到账；不要再次付款。", "Credits for this order were received. Do not pay again.")
    if (result?.decision === "settlement_pending") return paymentText("已有付款正在确认，请等待回调或后台对账；不要重复付款。", "An existing payment is awaiting confirmation. Wait for reconciliation; do not pay again.")
    if (result?.decision === "resume_original" && result.resume_allowed === true) return paymentText("原单经核对可继续；付款仍须本人确认，不会新建订单。", "The original order is resumable. The payer must personally approve; no new order is created.")
    if (result?.decision === "authorization_required") return paymentText("原单仍可核对，但支付入口需重新授权；本次查询没有续期。", "The original order was checked, but checkout needs renewed authorization. This query did not extend it.")
    if (result?.decision === "replacement_candidate") return paymentText("PayPal 已明确将原单作废；仅可准备人工换单方案，尚未授权换单或再次付款。", "PayPal explicitly voided the original order. A manual replacement can be reviewed, but no replacement or new payment is authorized.")
    if (result?.reason_code === "provider_order_unavailable") return paymentText("PayPal 暂时查不到原单（404）；不能据此认定未扣款或已退款。请联系客服，勿重复付款或另建订单。", "PayPal cannot find the original order (404). This does not prove no charge or a refund. Contact support; do not pay again or create another order.")
    return paymentText("原单结果仍需人工核查；本次没有付款、退款、换单或释放名额。", "The original order needs manual verification. No payment, refund, replacement or slot release occurred.")
  }

  async function inspectPayment(orderId) {
    if (!state.appUser || state.checkoutActive || state.paymentRecoveryBusy) return
    const owner = state.appUser.id
    const order = state.rechargeOrders.find(item => item.id === orderId && item.app_user_id === owner)
    if (!state.commerce?.payment_only_acceptance_mode || !order || order.provider !== "paypal" || order.payment_environment !== "live") return
    const request = {owner, orderId}
    const key = `${owner}:${orderId}`
    state.paymentRecoveryBusy = request
    render()
    try {
      const result = await parseResponse(await authFetch(`/api/v1/app/paypal/orders/${encodeURIComponent(orderId)}/recovery`, {cache: "no-store"}))
      if (state.appUser?.id !== owner || state.paymentRecoveryBusy !== request) return
      if (result.order_id !== orderId || result.replacement_allowed !== false
        || typeof result.resume_allowed !== "boolean" || (result.resume_allowed && result.decision !== "resume_original")) throw new Error("Invalid original-order inspection")
      state.paymentRecovery.set(key, result)
    } catch (_) {
      if (state.appUser?.id !== owner || state.paymentRecoveryBusy !== request) return
      state.paymentRecovery.set(key, {decision: "manual_review", reason_code: "query_unconfirmed", resume_allowed: false})
    } finally {
      if (state.paymentRecoveryBusy === request) state.paymentRecoveryBusy = null
      if (state.appUser?.id === owner && route().name === "wallet") render()
    }
  }

  function rechargeOrderRow(order) {
    const inspection = state.paymentRecovery.get(`${state.appUser?.id}:${order.id}`)
    const inspectable = state.commerce?.payment_only_acceptance_mode && order.app_user_id === state.appUser?.id
      && order.provider === "paypal" && order.payment_environment === "live"
    const busy = Boolean(state.paymentRecoveryBusy) || state.checkoutActive
    const query = inspectable ? `<button class="secondary-button" data-inspect-payment="${esc(order.id)}" ${busy ? "disabled" : ""}>${paymentText("核对原单（仅查询）", "Check original order (read-only)")}</button>` : ""
    const result = inspection ? `<p class="screen-copy" role="status" data-payment-inspection>${esc(recoveryText(inspection))}</p>` : ""
    return `<div class="ledger-row"><div><strong>${esc(paymentStatus(order))} · ${order.coin_quantity || 0} ✦</strong><small>${formatDate(order.created_at)} · ${esc(order.id)}</small>${query}${result}</div><b>$${((order.amount || 0) / 100).toFixed(2)}</b></div>`
  }

  let paypalSdkPromise
  let paypalInstancePromise
  let paypalInstanceKey
  let paypalActiveMount
  const paypalMounts = new WeakMap()

  function paymentContext() {
    const checkout = paymentCheckout()
    return JSON.stringify([state.appUser?.id, state.authSyncedSessionId, state.commerce?.environment, state.commerce?.client_id, state.rechargeProduct,
      checkout ? checkout.resumeOrder?.id || checkout.replacementOf || "new" : "unavailable", checkout?.resumeOrder?.provider_order_id])
  }

  function releasePayPal(root) {
    const mount = root && paypalMounts.get(root)
    if (!mount) return
    if (paypalActiveMount === mount) { paypalActiveMount = null; state.checkoutActive = false }
    // The SDK session owns overlay/iframe resources outside the wallet DOM.
    try { mount.checkout?.destroy?.() } catch (_) {}
    paypalMounts.delete(root)
  }

  async function paymentInstance(config) {
    const key = JSON.stringify([config.environment, config.client_id])
    if (!paypalInstancePromise || paypalInstanceKey !== key) {
      paypalInstanceKey = key
      const pending = paypalSdk(config).then(sdk => sdk.createInstance({ clientId: config.client_id, components: ["paypal-payments"] }))
      paypalInstancePromise = pending
      pending.catch(() => { if (paypalInstancePromise === pending) paypalInstancePromise = null })
    }
    return paypalInstancePromise
  }

  async function paypalSdk(config) {
    if (window.paypal?.createInstance) return window.paypal
    if (!paypalSdkPromise) paypalSdkPromise = new Promise((resolve, reject) => {
      const script = document.createElement("script")
      script.src = config.environment === "live" ? "https://www.paypal.com/web-sdk/v6/core" : "https://www.sandbox.paypal.com/web-sdk/v6/core"
      script.async = true
      script.onload = () => window.paypal?.createInstance ? resolve(window.paypal) : reject(new Error("PayPal SDK unavailable"))
      script.onerror = () => { paypalSdkPromise = null; script.remove(); reject(new Error("PayPal SDK unavailable")) }
      document.head.append(script)
    })
    return paypalSdkPromise
  }

  async function mountPayPal() {
    const root = document.getElementById("paypalCheckout")
    const config = state.commerce
    const userId = state.appUser?.id
    const product = state.rechargeProduct
    const selection = paymentCheckout()
    if (!root || root.dataset.mounted || !userId || !selection) return
    const resumeOrder = selection.resumeOrder
    const replacementOf = selection.replacementOf
    root.dataset.mounted = "true"
    const mount = { context: paymentContext(), checkout: null }
    paypalMounts.set(root, mount)
    const current = () => root.isConnected && paypalMounts.get(root) === mount && mount.context === paymentContext()
    const finish = () => { if (paypalActiveMount === mount) { paypalActiveMount = null; state.checkoutActive = false } }
    const message = text => { if (root.isConnected) root.querySelector("[data-payment-message]").textContent = text }
    const key = replacementOf ? `vireal-payment:${userId}:replacement:${replacementOf}` : `vireal-payment:${userId}`
    let activeOrder
    try {
      const instance = await paymentInstance(config)
      if (!current()) return
      const eligible = await instance.findEligibleMethods({ currencyCode: "USD" })
      if (!current()) return
      if (!eligible.isEligible("paypal")) { message(paymentText("PayPal 当前不可用，请联系客服", "PayPal is not available; please contact support")); return }
      const checkout = await instance.createPayPalOneTimePaymentSession({
        async onApprove(data) {
          finish()
          if (!activeOrder || data.orderId !== activeOrder.provider_order_id || state.appUser?.id !== userId) {
            message(paymentText("订单需要重新确认，请刷新记录", "Please refresh to verify the order")); return
          }
          try {
            const order = await parseResponse(await authFetch(`/api/v1/app/paypal/orders/${activeOrder.id}/capture`, { method: "POST" }))
            if (order.fulfilled_at && order.status === "paid") {
              sessionStorage.removeItem(key)
              toast(paymentText("充值已到账", "Credits received"))
            } else toast(paymentText("支付正在确认，请勿重复付款", "Payment is being confirmed; do not pay again"))
          } catch (_) { toast(paymentText("支付结果待确认，请查看充值记录，不要重复付款", "Payment confirmation is pending; check your orders before paying again"), true) }
          await refreshPayments()
        },
        onCancel() { finish(); toast(paymentText("支付已取消，请以订单状态为准", "Checkout cancelled; check your order status")); void refreshPayments() },
        onError() { finish(); toast(paymentText("支付暂未确认，请查看记录后再操作", "Payment has not been confirmed; please check order history"), true); void refreshPayments() },
      })
      if (!current()) { checkout.destroy?.(); return }
      mount.checkout = checkout
      const button = document.createElement("paypal-button")
      if (resumeOrder) button.setAttribute("aria-label", paymentText("继续支付原订单（PayPal）", "Continue original payment with PayPal"))
      if (replacementOf) button.setAttribute("aria-label", paymentText("使用一次性授权换单（PayPal）", "Use the one approved replacement with PayPal"))
      root.insertBefore(button, root.querySelector("[data-payment-message]"))
      let starting = false
      button.addEventListener("click", async () => {
        if (starting || state.checkoutActive || state.paymentRecoveryBusy || !current()) return
        starting = true
        paypalActiveMount = mount
        state.checkoutActive = true
        message(resumeOrder ? paymentText("正在核验原订单，不会创建新单…", "Checking the original order; no new order will be created…") : paymentText("正在创建安全支付订单…", "Creating a secure payment order…"))
        // Start immediately within the click's user activation; do not await creation first.
        const orderPromise = (async () => {
          if (resumeOrder) {
            const existing = await parseResponse(await authFetch(`/api/v1/app/paypal/orders/${encodeURIComponent(resumeOrder.id)}/checkout`, { cache: "no-store" }))
            if (!current() || existing.id !== resumeOrder.id || existing.provider_order_id !== resumeOrder.provider_order_id
              || existing.app_user_id !== userId || existing.provider !== "paypal" || existing.payment_environment !== "live"
              || existing.product_id !== "coins_100" || existing.amount !== 599 || existing.currency !== "USD" || existing.coin_quantity !== 100
              || existing.status !== "created" || existing.fulfilled_at || existing.paid_at || existing.capture_id || existing.transaction_id) {
              throw new Error("The original order needs verification")
            }
            activeOrder = existing
            return { orderId: existing.provider_order_id }
          }
          let attempt
          try { attempt = JSON.parse(sessionStorage.getItem(key) || "null") } catch (_) {}
          if (!attempt || attempt.product_id !== product) attempt = { product_id: product, idempotency_key: crypto.randomUUID() }
          sessionStorage.setItem(key, JSON.stringify(attempt))
          const createPath = replacementOf ? `/api/v1/app/paypal/orders/${encodeURIComponent(replacementOf)}/replacement` : "/api/v1/app/paypal/orders"
          activeOrder = await parseResponse(await authFetch(createPath, { method: "POST", headers: { "Content-Type": "application/json", "Idempotency-Key": attempt.idempotency_key }, ...(replacementOf ? {} : {body: JSON.stringify({ product_id: product })}) }))
          if (replacementOf && (activeOrder.id === replacementOf || activeOrder.app_user_id !== userId
            || activeOrder.provider !== "paypal" || activeOrder.payment_environment !== "live" || activeOrder.product_id !== "coins_100"
            || activeOrder.amount !== 599 || activeOrder.currency !== "USD" || activeOrder.coin_quantity !== 100)) throw new Error("Replacement needs verification")
          if (activeOrder.fulfilled_at || ["failed", "canceled", "refunded", "reversed"].includes(activeOrder.status) || !activeOrder.provider_order_id) {
            sessionStorage.removeItem(key)
            throw new Error("Please refresh your payment records")
          }
          sessionStorage.setItem(key, JSON.stringify({ ...attempt, order_id: activeOrder.id }))
          return { orderId: activeOrder.provider_order_id }
        })()
        try { await checkout.start({ presentationMode: "auto" }, orderPromise) }
        catch (_) { finish(); message(resumeOrder ? paymentText("原订单暂不能继续，请刷新记录或联系客服；不会创建新单。", "The original order cannot continue; refresh or contact support. No new order was created.") : paymentText("订单暂未确认，请刷新充值记录", "Order confirmation unavailable; refresh your payment records")); void refreshPayments() }
        finally { starting = false }
      })
      message(resumeOrder ? paymentText("点击 PayPal 继续原订单；不会创建新单，付款仍须由本人在 PayPal 确认。", "Click PayPal to continue the original order. No new order; the payer must personally approve in PayPal.") : paymentText("由 PayPal 安全收款，后端确认后到账", "Secure PayPal checkout; credits are issued after server verification"))
    } catch (_) {
      if (!current()) return
      releasePayPal(root)
      // Preserve the failed UI across passive redraws; only an explicit refresh
      // retries SDK initialization. No order/payment is retried here.
      mount.checkout = null
      paypalMounts.set(root, mount)
      root.dataset.mounted = "failed"
      message(paymentText("支付组件加载失败，请稍后刷新", "Checkout could not load; please refresh later"))
    }
  }

  function clearAppSession() {
    state.appUser = null
    state.deletion = { status: "idle", policy: null, request: null, error: "" }
    state.internalGenerationAllowed = false
    state.wallet = null
    state.tasks = []
    state.rechargeOrders = []
    state.paymentRecovery.clear()
    state.paymentRecoveryBusy = null
    clearTimeout(state.paymentPolling)
    state.checkoutActive = false
    state.currentTask = null
    state.generationAttempt = null
    state.uploads.forEach((item) => item?.preview && URL.revokeObjectURL(item.preview))
    state.uploads = []
    state.uploadEffectSlug = ""
    state.uploadNotice = ""
    state.uploadReviewIssues = []
    state.rightsConfirmed = false
    stopTaskPolling()
    state.authSyncedSessionId = ""
    clearTimeout(state.playbackTimer)
  }

  async function syncSession() {
    const { session, user } = currentAuth()
    if (!session || !user) {
      // Clerk also notifies while the signed-out form is being edited. Only
      // redraw on an auth transition; remounting would reset email/OTP state.
      const authChanged = !state.authReady || state.authSyncing || Boolean(state.appUser || state.wallet || state.authSyncedSessionId)
      ++authSyncVersion
      syncingSessionId = ""
      state.authSyncing = false
      clearAppSession()
      state.authReady = true
      if (authChanged) state.authErrorCode = ""
      if (authChanged) void loadCommerce(false)
      if (authChanged) render()
      return
    }
    if (state.authSyncedSessionId === session.id && state.appUser) return
    const sessionId = session.id
    if (syncingSessionId === sessionId) return
    const changingSession = Boolean(state.authSyncedSessionId && state.authSyncedSessionId !== sessionId)
    if (changingSession) clearAppSession()
    const version = ++authSyncVersion
    syncingSessionId = sessionId
    state.authSyncing = true
    state.authErrorCode = ""
    const stagingAttempt = stagingLoginView()
    if (changingSession || authViewVisible()) render()
    try {
      if (stagingAttempt && state.commerceStatus !== "ready") await loadCommerce(false)
      if (stagingAttempt && !stagingSignInAllowed()) throw new Error("STAGING_SIGN_IN_UNAVAILABLE")
      const payload = await withDeadline(async (signal) => parseResponse(await authFetch("/api/v1/app/auth/session", {
        method: "POST", headers: { "Content-Type": "application/json",
          ...(stagingAttempt ? { [stagingLoginHeader]: "1" } : {}) }, signal,
      })), CONFIG_WAIT_MS)
      if (version !== authSyncVersion || currentAuth().session?.id !== sessionId) return
      if (!payload?.app_user?.id) throw new Error("INVALID_AUTH_RESPONSE")
      if (state.appUser?.id !== payload.app_user.id) {
        state.deletion = { status: "idle", policy: null, request: null, error: "" }
        state.rechargeOrders = []
        state.paymentRecovery.clear()
        state.paymentRecoveryBusy = null
        clearTimeout(state.paymentPolling)
        state.checkoutActive = false
        state.currentTask = null
        state.tasks = []
        state.generationAttempt = null
        state.uploads.forEach((item) => item?.preview && URL.revokeObjectURL(item.preview))
        state.uploads = []
        state.uploadEffectSlug = ""
        state.uploadNotice = ""
        state.uploadReviewIssues = []
        state.rightsConfirmed = false
        stopTaskPolling()
      }
      state.appUser = payload.app_user
      if (route().name === "generate") enterEffect(route().params.get("video"))
      state.internalGenerationAllowed = payload.internal_generation_allowed === true
      state.authSyncedSessionId = sessionId
      state.authReady = true
      state.authSyncing = false
      // Ancillary reads must not hold an authenticated visitor on an empty form.
      void Promise.all([loadWallet(false), loadTasks(false), loadRechargeOrders(), loadCommerce(false)]).then(() => {
        if (version === authSyncVersion) render()
      })
      const afterLogin = sessionStorage.getItem("vireal-after-login")
      if (afterLogin) {
        sessionStorage.removeItem("vireal-after-login")
        location.hash = afterLogin
      } else if (["login", "staging-login"].includes(route().name) || (signupRoutes.includes(route().name) && signupAvailable())) {
        // Auth success must not redirect a restricted signup past its guards.
        navigate("account")
      }
      // Clerk may already have redirected to this hash. In that case no
      // hashchange event fires, so render the newly authenticated state here.
      render()
      if (route().name === "wallet") void refreshPayments()
      else if (route().name === "generation" && route().params.get("id")) startPolling(route().params.get("id"))
    } catch (error) {
      if (version !== authSyncVersion) return
      state.authReady = true
      state.authErrorCode = error?.message === "REQUEST_TIMEOUT" ? "AUTH_SYNC_TIMEOUT" : "AUTH_SYNC_FAILED"
      render()
    } finally {
      if (version === authSyncVersion) {
        syncingSessionId = ""
        state.authSyncing = false
      }
    }
  }

  function requireAuth(targetHash) {
    if (state.appUser) return true
    sessionStorage.setItem("vireal-after-login", targetHash || location.hash || "#home")
    navigate("login")
    return false
  }

  async function loadWallet(shouldRender = true) {
    if (!state.appUser) return
    const owner = state.appUser.id
    const version = authSyncVersion
    try {
      const wallet = await parseResponse(await authFetch("/api/v1/app/wallet"))
      if (version !== authSyncVersion || state.appUser?.id !== owner) return
      state.wallet = wallet
    }
    catch (error) { if (shouldRender) toast(errorDetail(error), true) }
    if (shouldRender) render()
  }

  async function loadTasks(shouldRender = true) {
    if (!state.appUser) return
    const owner = state.appUser.id
    const version = authSyncVersion
    try {
      const payload = await parseResponse(await authFetch("/api/v1/app/video-tasks?skip=0&limit=50"))
      if (version !== authSyncVersion || state.appUser?.id !== owner) return
      state.tasks = payload.data
    } catch (error) { if (shouldRender) toast(errorDetail(error), true) }
    if (shouldRender) render()
  }

  function categories() { return state.catalog?.categories || [] }
  function activeCategory() { return categories().find((item) => item.slug === state.categorySlug) || categories()[0] }
  function allEffects() { return categories().flatMap((category) => category.effects) }
  function effectBySlug(slug) { return allEffects().find((effect) => effect.slug === slug) }
  function categoryFor(effect) { return categories().find((category) => category.id === effect?.category_id) }
  function acceptanceEffectSlug() { return state.commerce?.generation_acceptance_effect_slug || "dance-1" }
  function acceptanceCoinCost() { return state.commerce?.generation_acceptance_coin_cost ?? 28 }
  function selectedVariant(effect) {
    if (generationAcceptanceRestricted()) return effect?.slug === acceptanceEffectSlug() && effect.input_image_count === 1
      ? effect.variants.find(item => item.duration_seconds === 5 && item.coin_cost === acceptanceCoinCost()) : null
    return effect?.variants.find((variant) => variant.id === state.selectedVariants[effect.id]) || effect?.variants.find((variant) => variant.is_default) || effect?.variants[0]
  }

  function internalAcceptanceNotice() {
    if (generationAcceptanceRestricted()) {
      const pet = acceptanceEffectSlug().startsWith("pet-")
      const subjectZh = pet ? "宠物动作" : "单人舞蹈"
      const subjectEn = pet ? "pet motion" : "dance-1"
      return `<p class="screen-copy" data-generation-acceptance>${paymentText(`一次性内部生成验收：仅指定账号、${subjectZh} 5 秒、${acceptanceCoinCost()} 金币。公众注册和充值关闭；仅在已授权模型费用范围内提交。失败或超时不重开名额。`, `One-time internal generation check: selected account, ${subjectEn}, 5 seconds, ${acceptanceCoinCost()} credits. Public signup and recharge stay closed. Submit only within the authorized model budget. Failure or timeout does not reset the slot.`)}</p>`
    }
    return state.internalGenerationAllowed ? `<p class="screen-copy" data-internal-acceptance>${paymentText("仅限本账号内部验收，不代表 Live 收款通过。充值未开放，余额、费用和生成限额照常校验；请勿在未获费用授权时提交生成。", "Internal acceptance for this account only, not Live payment verification. Recharge remains closed; normal credit, cost and quota checks apply. Do not generate without cost authorization.")}</p>` : ""
  }

  function signInRegionAllowed() {
    if (stagingLoginView()) return stagingSignInAllowed()
    if (accountSetupRestricted()) return controlledAccountSetupAllowed()
    return Boolean(state.commerce && (state.commerce.region_allowed === true
      || (generationAcceptanceLanding && state.commerce.generation_acceptance_sign_in_enabled === true)
      || (paymentOnlyLanding && state.commerce.payment_only_sign_in_enabled === true)
      || (internalAcceptanceLanding && state.commerce.internal_sign_in_enabled === true)))
  }

  function controlledAccountSetupAllowed() {
    const remaining = Date.parse(state.commerce?.controlled_account_setup_expires_at) - Date.now()
    return Boolean((invitationLanding || accountSetupLoginLanding) && accountSetupRestricted()
      && state.commerce?.controlled_account_setup_enabled === true && state.commerce.country === "CN"
      && remaining > 0 && remaining <= 8 * 3600 * 1000)
  }

  function signupAvailable(controlled = route().name === "controlled-register") {
    if (generationAcceptanceRestricted()) return false
    if (state.commerce?.pilot_mode === true) return Boolean(!controlled && pilotLanding
      && !accountSetupRestricted() && state.commerce?.region_allowed === true
      && state.commerce.pilot_registration_enabled === true)
    if (controlled) return Boolean(invitationPresent && state.commerce?.controlled_registration_enabled === true
      && (accountSetupRestricted() ? controlledAccountSetupAllowed() : state.commerce.region_allowed === true))
    return !accountSetupRestricted() && state.commerce?.region_allowed === true && state.commerce.registration_enabled === true
  }

  function surface(effect, category, index = 0) {
    const tones = category?.tones?.length === 3 ? category.tones : ["#476b70", "#18262c", "#98d9de"]
    const style = `--tone-a:${esc(tones[0])};--tone-b:${esc(tones[1])};--tone-light:${esc(tones[2])};--tone-dark:${esc(tones[1])}`
    const media = effect?.preview_video_url
      ? `<video muted loop playsinline preload="metadata" poster="${esc(mediaUrl(effect.poster_url))}"><source src="${esc(mediaUrl(effect.preview_video_url))}"></video>`
      : effect?.poster_url ? `<img src="${esc(mediaUrl(effect.poster_url))}" alt="" loading="lazy">` : ""
    return `<span class="media-surface${media ? " has-media" : ""}" style="${style}">${media}<i class="surface-orb"></i>${media ? "" : `<span class="surface-label">VIREAL / EFFECT</span><span class="surface-number">${String(index + 1).padStart(2, "0")}</span>`}</span>`
  }

  function header() {
    if (creativePreviewOnly) return `<header class="public-header top-safe"><button class="brand-button" data-route="home"><span class="brand-mark">VIREAL</span><span class="brand-sub">DRAW · MOVE · LAUGH</span></button></header>`
    const initials = state.appUser?.nickname?.slice(0, 2).toUpperCase() || "登录"
    return `<header class="public-header top-safe"><button class="brand-button" data-route="home"><span class="brand-mark">VIREAL</span><span class="brand-sub">DRAW · MOVE · LAUGH</span></button><div class="header-actions"><button class="energy-pill" data-route="wallet" aria-label="查看金币余额">✦ <span>${state.wallet ? state.wallet.balance : "--"}</span></button><button class="avatar-button" data-route="${state.appUser ? "account" : "login"}" aria-label="账户">${esc(initials)}</button></div></header>`
  }

  function nav(active) {
    return `<div class="nav-dock"><nav class="utility-nav" aria-label="底部导航"><button data-route="home" aria-current="${active === "home" ? "page" : "false"}">${icons.home}发现</button><button data-route="works" aria-current="${active === "works" ? "page" : "false"}">${icons.works}作品</button><button data-route="account" aria-current="${active === "account" ? "page" : "false"}">${icons.user}我的</button></nav></div>`
  }

  const creativeThemes = [
    { id: "character", number: "01", title: "原创角色", copy: "让自己画的角色做一个轻松小动作", material: "自己创作或已获明确授权的角色插画", example: "纸片小宇航员打招呼", actions: ["挥手", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创小宇航员插画"><circle cx="120" cy="112" r="86" fill="#b6a7ff" opacity=".12"/><path d="M83 77q37-54 74 0l9 55q-46 40-92 0z" fill="#e8e2ff"/><ellipse cx="120" cy="93" rx="37" ry="29" fill="#4c4979"/><circle cx="108" cy="94" r="4" fill="#fff"/><circle cx="133" cy="94" r="4" fill="#fff"/><path d="M86 148q34 22 68 0l12 41H74z" fill="#9e90ef"/><path d="M82 151 57 132" stroke="#e8e2ff" stroke-width="13" stroke-linecap="round"/><path class="wave-arm" d="M158 151 183 132" stroke="#e8e2ff" stroke-width="13" stroke-linecap="round"/><path d="M95 186v19m50-19v19" stroke="#e8e2ff" stroke-width="15" stroke-linecap="round"/></svg>' },
    { id: "pet", number: "02", title: "宠物趣事", copy: "用自己拍的宠物照片讲一个小笑话", material: "自己拍摄或已获授权的宠物照片", example: "小狗歪头发现玩具", actions: ["歪头", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创小狗插画"><circle cx="120" cy="112" r="86" fill="#ffd79b" opacity=".12"/><path d="M79 78q-25-18-30 20l29 25m83-45q25-18 30 20l-29 25" fill="#ae7c60"/><path d="M77 85q43-39 86 0l8 71q-50 35-101 0z" fill="#efd2ae"/><circle cx="97" cy="111" r="5" fill="#342b38"/><circle cx="143" cy="111" r="5" fill="#342b38"/><ellipse cx="120" cy="131" rx="10" ry="7" fill="#342b38"/><path d="M120 137q-4 12-14 8m14-8q4 12 14 8" fill="none" stroke="#342b38" stroke-width="3" stroke-linecap="round"/><path d="M88 173q32 14 64 0l12 32H76z" fill="#a888e3"/></svg>' },
    { id: "object", number: "03", title: "物品脑洞", copy: "让玩具和日常物品成为短片主角", material: "自己拍摄或已获授权的玩具、杯子等物品照片", example: "一只杯子开心转圈", actions: ["转圈", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创杯子插画"><circle cx="120" cy="112" r="86" fill="#9fe5de" opacity=".12"/><path d="M62 69h113l-12 101q-42 35-88 0z" fill="#8bded9"/><path d="M176 83q29 0 25 30-2 19-33 23" fill="none" stroke="#8bded9" stroke-width="13"/><circle cx="102" cy="113" r="5" fill="#1e5962"/><circle cx="139" cy="113" r="5" fill="#1e5962"/><path d="M108 134q13 13 25 0" fill="none" stroke="#1e5962" stroke-width="4" stroke-linecap="round"/><path d="M73 184h92" stroke="#cff8ee" stroke-width="9" stroke-linecap="round"/></svg>' },
  ]

  function petTrial() {
    return '<section class="pet-trial" aria-labelledby="pet-trial-title"><span class="pet-trial-kicker">真实模型试片 · 内测样本</span><h2 id="pet-trial-title">一张照片，生成 5 秒短片</h2><p>下方视频由 CC0 猫咪照片经 AI 模型生成，仅展示一次内部测试结果。尚未完成多样本质量验收，不代表每次生成效果，也不是可购买的效果。</p><div class="pet-trial-media"><figure><img src="/assets/pet-orange-source.jpg" alt="作为输入的橘猫原始照片" loading="lazy"><figcaption>输入照片</figcaption></figure><figure><video controls playsinline preload="none" poster="/assets/pet-orange-source.jpg" aria-label="橘猫照片生成的 5 秒 AI 模型试片"><source src="/assets/pet-orange-trial.mp4" type="video/mp4">浏览器暂不支持播放此视频。</video><figcaption>AI 模型试片 · 5 秒</figcaption></figure></div><p class="pet-trial-source">原图：<a href="https://commons.wikimedia.org/wiki/File:Bailey.jpg" target="_blank" rel="noopener noreferrer">Wikimedia Commons · CC0 1.0</a>。网页视频已压缩并加上“AI生成”标识，原始生成文件保存在内部验收记录中。</p></section>'
  }

  function publicCreativeEffects(themeId) {
    if (state.commerceStatus !== "ready" || !uploadsAllowed() || !generationAllowed()
      || internalAcceptanceLanding || generationAcceptanceRestricted()) return []
    const themeCategory = categories().find((item) => item.slug === themeId)
    return (themeCategory?.effects || []).filter((effect) => effect.preview_video_url && effect.variants?.length)
  }

  function homePage() {
    const creativeLive = creativeThemes.some((item) => publicCreativeEffects(item.id).length)
    const homeCategories = creativeLive
      ? categories().filter((item) => publicCreativeEffects(item.slug).length)
      : categories()
    const category = homeCategories.find((item) => item.slug === state.categorySlug) || homeCategories[0]
    const categoryTabs = homeCategories.map((item) => `<button class="segment" role="tab" data-category="${esc(item.slug)}" aria-selected="${item.slug === category?.slug}">${esc(item.name_zh)}</button>`).join("")
    const cards = (category?.effects || []).map((effect, index) => {
      const lowest = Math.min(...effect.variants.map((variant) => variant.coin_cost))
      return `<button class="effect-card" data-effect="${esc(effect.slug)}">${surface(effect, category, index)}<span class="card-shade"></span><span class="play-orb">${icons.play}</span><span class="card-meta"><small>${esc(effect.title_en)}</small><h2>${esc(effect.title_zh)}</h2><p>${effect.input_image_count} 张照片 · ${lowest} ✦ 起</p></span></button>`
    }).join("")
    const concepts = creativeThemes.map(({ id, number, title, copy }) => {
      const count = publicCreativeEffects(id).length
      return `<button class="concept-card" data-concept="${id}" aria-label="查看${title}创作流程"><span class="concept-number">${number}</span><span class="concept-status">${count ? `已开放 ${count} 个效果` : "流程演示"}</span><strong>${title}</strong><p>${copy}</p><span class="concept-link">${count ? "查看效果" : "查看方案"} ${icons.arrow}</span></button>`
    }).join("")
    const catalogAvailable = state.commerceStatus === "ready"
      && ((uploadsAllowed() && generationAllowed())
        || (internalAcceptanceLanding && state.commerce?.internal_sign_in_enabled === true)
        || (generationAcceptanceLanding && state.commerce?.generation_acceptance_mode === true))
    const catalogSection = !catalogAvailable
      ? `<div class="empty-panel" data-creative-preview-closed><h2>首批创作效果筹备中</h2><p>目前仅开放流程预览；暂不接收照片、生成任务或付款。</p></div>`
      : state.catalogError
      ? `<div class="catalog-error">现有目录暂时无法读取<br>${esc(state.catalogError)}<br><button class="secondary-button" data-retry-catalog>重新加载</button></div>`
      : `<div class="segmented-scroll" role="tablist">${categoryTabs}</div><div class="section-head"><div><div class="category-meta">${esc(category?.name_en || "")} / ${category?.effects?.length || 0} AI MOTIONS</div><h2>${creativeLive ? "已开放创作效果" : "现有内部验收效果"}</h2></div></div>${cards ? `<div class="effect-grid">${cards}</div>` : `<div class="empty-panel">${icons.layers}<h2>${state.catalog ? "该分类暂无效果" : "正在读取现有目录"}</h2><p>新主题完成测试和审核后会在这里展示。</p></div>`}`
    return shell(`<section class="page home-page page-enter">${header()}<div class="creative-intro"><span class="creative-kicker">VIREAL / CREATIVE STUDIO</span><h1>让好玩的想法<br><span>动起来</span></h1><p>用原创角色、宠物和日常物品创作轻松短动画。${creativeLive ? "已开放的效果可查看视频预览并按审核规则创作；其他主题仍可体验流程演示。" : "先体验创作流程；新效果尚未开放上传或生成。"}</p></div><div class="concept-grid" aria-label="创作主题流程演示">${concepts}</div>${catalogSection}<footer class="site-info-footer"><span>Vireal · 创意短动画</span><nav aria-label="服务信息"><a href="#terms">服务条款</a><a href="#privacy">隐私与数据</a><a href="#acceptable-use">可接受使用规则</a><a href="#refunds">付款与退款说明</a><a href="mailto:${esc(supportEmail())}">联系客服</a></nav></footer></section>`, "home")
  }

  function conceptPage(params) {
    const theme = creativeThemes.find((item) => item.id === params.get("theme")) || creativeThemes[0]
    const liveEffects = publicCreativeEffects(theme.id)
    const themeCategory = categories().find((item) => item.slug === theme.id)
    const action = theme.actions.includes(params.get("action")) ? params.get("action") : theme.actions[0]
    const motionClass = action === "挥手" ? "motion-wave" : action === "歪头" ? "motion-tilt" : action === "转圈" ? "motion-turn" : "motion-hop"
    const options = theme.actions.map((item) => `<button class="concept-action${item === action ? " selected" : ""}" data-concept-action="${esc(item)}" aria-pressed="${item === action}">${esc(item)}</button>`).join("")
    const availableCards = liveEffects.map((effect, index) => {
      const lowest = Math.min(...effect.variants.map((variant) => variant.coin_cost))
      return `<button class="effect-card" data-effect="${esc(effect.slug)}">${surface(effect, themeCategory, index)}<span class="card-shade"></span><span class="play-orb">${icons.play}</span><span class="card-meta"><small>${esc(effect.title_en)}</small><h2>${esc(effect.title_zh)}</h2><p>${effect.input_image_count} 张素材 · ${lowest} ✦ 起</p></span></button>`
    }).join("")
    const availableSection = liveEffects.length ? `<div class="concept-section"><h2>已开放效果</h2><p>以下效果提供视频预览；点击后查看素材要求、时长和实际价格。</p><div class="effect-grid">${availableCards}</div></div>` : ""
    const guard = liveEffects.length
      ? "上方动效仅为界面示意，并非 AI 生成结果。下方效果以各自视频预览为准；上传和生成仍受服务状态与审核规则限制。真人肖像、未授权角色与品牌形象不在首期素材范围内。"
      : "这是一页产品流程演示。尚未接收照片，也不会提交生成任务或扣费。真人肖像、未授权角色与品牌形象不在首期素材范围内。"
    return shell(`<section class="page screen-page concept-page page-enter">${header()}<button class="concept-back" data-route="home">${icons.back} 返回发现</button><div class="concept-eyebrow">PREVIEW / ${theme.number}</div><h1 class="screen-title">${theme.title}</h1><p class="concept-lead">${theme.copy}</p><div class="concept-stage ${motionClass}"><span class="stage-label">界面动效示意 · 非 AI 生成结果</span><div class="concept-art">${theme.art}</div><span class="stage-caption">${theme.example}</span></div><div class="concept-actions" role="group" aria-label="示意动作">${options}</div>${theme.id === "pet" ? petTrial() : ""}<div class="concept-section"><h2>创作流程</h2><ol class="concept-steps"><li><span>01</span><div><strong>准备素材</strong><p>${theme.material}</p></div></li><li><span>02</span><div><strong>选择动作</strong><p>${liveEffects.length ? "从已开放效果中选择固定动作，不输入自由指令。" : "拟从测试通过的固定动作中选择，不输入自由指令。"}</p></div></li><li><span>03</span><div><strong>审核与生成</strong><p>素材审核通过后才能生成；成片审核通过后才能查看、下载或分享。</p></div></li></ol></div>${availableSection}<div class="concept-guard"><strong>${liveEffects.length ? "创作说明" : "预发布阶段"}</strong><p>${guard}</p></div><button class="secondary-button concept-return" data-route="home">返回探索其他主题</button></section>`, "home")
  }

  function generatePage(params) {
    if (accountSetupRestricted()) return shell(`<section class="page screen-page">${header()}<h1>${paymentText("仅账号初始化验收", "Account setup only")}</h1><p>${paymentText("本次仅验证指定邮箱注册和登录，不开放支付、上传或生成，也不代表海外真实买家验收通过。", "Only the approved email may test signup and sign-in. No payment, uploads or generation; this is not overseas buyer acceptance.")}</p><button class="primary-button" data-route="wallet">${paymentText("查看钱包", "View wallet")}</button></section>`, "")
    if (paymentOnlyRestricted()) return shell(`<section class="page screen-page">${header()}<h1>${paymentText("支付专用验收", "Payment-only acceptance")}</h1><p>${paymentText("本次不开放上传或生成；余额保留不代表当前地区可以消费。", "Uploads and generation are unavailable. Retained credits do not grant service access in this region.")}</p><button class="primary-button" data-route="wallet">${paymentText("查看钱包", "View wallet")}</button></section>`, "")
    if (generationAcceptanceRestricted() && !state.appUser) return loginPage()
    if (generationAcceptanceRestricted() && !generationAcceptanceAllowed()) {
      const taskId = state.commerce?.generation_acceptance_task_id
      return shell(`<section class="page screen-page">${header()}<h1>${paymentText("一次性生成验收暂不可提交", "One-time generation unavailable")}</h1><p>${paymentText("未获授权、窗口已到期或名额已使用。只可查询已有任务，不会重新生成。", "Not authorized, expired or already used. Existing tasks remain readable; no resubmission.")}</p>${taskId ? `<button class="primary-button" data-open-task="${esc(taskId)}">${paymentText("查看已有任务", "View existing task")}</button>` : ""}</section>`, "")
    }
    if (generationAcceptanceRestricted() && !selectedVariant(effectBySlug(params.get("video")) || allEffects()[0])) {
      const pet = acceptanceEffectSlug().startsWith("pet-")
      return shell(`<section class="page screen-page">${header()}<h1>${pet ? paymentText("仅宠物动作 5 秒可验收", "Only pet motion / 5 seconds is permitted") : paymentText("仅单人舞蹈 5 秒可验收", "Only dance-1 / 5 seconds is permitted")}</h1><button data-effect="${esc(acceptanceEffectSlug())}" class="primary-button">${paymentText("前往验收效果", "Open acceptance effect")}</button></section>`)
    }
    if (!uploadsAllowed() || !generationAllowed()) {
      return shell(`<section class="page screen-page page-enter" data-service-closed>${header()}<h1 class="screen-title">${paymentText("创作暂未开放", "Creation unavailable")}</h1><div class="empty-panel"><h2>${paymentText("目前仅开放流程预览", "Creative preview only")}</h2><p>${paymentText("暂不接收照片、生成任务或付款。", "Uploads, generation and payments are unavailable.")}</p>${state.commerceStatus === "loading" ? `<p role="status">${paymentText("正在确认服务状态…", "Checking availability…")}</p>` : ""}<button class="secondary-button" data-refresh-availability>${paymentText("重新查询服务状态", "Check availability again")}</button></div><button class="primary-button" data-route="home">${paymentText("查看创作预告", "Explore creative previews")}</button></section>`, "")
    }
    const effect = effectBySlug(params.get("video")) || allEffects()[0]
    if (!effect) return homePage()
    const category = categoryFor(effect)
    const creativeTheme = creativeThemes.find((item) => item.id === category?.slug)
    const uploadTitle = creativeTheme
      ? ({ character: "上传原创角色插画", pet: "上传宠物照片", object: "上传物品照片" })[creativeTheme.id]
      : "上传你的照片"
    const uploadNoun = creativeTheme
      ? ({ character: "插画", pet: "宠物照片", object: "物品照片" })[creativeTheme.id]
      : "照片"
    const uploadHint = creativeTheme
      ? `${creativeTheme.material}；不含真人肖像`
      : "正面清晰 · 避免遮挡"
    const photoGuide = creativeTheme?.id === "pet"
      ? '<p class="upload-photo-guide">请选择单只猫或狗、脸和眼睛清晰、主体足够大的照片。闭眼或睡姿请选适合该姿态的效果；逆光、暗部遮住脸或背景有人时，审核可能要求换图。</p>'
      : ""
    const rightsCopy = creativeTheme
      ? "我拥有或已获明确授权使用这些素材；素材不含真人肖像、未授权角色或品牌形象，并同意用于 AI 生成。"
      : "我有权使用这些素材；如含人物，已取得本人同意，并同意用于 AI 生成。"
    const variant = selectedVariant(effect)
    const enough = state.wallet && variant && state.wallet.balance >= variant.coin_cost
    const uploaded = state.uploads.filter((entry) => entry?.id).length
    const uploading = state.uploads.some((entry) => entry?.pending)
    const awaitingReview = state.uploads.some((entry) => entry?.review_status === "pending")
    const uploadTiles = Array.from({ length: effect.input_image_count }, (_, index) => {
      const entry = state.uploads[index]
      return `<label class="upload-tile" aria-pressed="${Boolean(entry)}" aria-busy="${Boolean(entry?.pending)}"><input type="file" accept="image/jpeg,image/png,image/webp" data-upload-index="${index}" ${uploading ? "disabled" : ""}>${entry ? `<img src="${esc(entry.preview)}" alt="${entry.pending ? `正在上传${uploadNoun}` : `已上传${uploadNoun}`} ${index + 1}">${entry.review_status === "pending" ? '<span class="upload-review-badge">素材审核中</span>' : ""}<button class="remove-upload" type="button" data-remove-upload="${index}" ${uploading ? "disabled" : ""}>×</button>` : `<span class="upload-center"><span class="plus-ring">${icons.plus}</span><span class="upload-title">${effect.input_image_count === 2 ? `${uploadNoun} ${index + 1}` : `添加${uploadNoun}`}</span><span class="upload-hint">JPG / PNG / WebP</span></span>`}</label>`
    }).join("")
    const variants = (generationAcceptanceRestricted() ? [variant] : effect.variants).map((item) => `<button class="duration-button" data-variant="${item.id}" aria-pressed="${item.id === variant?.id}"><b>${item.duration_seconds} 秒</b><small>${item.coin_cost} ✦</small></button>`).join("")
    const recommendedEffects = (generationAcceptanceRestricted() ? [] : effect.recommendations || []).map((slug) => effectBySlug(slug)).filter(Boolean).slice(0, 2)
    const recommendations = recommendedEffects.map((item, index) => `<button class="recommend-card" data-effect="${esc(item.slug)}">${surface(item, categoryFor(item), index)}<strong>${esc(item.title_zh)}</strong></button>`).join("")
    let buttonText = "登录后生成"
    let disabled = false
    if (state.appUser) {
      buttonText = uploaded < effect.input_image_count ? `还需上传 ${effect.input_image_count - uploaded} 张照片` : awaitingReview ? "等待素材审核" : !enough ? "金币余额不足" : "确认并生成"
      disabled = uploaded < effect.input_image_count
    }
    if (awaitingReview) disabled = true
    if (uploading) { buttonText = "正在上传照片"; disabled = true }
    if (state.isSubmitting) { buttonText = "正在提交"; disabled = true }
    return shell(`<section class="page page-enter"><div class="detail-hero">${surface(effect, category)}<div class="detail-shade"></div><div class="detail-bar"><button class="icon-button" data-route="home">${icons.back}</button><button class="energy-pill" data-route="wallet">✦ ${state.wallet ? state.wallet.balance : "--"}</button></div><div class="hero-copy"><div class="eyeline">${esc(effect.title_en)}</div><h1>${esc(effect.title_zh)}</h1><p>${esc(effect.description || "上传素材，由 AI 生成自然流畅的动态时刻。")}</p></div></div><div class="generator-panel"><div class="panel-head"><div><h2>${esc(uploadTitle)}</h2><p>需要 ${effect.input_image_count} 张 · ${esc(uploadHint)}</p></div><span class="data-badge">${effect.input_image_count === 2 ? "双图生成" : "单图生成"}</span></div>${photoGuide}<label class="upload-rights"><input type="checkbox" data-rights-confirmed ${state.rightsConfirmed ? "checked" : ""}><span>${esc(rightsCopy)}</span></label><div class="upload-grid${effect.input_image_count === 2 ? " two" : ""}">${uploadTiles}</div>${state.uploadNotice ? `<p class="upload-review-note" role="status">${esc(state.uploadNotice)}</p>` : ""}${uploadReviewIssueNotices()}${awaitingReview ? `<div class="upload-review-actions"><p role="status">素材审核完成后才能提交生成；页面刷新后可恢复本账号的素材。</p><button class="secondary-button" data-refresh-upload-reviews ${state.uploadReviewRefreshing ? "disabled" : ""}>${state.uploadReviewRefreshing ? "正在查询…" : "刷新素材审核状态"}</button></div>` : ""}<div class="duration-wrap"><div class="field-label">选择时长 <span>实际金币价格</span></div><div class="duration-group">${variants}</div></div><div class="balance-line"><div><span>本次消耗</span><b>${variant?.coin_cost ?? "--"} ✦</b></div><div><span>剩余余额</span><b class="${state.appUser && !enough ? "insufficient" : ""}">${state.wallet ? state.wallet.balance : "登录后查看"} ${state.wallet ? "✦" : ""}</b></div><div><span>今日 / 并发可用</span><b>${state.wallet ? `${state.wallet.daily_remaining} / ${state.wallet.concurrent_remaining}` : "-- / --"}</b></div></div><button class="generate-button" data-generate ${disabled ? "disabled" : ""}>${buttonText}<small>${variant ? `${variant.coin_cost} ✦` : ""}</small></button></div>${recommendations ? `<div class="subsection"><div class="subsection-head"><h2>${esc(effect.recommendation_label || "同类推荐")}</h2><span>${recommendedEffects.length} 个效果</span></div><div class="recommend-grid">${recommendations}</div></div>` : ""}</section>`, "")
  }

  function taskVisual(task) {
    if (task?.status === "succeeded" && task.playback_url) return `<div class="ai-video-wrap"><video class="task-video" data-task-video="${esc(task.id)}" controls playsinline preload="metadata" src="${esc(task.playback_url)}"></video><span class="ai-video-badge">AI生成</span></div>`
    if (task?.content_review_status === "pending") return `<div class="status-visual"><div class="status-center"><div><span class="status-symbol failed">${icons.warning}</span><h2>作品审核中</h2><p>作品正在等待审核；如已提交举报，也会在此状态下处理。审核完成前暂不可播放或下载。</p></div></div></div>`
    const failed = task && ["failed", "canceled", "expired"].includes(task.status)
    return `<div class="status-visual">${task?.effect_slug ? surface(effectBySlug(task.effect_slug), categoryFor(effectBySlug(task.effect_slug))) : ""}<div class="status-center">${failed ? `<div><span class="status-symbol failed">${icons.warning}</span><h2>${statusText(task.status)}</h2><p>${esc(task.error || "请查看任务记录，或联系客服核查。")}</p><p>${task.coin_refunded_at ? "金币已退回钱包" : task.status === "expired" ? "素材保留期已结束或作品已删除；这不代表发生退款。" : "金币结算以钱包流水为准"}</p></div>` : `<div><div class="status-spinner"></div><h2>${statusText(task?.status || "pending")}</h2><p>${task?.status === "submission_unknown" ? "正在核对服务商状态，确认前不会自动退款，避免重复补偿。" : "生成将在后台继续，可以先去浏览其他效果。"}</p><div class="progress-track"><i></i></div></div>`}</div></div>`
  }

  function taskReportControls(task) {
    if (task.content_review_status === "pending") return '<p class="video-report-note" role="status">作品正在人工审核。请点击“刷新任务状态”查看审核结果。</p>'
    if (task.content_review_status === "removed") return `<p class="video-report-note" role="status">作品已下架。涉及的点数结算请查看钱包流水。${reviewAppealLink("task", task.id)}</p>`
    if (task.content_review_status === "rejected") return `<p class="video-report-note" role="status">作品未通过内容审核；涉及的点数结算请查看钱包流水。${reviewAppealLink("task", task.id)}</p>`
    if (task.content_review_status === "expired") return `<p class="video-report-note" role="status">作品审核超时；涉及的点数结算请查看钱包流水。${reviewAppealLink("task", task.id)}</p>`
    if (task.content_review_status === "dismissed") return `<p class="video-report-note" role="status">这条举报已处理。如有新证据，可以申请复核。${reviewAppealLink("task", task.id)}</p>`
    if (task.status !== "succeeded" || !task.playback_url) return ""
    return `<details class="video-report"><summary>举报该作品</summary><form data-report-task="${esc(task.id)}"><label>举报原因<select name="reason" required><option value="unsafe">不适宜或危险内容</option><option value="identity">未经授权的人物形象</option><option value="copyright">疑似侵权</option><option value="other">其他</option></select></label><label>补充说明（选填）<textarea name="details" maxlength="500" rows="3" placeholder="请描述需要核查的问题"></textarea></label><button class="secondary-button" type="submit" ${state.reportingTaskId ? "disabled" : ""}>${state.reportingTaskId === task.id ? "正在提交…" : "提交举报"}</button></form></details>`
  }

  function taskDelivery(task) {
    if (!task) return ""
    const deadline = task.expires_at ? formatDate(task.expires_at) : ""
    const ready = task.status === "succeeded" && task.playback_url && (!task.expires_at || Date.parse(task.expires_at) > Date.now())
    return `<div class="catalog-footer"><div><strong>${ready ? `作品保留至 ${esc(deadline)}` : "任务与钱包流水可供核查"}</strong><span>输入照片上传后保留 24 小时；成品保存成功后保留 24 小时，请及时下载。</span>${state.pollingError ? `<span role="status">状态更新暂时中断，正在重试；不会重新生成。</span>` : ""}</div></div><div class="status-actions"><button class="secondary-button" data-refresh-task="${esc(task.id)}">刷新任务状态</button>${ready ? `<button class="primary-button" data-download-task="${esc(task.id)}" ${state.savingTaskId ? "disabled" : ""}>${state.savingTaskId ? "正在下载…" : "下载 MP4"}</button><button class="secondary-button" data-share-task="${esc(task.id)}" ${state.savingTaskId ? "disabled" : ""}>系统保存/分享</button>` : ""}</div>${taskReportControls(task)}`
  }

  function generationPage(params) {
    const task = state.currentTask?.id === params.get("id") ? state.currentTask : state.tasks.find((item) => item.id === params.get("id"))
    if (!state.appUser) return loginPage()
    return shell(`<section class="page screen-page page-enter">${header()}<h1 class="screen-title">${esc(task?.effect_title || "生成任务")}</h1><p class="screen-copy">生成进度、结果与保留期限可在这里查看。</p><div class="status-panel">${taskVisual(task)}${taskDelivery(task)}<div class="status-actions"><button class="secondary-button" data-route="works">查看作品</button><button class="primary-button" data-route="home">继续浏览</button></div></div>${task ? `<div class="catalog-footer"><div><strong>${task.duration} 秒 · ${task.coin_cost ?? 0} ✦</strong><span>${esc(task.execution_type)} · ${esc(task.resolution)} · ${esc(task.aspect_ratio)}</span></div><span class="status-chip ${terminalStatuses.has(task.status) && task.status !== "succeeded" ? "failed" : "pending"}">${reviewAwareStatusText(task)}</span></div>` : '<div class="catalog-error">正在读取任务状态…</div>'}</section>`, "works")
  }

  function worksPage() {
    if (!state.appUser) return loginPage()
    const rows = state.tasks.map((task, index) => {
      const effect = effectBySlug(task.effect_slug)
      const category = categoryFor(effect)
      return `<div class="list-item"><button class="list-thumb" data-open-task="${task.id}">${effect ? surface(effect, category, index) : ""}</button><div class="list-content"><strong>${esc(task.effect_title || task.template_id)} · ${task.duration} 秒</strong><span>${formatDate(task.created_at)} · ${task.coin_cost ?? 0} ✦</span></div><button class="status-chip ${["failed", "canceled", "expired"].includes(task.status) ? "failed" : task.status === "succeeded" ? "" : "pending"}" data-open-task="${task.id}">${reviewAwareStatusText(task)}</button>${terminalStatuses.has(task.status) && task.status !== "expired" && task.content_review_status !== "pending" ? `<button class="icon-button" style="min-width:36px;min-height:36px" data-delete-task="${task.id}" aria-label="删除作品">${icons.trash}</button>` : ""}</div>`
    }).join("")
    return shell(`<section class="page screen-page page-enter">${header()}<h1 class="screen-title">我的作品</h1><p class="screen-copy">生成任务与结果统一保存在当前账户下。</p>${rows ? `<div class="list-stack">${rows}</div>` : `<div class="empty-panel">${icons.works}<h2>还没有作品</h2><p>你的生成任务与作品会显示在这里，可先到首页查看创作流程。</p><button class="primary-button" style="margin-top:18px;padding:0 20px" data-route="home">查看创作流程</button></div>`}</section>`, "works")
  }

  function walletPage() {
    if (!state.appUser) return loginPage()
    const wallet = state.wallet
    const ledger = (wallet?.ledger || []).map((item) => `<div class="ledger-row"><div><strong>${esc(item.reason)}</strong><small>${formatDate(item.created_at)} · ${esc(item.entry_type)}</small></div><b class="${item.delta > 0 ? "positive" : ""}">${item.delta > 0 ? "+" : ""}${item.delta} ✦</b></div>`).join("")
    const config = state.commerce
    const paymentOnly = config?.payment_only_acceptance_mode === true
    const offeredProducts = (config?.products || []).filter(product => !paymentOnly || (product.product_id === "coins_100" && product.coins === 100 && product.amount === 599 && product.currency === "USD"))
    const available = pilotCommerceAllowed() && !accountSetupRestricted() && config?.recharge_enabled && !wallet?.payment_hold && (!paymentOnly || (config.payment_only_acceptance_allowed && !config.payment_only_order_created && offeredProducts.length === 1))
    const resumeOrder = originalPaymentOrder()
    const replacementReady = Boolean(paymentCheckout()?.replacementOf)
    const privateOrderNotice = replacementReady
      ? paymentText("原单已单独获准换单；只可使用下方一次性替换入口，不可重付旧单。", "The original has a separately approved replacement. Use only the one replacement below; never repay the old order.")
      : resumeOrder ? paymentText("原订单尚未完成，可在下方继续同一笔付款；不要另建订单。", "The original order is unfinished. Continue the same payment below; do not create another order.")
      : config?.payment_only_order_created ? paymentText("唯一订单已创建，请查原单，不要再次付款。", "The single order already exists; check it, do not pay again.")
      : !available ? paymentText("新订单授权不可用或已到期。", "New-order authorization is unavailable or expired.")
      : paymentText("仅一笔 $5.99 / 100 金币，公众充值仍关闭。", "One USD 5.99 / 100-credit order only. Public recharge remains closed.")
    const paymentOnlyNotice = paymentOnly ? paymentText("支付专用验收：金币归当前登录账号，不归 PayPal 邮箱，付款人须本人确认。不开放注册、上传或生成；余额保留不代表当前地区可消费，仍按规则人工处理退款。请勿共享密码或验证码。", "Payment-only acceptance: credits belong to the signed-in account, not the PayPal email; the payer must personally approve. No signup, uploads or generation. Retained credits do not grant regional service access; refunds remain subject to manual review. Never share passwords or verification codes.") + " " + privateOrderNotice + (config.payment_only_expires_at ? ` ${paymentText("新订单授权截止", "New-order authorization expires")}: ${new Date(config.payment_only_expires_at).toLocaleString()}` : "") : ""
    const notice = wallet?.payment_hold ? paymentText("支付账户正在人工审核，请联系客服。", "Your payment account is under review. Please contact support.") : paymentOnly ? paymentOnlyNotice : config?.region_allowed === false ? paymentText("当前地区暂未开放充值。", "Recharge is unavailable in this region.") : config?.global_real_remaining === 0 ? paymentText("今日全站额度已用完，暂停新充值和生成。", "Daily generation capacity is exhausted. New recharge and generation are paused.") : state.commerceError || (!available ? paymentText("充值尚未开放；等待收款验收完成。", "Recharge will open after payment verification is complete.") : paymentText("注册不赠币；充值不会解除生成额度限制。", "No signup credits. Recharge does not bypass generation limits."))
    const products = available ? offeredProducts.map(product => `<button class="pack-button recharge-product ${product.product_id === state.rechargeProduct ? "selected" : ""}" data-recharge-product="${esc(product.product_id)}" aria-label="${product.coins} ✦ $${(product.amount / 100).toFixed(2)} USD" aria-pressed="${product.product_id === state.rechargeProduct}" ${available ? "" : "disabled"}><span><b>${product.coins} ✦</b><span>${paymentText("一次性充值", "One-time recharge")}</span></span><em>$${(product.amount / 100).toFixed(2)} USD</em></button>`).join("") : ""
    const orders = state.rechargeOrders.map(rechargeOrderRow).join("")
    if (available || resumeOrder || replacementReady) setTimeout(mountPayPal, 0)
    const resumeNotice = resumeOrder ? `<h2>${paymentText("继续支付原订单", "Continue original payment")}</h2><p class="screen-copy">${paymentText("仅恢复这一笔 $5.99 / 100 金币订单", "Resume only this USD 5.99 / 100-credit order")}: ${esc(resumeOrder.id)}</p>` : ""
    const replacementNotice = replacementReady ? `<h2>${paymentText("一次性授权换单", "One approved replacement")}</h2><p class="screen-copy">${paymentText("仅在 PayPal 已明确作废原单且管理员已授权后，可创建一笔 $5.99 / 100 金币替换单。不会取消、退款或重试原单；付款仍须本人确认。", "Only after PayPal explicitly voided the original and an administrator approved, create one USD 5.99 / 100-credit replacement. No cancellation, refund or retry of the original; the payer must personally approve.")}</p>` : ""
    return shell(`<section class="page screen-page wallet-page page-enter">${header()}<h1 class="screen-title">${paymentText("金币与充值", "Credits & recharge")}</h1><p class="screen-copy">${esc(notice)}</p><div class="wallet-card"><small>AVAILABLE BALANCE</small><strong>${wallet?.balance ?? "--"} ✦</strong><p>今日剩余 ${wallet?.daily_remaining ?? "--"} 次 · 当前可并发 ${wallet?.concurrent_remaining ?? "--"} 个任务</p><p>${paymentText("全站今日剩余", "Site daily capacity remaining")}: ${wallet?.global_real_remaining ?? config?.global_real_remaining ?? "--"} / ${config?.global_real_limit ?? 30}</p>${config?.resets_at ? `<p>${paymentText("额度恢复时间", "Capacity resets")}: ${esc(new Date(config.resets_at).toLocaleString())}</p>` : ""}</div>${products ? `<div class="pack-grid recharge-products">${products}</div>` : ""}${available || resumeOrder || replacementReady ? `<div id="paypalCheckout" class="profile-card">${resumeNotice}${replacementNotice}<p data-payment-message class="screen-copy">Loading PayPal…</p></div>` : ""}<p class="screen-copy">${available || resumeOrder || replacementReady ? paymentText("点击支付即确认服务条款与充值说明。", "By paying, you accept the terms and recharge information.") : paymentText("可查看服务条款、隐私说明及历史充值与退款帮助。", "Review the terms, privacy notice, and help for historical recharge and refunds.")} <a href="#terms">${paymentText("服务条款", "Terms")}</a> · <a href="#privacy">${paymentText("隐私", "Privacy")}</a> · <a href="#refunds">${paymentText("充值与退款帮助", "Recharge & refunds")}</a></p><button class="secondary-button" data-refresh-payments>${paymentText("刷新余额与充值记录", "Refresh balance & orders")}</button><div class="subsection-head"><h2>${paymentText("充值记录", "Recharge orders")}</h2></div><div class="profile-card">${orders || paymentText("暂无充值订单", "No recharge orders")}</div><div class="subsection-head" style="margin-top:24px"><h2>余额流水</h2><span>最近 50 条</span></div><div class="profile-card">${ledger || '<p class="screen-copy" style="margin:0">暂无金币流水</p>'}</div></section>`, "")
  }

  function accountPage() {
    if (!state.appUser) return loginPage()
    return shell(`<section class="page screen-page page-enter">${header()}<h1 class="screen-title">账户与偏好</h1><div class="profile-card"><div class="profile-row"><div class="profile-avatar">${esc((state.appUser.nickname || "VI").slice(0, 2).toUpperCase())}</div><div><strong>${esc(state.appUser.nickname || "Vireal User")}</strong><span style="display:block;margin-top:5px;color:#84979e;font-size:10px">${esc(state.appUser.id)}</span></div></div><div class="settings-list"><button data-route="wallet"><span><b>金币与额度</b><small>查看真实余额和流水</small></span>${icons.arrow}</button><button data-route="works"><span><b>作品记录</b><small>查看生成状态与结果</small></span>${icons.arrow}</button><button data-route="privacy"><span><b>隐私与数据</b><small>查看数据处理与联系信息</small></span>${icons.arrow}</button><button data-route="delete-account"><span><b>删除账户与个人数据</b><small>申请删除并查看处理进度</small></span>${icons.arrow}</button></div></div><button class="danger-button" style="width:100%;margin-top:14px" data-logout>退出登录</button></section>`, "account")
  }

  async function loadAccountDeletion() {
    const owner = state.appUser?.id
    const sessionId = currentAuth().session?.id
    if (!owner || !sessionId || state.deletion.status === "loading") return
    state.deletion = { status: "loading", policy: null, request: null, error: "" }
    if (route().name === "delete-account") render()
    try {
      const existing = await authFetch("/api/v1/app/users/me/deletion-request", { cache: "no-store" })
      const result = existing.status === 404
        ? { status: "policy", policy: await parseResponse(await authFetch("/api/v1/app/users/me/deletion-policy", { cache: "no-store" })), request: null, error: "" }
        : { status: "request", policy: null, request: await parseResponse(existing), error: "" }
      if (state.appUser?.id !== owner || currentAuth().session?.id !== sessionId) return
      state.deletion = result
    } catch (_) {
      if (state.appUser?.id !== owner || currentAuth().session?.id !== sessionId) return
      state.deletion = { status: "error", policy: null, request: null, error: "暂时无法读取删除账户流程，请稍后重试。" }
    }
    if (route().name === "delete-account") render()
  }

  function accountDeletionPage() {
    if (!state.appUser) return loginPage()
    const deletion = state.deletion
    if (deletion.status === "idle") setTimeout(loadAccountDeletion, 0)
    const content = deletion.status === "policy" && deletion.policy
      ? `<h2>申请删除账户与个人数据</h2><p class="screen-copy">提交后将停止新的充值、上传、生成和内容发布；已有订单与退款仍会处理。</p><p class="screen-copy">预计在 ${esc(deletion.policy.processing_days)} 天内完成删除，完成后会向你确认。申请回执不代表已经删除。</p><h2>需要保留的信息</h2><p class="screen-copy">${esc(deletion.policy.retention_notice)}</p><button class="danger-button" data-request-account-deletion>确认申请删除账户</button>`
      : deletion.status === "request" && deletion.request
        ? `<h2>${deletion.request.status === "completed" ? "账户删除已完成" : "删除申请已提交，尚未完成删除"}</h2><p class="screen-copy">申请时间：${esc(formatDate(deletion.request.requested_at))}</p><p class="screen-copy">预计完成：${esc(formatDate(deletion.request.due_at))}</p><h2>需要保留的信息</h2><p class="screen-copy">${esc(deletion.request.retention_notice)}</p><button class="secondary-button" data-refresh-account-deletion>刷新申请状态</button>`
        : deletion.status === "error"
          ? `<p class="screen-copy" role="alert">${esc(deletion.error)}</p><button class="secondary-button" data-refresh-account-deletion>重新读取</button>`
          : `<p class="screen-copy" role="status">${deletion.status === "submitting" ? "正在提交删除申请…" : "正在读取删除账户流程…"}</p>`
    return shell(`<section class="page screen-page page-enter">${header()}<h1 class="screen-title">删除账户</h1><div class="profile-card">${content}</div><button class="secondary-button" data-route="account">返回账户</button></section>`, "account")
  }

  async function submitAccountDeletion() {
    const owner = state.appUser?.id
    const sessionId = currentAuth().session?.id
    if (!owner || !sessionId || state.deletion.status !== "policy") return
    if (!window.confirm("确认申请删除整个账户与个人数据？提交后将停止新的交易和生成。")) return
    state.deletion = { ...state.deletion, status: "submitting" }
    render()
    try {
      const request = await parseResponse(await authFetch("/api/v1/app/users/me/deletion-request", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ confirm: true }),
      }))
      if (state.appUser?.id !== owner || currentAuth().session?.id !== sessionId) return
      state.deletion = { status: "request", policy: null, request, error: "" }
      void loadWallet(false)
    } catch (_) {
      if (state.appUser?.id !== owner || currentAuth().session?.id !== sessionId) return
      state.deletion = { status: "error", policy: null, request: null, error: "申请未确认提交成功，请重新读取申请状态；不要重复创建交易。" }
    }
    if (route().name === "delete-account") render()
  }

  function legalPage(kind) {
    if (creativePreviewOnly) {
      const support = esc(supportEmail())
      const heading = kind === "terms" ? "预览说明与使用规则" : kind === "privacy" ? "隐私与数据" : kind === "refunds" ? "付款与退款说明" : "可接受使用规则"
      const copy = kind === "terms"
        ? "本页面由李启辉（Vireal）提供，展示原创角色、宠物趣事和物品脑洞三个创作方向。主题页里的插画动效是界面示意，不是 AI 生成视频；宠物页另有一段真实 AI 模型内部试片，使用 CC0 原图，仍在质量验收中，不代表普遍效果。当前不提供账户注册、照片上传、视频生成或付款；演示内容不是可购买或可交付的商品。真实创作服务开放时将另行公布适用的功能、条款和价格。"
        : kind === "privacy"
          ? "本预览页面不要求注册，不提供照片上传、视频生成或付款，也不会向身份或支付服务发出请求。访问页面时，网站托管服务会处理提供页面所需的网络请求。如果你主动发邮件反馈，我们会使用邮件地址和内容回复并处理反馈。请勿在反馈邮件中发送敏感照片、证件或银行卡信息；如需查询或删除已发送的个人信息，请通过同一邮箱联系我们。真实创作服务开放前将更新适用的隐私说明。"
          : kind === "refunds"
            ? "本预览目前不收款，没有可购买的宠物视频商品或新订单，因此不会产生新的付款或退款。已有 Vireal 历史订单、金币余额或退款问题，请通过下方邮箱提供订单号申请人工核查；不要重复支付待确认的订单，也请勿在邮件中发送银行卡资料。未来如开放付费服务，会在购买前公布实际价格、交付内容、失败处理和适用的退款规则，保留法律赋予的权利。"
            : "本预览目前不接受用户素材或生成请求。未来如开放宠物照片动画，仅允许上传自己拍摄或已获授权的猫狗照片；不得提交真人肖像、未成年人形象、未经授权的角色或品牌素材，也不得用于色情或性暗示、暴力伤害、欺骗、骚扰、侵犯隐私、侵权或其他违法有害内容。我们会拒绝不符合规则的素材或请求；实际开放范围、审核与申诉流程将在正式服务启用前公布。"
      return shell(`<section class="page screen-page creative-preview-legal">${header()}<h1 class="screen-title">${heading}</h1><div class="profile-card"><p class="screen-copy">${esc(copy)}</p><p class="screen-copy">联系邮箱：<a href="mailto:${support}">${support}</a></p><p class="screen-copy">更新日期：${["acceptable-use", "refunds"].includes(kind) ? "2026-12-20" : "2026-12-19"}</p></div><button class="secondary-button" data-route="home">返回预览首页</button></section>`)
    }
    const texts = {
      terms: [paymentText("服务条款", "Terms of service"), paymentText("经营者：李启辉（品牌 Vireal）。Vireal 提供 AI 短视频生成服务，仅限已开放地区使用。原创角色、宠物和物品创意主题仍在设计中，尚未开放生成。现有受控效果如需人物照片，请仅上传你拥有使用权、获得照片中每位成年人物必要授权的素材。禁止未获授权的角色或肖像、侵权、色情、欺骗性及违法内容。生成可能失败或被安全规则拒绝；失败退回金币不代表现金退款。金币仅用于本站生成服务，不可转让、提现或作为通用支付工具。已购买金币不设自动到期；这不代表永久运营或永久保存素材。时长、价格、额度和结果保留时间以服务端说明为准。受控验收不代表公众注册或充值已经开放。", "Operator: Li Qihui (李启辉), trading as Vireal. Vireal provides AI short-video generation in supported regions. Original-character, pet, and object themes are still in design and are not available for generation. For existing controlled effects requiring human photos, upload only media you have rights to use and the necessary consent of every depicted adult. Unlicensed characters or likenesses, infringing, sexually explicit, deceptive, and illegal content are prohibited. Generation may fail or be rejected by safety rules; returned credits are not cash refunds. Credits are non-transferable, cannot be withdrawn, and are only usable for this service. Purchased credits have no automatic expiry; this is not a promise of perpetual operation or permanent media storage. Server-side pricing, limits and retention rules apply. Controlled acceptance does not mean public registration or recharge is open.")],
      privacy: [paymentText("隐私与数据", "Privacy & data"), paymentText("邮箱与身份验证由 Clerk 提供，历史 PayPal 订单由 PayPal 处理；新充值尚未开放，后续收款渠道获批后会更新说明。生成由模型服务商处理，文件存于私有 Cloudflare R2。本站不接收银行卡密码或支付密码。输入照片从上传起保留24小时，成品从保存成功起保留24小时；实际有效期以作品页面的服务端时间为准，播放链接短期有效。订单、账本和审计记录与媒体分别保留，以支持到账、退款和争议处理。请勿上传未经授权的个人信息。联系下方客服申请数据相关处理。", "Clerk handles identity verification. PayPal handled historical PayPal orders; new recharge is closed, and we will update this notice if a future payment provider is approved. Model providers process generation, and private Cloudflare R2 stores media. We do not collect card or payment passwords. Input images are retained for 24 hours from upload; results for 24 hours from successful persistence. The server deadline displayed with your work applies; playback links are short-lived. Orders, ledgers and audit records are retained separately for payment, refund and dispute handling. Do not upload unauthorized personal data. Contact support for data requests.")],
      "acceptable-use": [paymentText("可接受使用规则", "Acceptable use policy"), paymentText("仅可提交自己拥有使用权、且已取得照片中人物必要同意的素材。禁止未成年人形象、未经授权的真人肖像或角色、冒充他人、换脸或深度伪造，以及色情、性暗示、暴力伤害、骚扰、欺骗、侵犯隐私、侵权或其他违法有害内容。宠物新主题若开放，仅接受有权使用的猫狗照片，不接受人物照片。素材和结果可能接受审核；不符合规则的提交会被拒绝或停止交付。当前公众注册、充值和新主题生成尚未开放。", "Submit only media you have the right to use and for which every depicted person has given any necessary consent. Minors, unauthorized likenesses or characters, impersonation, face swaps, deepfakes, sexually explicit or suggestive, violent, harassing, deceptive, privacy-invasive, infringing, illegal, or harmful content are prohibited. If the new pet theme opens, it will accept only authorized cat and dog photos, not photos of people. Inputs and results may be reviewed; prohibited requests can be rejected or withheld. Public signup, recharge, and new theme generation remain closed.")],
      refunds: [paymentText("付款与退款说明", "Payment & refunds"), paymentText(
        state.commerce?.recharge_enabled === true
          ? "充值仅在页面显示可购买套餐、服务端确认开放时可用；价格和金币数量以钱包页面及服务端实际显示为准。注册不赠币。只有后端确认真实收款后才到账；显示待确认时请不要重复付款。每人每天最多5次，全站同时最多1个任务、每天最多30次真实生成，按UTC日界恢复。新注册、充值、上传和生成仅在北京时间09:00–23:00且运营人员在场时开放，离场或维护时暂停新业务；已有订单查询、结算和交付继续处理。充值不保证即时生成名额。退款请提供订单号联系人工客服，按照订单消费情况和适用规则审核，不影响适用法律赋予的权利。退款、拒付和撤销可能暂停新充值和生成，记录仍可查看。"
          : "目前不开放新充值，也没有可购买套餐。历史订单、金币余额和退款事项仍可联系客服处理；如果历史订单显示待确认，请勿重复付款。功能及价格将在重新开放时另行公布。退款请提供订单号联系人工客服，按照订单消费情况和适用规则审核，不影响适用法律赋予的权利。退款、拒付和撤销可能影响后续服务，历史记录仍可查看。",
        state.commerce?.recharge_enabled === true
          ? "Recharge is available only when purchasable packages appear and the server confirms availability. Prices and credit amounts shown in the wallet and by the server apply. No signup credits. Credits are issued only after server-side payment verification; do not repay a pending order. Limits: 5 submissions per user/day, 1 concurrent task site-wide, 30 site-wide submissions/day, resetting at UTC midnight. New registration, recharge, uploads and generation are available only while an operator is present between 09:00 and 23:00 Beijing time; new business pauses when unattended or under maintenance, while existing order queries, settlement and delivery continue. Recharge does not reserve generation capacity. Contact support with your order ID for manual refund review under applicable rules and legal rights. Refunds, disputes and reversals may suspend new purchases and generation while records remain available."
          : "New recharge is closed and no packages are available for purchase. Contact support about historical orders, credit balances, or refunds. Do not repay a historical order that is still pending. Features and prices will be announced if the service reopens. Contact support with your order ID for manual refund review under applicable rules and legal rights. Refunds, disputes and reversals may affect future service; historical records remain available."
      )],
    }
    const [title, baseCopy] = texts[kind]
    const copy = kind === "terms" && creativeThemes.some((item) => publicCreativeEffects(item.id).length)
      ? baseCopy.replace(
        "原创角色、宠物和物品创意主题仍在设计中，尚未开放生成。",
        "原创角色、宠物和物品创意主题仅在对应效果展示于目录且上传、生成均开放时提供创作；其他主题仍为流程演示。首期新主题不接受真人肖像。"
      ).replace(
        "Original-character, pet, and object themes are still in design and are not available for generation.",
        "Original-character, pet, and object themes are available only for effects shown in the catalog while uploads and generation are open. Other themes remain previews. New themes do not accept real-person likenesses."
      )
      : baseCopy
    const labelDisclosure = kind === "terms" ? `<p class="screen-copy">新生成视频在起始画面显示“AI生成”，播放页持续提示，导出 MP4 写入可核验的 AIGC 元数据。请保留这些标识；分享时主动声明内容由 AI 生成。</p><p class="screen-copy">Newly generated videos show an AI-generated label at the opening, keep a playback notice, and include traceable AIGC metadata in the exported MP4. Keep these labels and disclose AI generation when sharing.</p>` : ""
    const support = supportEmail()
    return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${esc(title)}</h1><div class="profile-card"><p class="screen-copy">${esc(copy)}</p>${labelDisclosure}<p class="screen-copy">${paymentText("客服", "Support")}: <a href="mailto:${esc(support)}">${esc(support)}</a></p><p class="screen-copy">${kind === "refunds" ? "2026-12-20" : "2026-12-07"}</p></div><button class="secondary-button" data-route="home">${paymentText("返回首页", "Back to home")}</button></section>`)
  }

  function stopAuthMountWatch() {
    clearTimeout(authMountTimer)
    authMountObserver?.disconnect()
    authMountObserver = null
  }

  function authFeedback() {
    const root = document.getElementById("clerkSignIn")
    const code = state.authErrorCode || (state.commerceStatus === "error" ? "AVAILABILITY_UNAVAILABLE" : "")
      || (currentAuth().session && state.authReady && !state.authSyncing && !state.appUser ? "AUTH_SYNC_FAILED" : "")
    if (code) return `<p role="alert" class="inline-error" data-auth-error>${paymentText("安全登录暂不可用，请稍后重试。", "Secure sign-in is unavailable. Please retry.")} (${esc(code)})</p><button class="secondary-button" data-retry-auth>${paymentText("重新载入登录", "Reload sign-in")}</button>`
    const message = state.authSyncing || currentAuth().session ? paymentText("正在同步登录状态…", "Synchronizing sign-in…")
      : !window.VirealClerk ? paymentText("正在载入安全登录…", "Loading secure sign-in…")
      : state.commerceStatus !== "ready" ? paymentText("正在确认服务状态…", "Checking availability…")
      : root?.dataset.clerkUiReady ? paymentText("安全邮箱验证", "Secure email verification")
      : paymentText("正在载入登录表单…", "Loading sign-in form…")
    return `<p id="clerkStatus" role="status" class="network-badge">${message}</p>`
  }

  function updateAuthFeedback() {
    const feedback = document.getElementById("authFeedback")
    if (feedback) feedback.innerHTML = authFeedback()
  }

  function watchAuthMount(root) {
    stopAuthMountWatch()
    const inspect = () => {
      if (!root.isConnected) { stopAuthMountWatch(); return }
      if (!root.querySelector("input, button")) return
      root.dataset.clerkUiReady = "true"
      stopAuthMountWatch()
      updateAuthFeedback()
    }
    authMountObserver = new MutationObserver(inspect)
    authMountObserver.observe(root, { childList: true, subtree: true })
    authMountTimer = setTimeout(() => {
      stopAuthMountWatch()
      if (root.isConnected && !root.dataset.clerkUiReady) {
        state.authErrorCode = "AUTH_FORM_TIMEOUT"
        render()
      }
    }, AUTH_WAIT_MS)
    inspect()
  }

  function loginPage() {
    const controlled = route().name === "controlled-register"
    const signup = signupRoutes.includes(route().name)
    const internalSignIn = !signup && internalAcceptanceLanding && state.commerce?.internal_sign_in_enabled === true
    if (stagingLoginView()) {
      if (!stagingSignInAllowed()) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("预发布登录验收", "Staging sign-in acceptance")}</h1><p class="screen-copy" role="status">${state.commerceStatus === "loading" ? paymentText("正在核对验收状态…", "Checking acceptance availability…") : paymentText("验收入口未开放或已过期。普通地区与业务限制保持不变。", "Acceptance is unavailable or expired. Ordinary region and business restrictions remain unchanged.")}</p><button data-route="home">${paymentText("浏览效果", "Browse effects")}</button></section>`)
      if (state.appUser) return accountPage()
      setTimeout(mountSignIn, 0)
      return shell(`<section class="page screen-page"><h1 class="screen-title">${paymentText("预发布短时登录验收", "Temporary staging sign-in acceptance")}</h1><p class="screen-copy">${paymentText("仅指定既有测试账号，由本人输入密码和验证码。不开放注册、充值、上传或生成。", "Only the existing approved test account. Enter your own password and verification code. No signup, recharge, uploads or generation.")}</p><p class="screen-copy">${paymentText("授权截止", "Authorization expires")}: ${esc(new Date(state.commerce.staging_sign_in_expires_at).toLocaleString())}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div><button data-route="home">${paymentText("结束验收并返回浏览", "Leave acceptance and browse")}</button></section>`)
    }
    if (signup && generationAcceptanceRestricted()) return shell(`<section class="page screen-page">${header()}<h1>${paymentText("注册暂未开放", "Registration is not yet open")}</h1><button data-route="login">${paymentText("已有账号登录", "Sign in")}</button></section>`)
    if ((state.commerce?.region_allowed === false || accountSetupRestricted()) && (signup ? !signupAvailable(controlled) : !signInRegionAllowed())) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("当前地区暂未开放服务", "Service unavailable in this region")}</h1><p class="screen-copy">${paymentText("你仍可浏览公开效果。", "You can still browse public effects.")}</p><button data-route="home" class="primary-button">${paymentText("浏览效果", "Browse effects")}</button></section>`)
    if (controlled && !signupAvailable(true)) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("受控注册需要有效邀请", "A valid controlled invitation is required")}</h1><p class="screen-copy">${paymentText("仅限获授权邮箱，且必须在已开放地区完成。公众注册和充值仍未开放。", "Only the approved email may register in a supported region. Public signup and recharge remain closed.")}</p><button data-route="login" class="secondary-button">${paymentText("已有账号登录", "Sign in")}</button></section>`)
    if (signup && !controlled && !signupAvailable(false)) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("注册暂未开放", "Registration is not yet open")}</h1><p class="screen-copy">${esc(state.commerceError || paymentText("请通过获授权的受邀入口继续。", "Continue through an authorized invitation entry."))}</p><button data-route="login" class="secondary-button">${paymentText("已有账号登录", "Sign in")}</button></section>`)
    // A session does not override signup, invitation or regional restrictions.
    if (state.appUser) return accountPage()
    setTimeout(mountSignIn, 0)
    if (!signup && generationAcceptanceLanding && state.commerce?.generation_acceptance_sign_in_enabled) return shell(`<section class="page screen-page">${header()}<h1>${paymentText("一次性生成验收登录", "One-time generation sign-in")}</h1><p>${paymentText("仅指定既有账号。到期后仅可查看已有任务，不开放注册或充值。", "Selected existing account only. Read existing tasks after expiry. No signup or recharge.")}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div></section>`)
    if (accountSetupRestricted()) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${signup ? paymentText("验证邮箱，创建账号", "Verify your email to register") : paymentText("受控账号登录", "Controlled account sign-in")}</h1><p class="screen-copy">${paymentText("仅指定邮箱的短时账号初始化验收，初始余额为零。请本人验证邮箱并设置密码。不开放支付、上传或生成，不代表海外真实注册验收通过。", "Temporary account setup for the approved email only, with zero initial credits. Personally verify your email and set your password. No payment, uploads or generation; not overseas registration acceptance.")}</p><p class="screen-copy">${paymentText("授权截止", "Authorization expires")}: ${esc(new Date(state.commerce.controlled_account_setup_expires_at).toLocaleString())}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div></section>`)
    if (!signup && paymentOnlyLanding && state.commerce?.payment_only_sign_in_enabled) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("支付专用验收登录", "Payment-only acceptance sign-in")}</h1><p class="screen-copy">${paymentText("仅指定既有账号可进行一笔支付到账验收。不开放注册、上传或生成。不要共享密码或验证码。", "One payment/credit check for the selected existing account only. No signup, uploads or generation. Never share passwords or verification codes.")}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div></section>`)
    if (internalSignIn) return shell(`<section class="page screen-page">${header()}<h1 class="screen-title">${paymentText("内部验收登录", "Internal acceptance sign-in")}</h1><p class="screen-copy">${paymentText("仅已授权的既有账号可进行内部上传和生成验收，不创建账号、不开放充值、不免除费用与限额。请本人设置密码。", "Only the approved existing account may test uploads and generation. No account creation, recharge, free credits or quota exemption. Set your own password.")}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div></section>`)
    return shell(`<section class="page screen-page page-enter"><header><button class="icon-button" data-route="home">${icons.back}</button><span class="brand-mark">VIREAL</span></header><h1 class="screen-title">${signup ? paymentText("验证邮箱，创建账号", "Verify your email to register") : "登录后继续创作"}</h1><p class="screen-copy">${controlled ? paymentText("仅限获授权邮箱受控注册，初始余额为零。请本人验证邮箱并设置密码；公众注册和充值仍关闭。", "Controlled signup for the approved email only, with zero initial credits. Verify your email and set your own password. Public signup and recharge remain closed.") : signup ? (state.commerce?.pilot_mode === true ? paymentText("仅限最多5位受邀用户。请使用受邀邮箱完成验证；注册不赠币，充值和生成仍受各自开关及额度限制。", "Limited to five invited users. Verify your invited email. No signup credits; payment and generation keep their own switches and quotas.") : paymentText("无需邀请，注册不赠币。请先阅读服务条款与隐私说明。", "No invitation required. No signup credits. Please read the terms and privacy notice.")) : "登录用于同步金币、额度、任务状态和作品记录。"}</p><div id="clerkSignIn" class="clerk-mount"></div><div id="authFeedback" aria-live="polite">${authFeedback()}</div>${state.commerce?.registration_enabled ? `<button class="secondary-button" data-route="${signup ? "login" : "register"}">${signup ? paymentText("已有账号登录", "Sign in") : paymentText("没有账号？免费注册", "New here? Register")}</button>` : ""}<p class="screen-copy"><a href="#terms">${paymentText("服务条款", "Terms")}</a> · <a href="#privacy">${paymentText("隐私说明", "Privacy")}</a> · <a href="#acceptable-use">${paymentText("可接受使用规则", "Acceptable use")}</a> · <a href="#refunds">${paymentText("付款与退款说明", "Payment & refunds")}</a></p></section>`)
  }

  function shell(content, activeNav = null) {
    if (creativePreviewOnly) activeNav = null
    const previewFooter = creativePreviewOnly ? `<footer class="creative-preview-footer"><span>Vireal · 创意短动画预览</span><nav aria-label="预览信息"><a href="#terms">预览说明</a><a href="#privacy">隐私与数据</a><a href="#acceptable-use">可接受使用规则</a><a href="#refunds">付款与退款说明</a><a href="mailto:${esc(supportEmail())}">联系邮箱</a></nav></footer>` : ""
    // Preview pages scroll inside .page; a footer outside it sits behind that
    // absolutely positioned surface and cannot be reached visually.
    const pageContent = creativePreviewOnly ? content.replace(/<\/section>$/, `${previewFooter}</section>`) : content
    return `<main class="phone-shell${activeNav === null ? "" : " has-nav"}">${pageContent}${activeNav === null ? "" : nav(activeNav)}</main>`
  }

  function render() {
    const current = route()
    const loginRoot = document.getElementById("clerkSignIn")
    const showsLogin = ["login", "staging-login", ...signupRoutes].includes(current.name) || (!state.appUser && ["generation", "works", "wallet", "account", "delete-account"].includes(current.name))
    const canSignup = signupAvailable(current.name === "controlled-register")
    const keepLogin = loginRoot?.dataset.clerkMounted && showsLogin && !state.appUser
      && !currentAuth().session && !state.authErrorCode && ((state.commerceStatus === "ready" && signInRegionAllowed())
        // Preserve entered sign-in data during revalidation, never mount a new
        // form or preserve signup on unknown availability. Errors/denial unmount.
        || (state.commerceStatus === "loading" && loginRoot.dataset.clerkKind === "login"
          && (!stagingLoginView() || stagingSignInWindowOpen())))
      && (!signupRoutes.includes(current.name) || canSignup)
      && loginRoot.dataset.clerkKind === (signupRoutes.includes(current.name) ? "register" : "login")
    if (keepLogin) { updateAuthFeedback(); return }
    stopAuthMountWatch()
    if (loginRoot?.dataset.clerkMounted) {
      try { window.VirealClerk?.[loginRoot.dataset.clerkKind === "register" ? "unmountSignUp" : "unmountSignIn"]?.(loginRoot) } catch (_) {}
    }
    if (!generationAllowed()) document.getElementById("overlayRoot").innerHTML = ""
    const pages = {
      home: homePage,
      concept: () => conceptPage(current.params),
      generate: () => generatePage(current.params),
      generation: () => generationPage(current.params),
      works: worksPage,
      wallet: walletPage,
      account: accountPage,
      "delete-account": accountDeletionPage,
      login: loginPage,
      "staging-login": loginPage,
      register: loginPage,
      "controlled-register": loginPage,
      terms: () => legalPage("terms"),
      privacy: () => legalPage("privacy"),
      "acceptable-use": () => legalPage("acceptable-use"),
      refunds: () => legalPage("refunds"),
    }
    const checkoutRoot = document.getElementById("paypalCheckout")
    const keepCheckout = current.name === "wallet" && paymentCheckout()
      && paypalMounts.get(checkoutRoot)?.context === paymentContext()
    if (!keepCheckout) releasePayPal(checkoutRoot)
    const page = ["concept", "generate", "generation"].includes(current.name)
      ? `${current.name}:${current.params.get("theme") || current.params.get("video") || current.params.get("id") || ""}`
      : current.name
    const active = document.activeElement
    const focusedAction = requestedActionFocus || (active && app().contains(active) && active.matches("[data-concept-action]")
      ? active.dataset.conceptAction : null)
    requestedActionFocus = null
    const headingWasFocused = active && app().contains(active) && active.matches("h1")
    app().innerHTML = (pages[current.name] || homePage)()
    if (state.appUser && ["generate", "wallet", "account"].includes(current.name)) app().querySelector(".page")?.insertAdjacentHTML("afterbegin", internalAcceptanceNotice())
    // Balance/order polling must not reinitialize the SDK or payment session.
    if (keepCheckout) document.getElementById("paypalCheckout")?.replaceWith(checkoutRoot)
    const routeChanged = page !== renderedPage
    renderedPage = page
    if (!location.hash.startsWith("#/") && (routeChanged || headingWasFocused)) {
      const heading = app().querySelector("h1")
      if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }) }
    } else if (focusedAction) {
      const selected = [...app().querySelectorAll("[data-concept-action]")].find((button) => button.dataset.conceptAction === focusedAction)
      selected?.focus({ preventScroll: true })
    }
    document.querySelectorAll("video[autoplay], .effect-card video").forEach((video) => video.play?.().catch(() => {}))
  }

  function mountSignIn() {
    const root = document.getElementById("clerkSignIn")
    const clerk = window.VirealClerk
    if (!root || !clerk || currentAuth().session || root.dataset.clerkMounted || state.authErrorCode
      || state.commerceStatus !== "ready" || !signInRegionAllowed()) return
    const controlled = route().name === "controlled-register"
    const signup = signupRoutes.includes(route().name)
    if (signup && !signupAvailable(controlled)) return
    try {
      const afterLogin = sessionStorage.getItem("vireal-after-login") || "#account"
      const stagingSignIn = stagingLoginView()
      state.authView = stagingSignIn ? "staging-login" : controlled ? "controlled-register" : signup ? "register" : "login"
      const internalQuery = generationAcceptanceLanding ? "?generation_acceptance=1" : paymentOnlyLanding ? "?payment_only_acceptance=1" : internalAcceptanceLanding ? "?internal_acceptance=1" : (invitationLanding || accountSetupLoginLanding) && accountSetupRestricted() ? "?controlled_account_setup=1" : ""
      root.dataset.clerkKind = signup ? "register" : "login"
      root.dataset.clerkMounted = "true"
      const stagingURL = `${location.origin}/?staging_login_acceptance=1#staging-login`
      clerk[signup ? "mountSignUp" : "mountSignIn"](root, { routing: "hash", withSignUp: false, signInUrl: stagingSignIn ? stagingURL : `${location.origin}/${internalQuery}#login`, signUpUrl: controlled ? `${location.origin}/?controlled_registration=1` : pilotLanding ? `${location.origin}/?pilot=1#register` : `${location.origin}/#register`, forceRedirectUrl: stagingSignIn ? stagingURL : `${location.origin}/${internalQuery}${afterLogin}`, appearance: { elements: !signup && !signupAvailable(false) ? { footerAction: { display: "none" } } : {}, variables: { colorPrimary: "#71d8ed", colorBackground: "#151a1d", colorText: "#f7fbfc", colorInputBackground: "#0d1113", colorInputText: "#f7fbfc", borderRadius: "0.9rem" } } })
      watchAuthMount(root)
    } catch (_) {
      state.authErrorCode = "AUTH_MOUNT_FAILED"
      render()
    }
  }

  function uploadStoreKey(owner = state.appUser?.id, slug = state.uploadEffectSlug) {
    return owner && slug ? `vireal-review-uploads:${owner}:${slug}` : ""
  }

  function uploadIssueStoreKey(owner = state.appUser?.id, slug = state.uploadEffectSlug) {
    return owner && slug ? `vireal-review-issues:${owner}:${slug}` : ""
  }

  function recordUploadReviewIssue(id, status) {
    if (!id || state.uploadReviewIssues.some((issue) => issue.id === id)) return
    state.uploadReviewIssues = [...state.uploadReviewIssues, { id, status }].slice(-9)
    const key = uploadIssueStoreKey()
    try { if (key) sessionStorage.setItem(key, JSON.stringify(state.uploadReviewIssues)) } catch (_) { /* The current review state still blocks generation. */ }
  }

  function restoreUploadReviewIssues(slug) {
    const key = uploadIssueStoreKey(state.appUser?.id, slug)
    if (!key) return []
    try {
      const saved = JSON.parse(sessionStorage.getItem(key) || "[]")
      if (!Array.isArray(saved)) return []
      return saved.filter((issue) => typeof issue?.id === "string" && issue.id.length <= 128 && ["rejected", "expired"].includes(issue.status)).slice(-9)
    } catch (_) { return [] }
  }

  function uploadReviewIssueNotices() {
    return state.uploadReviewIssues.map((issue) => `<p class="upload-review-note" role="status">照片 ${esc(issue.id)} ${issue.status === "rejected" ? "未通过审核" : "已过期"}；如需复核，请提供素材编号。${reviewAppealLink("upload", issue.id)}</p>`).join("")
  }

  function rememberUploads() {
    const key = uploadStoreKey()
    if (!key) return
    const entries = state.uploads.map((item) => item?.id ? { id: item.id, expires_at: item.expires_at } : null)
    if (entries.some(Boolean)) sessionStorage.setItem(key, JSON.stringify(entries))
    else sessionStorage.removeItem(key)
  }

  async function restoreUploads(slug) {
    const owner = state.appUser?.id
    const key = uploadStoreKey(owner, slug)
    if (!key) return
    let saved
    try { saved = JSON.parse(sessionStorage.getItem(key) || "[]") } catch (_) { saved = [] }
    if (!Array.isArray(saved)) return
    let hadError = false
    for (let index = 0; index < saved.length; index++) {
      const entry = saved[index]
      if (!entry?.id || state.uploads[index]) continue
      try {
        const upload = await parseResponse(await authFetch(`/api/v1/app/uploads/${encodeURIComponent(entry.id)}`))
        if (state.appUser?.id !== owner || state.uploadEffectSlug !== slug) return
        if (state.uploads[index]) continue
        const currentEffect = effectBySlug(slug)
        if (!currentEffect || upload.effect_id !== currentEffect.id) {
          state.uploadNotice = "之前的照片不属于当前效果，请重新上传。"
          continue
        }
        if (upload.review_status === "rejected" || upload.review_status === "expired" || Date.parse(upload.expires_at) <= Date.now()) {
          recordUploadReviewIssue(entry.id, upload.review_status === "rejected" ? "rejected" : "expired")
          state.uploadNotice = "之前的照片未通过审核或已过期，请重新上传。"
          continue
        }
        const response = await authFetch(`/api/v1/app/uploads/${encodeURIComponent(entry.id)}/content`)
        if (!response.ok || !response.headers.get("content-type")?.startsWith("image/")) throw new Error("Image preview unavailable")
        const preview = URL.createObjectURL(await response.blob())
        if (state.appUser?.id !== owner || state.uploadEffectSlug !== slug || state.uploads[index]) { URL.revokeObjectURL(preview); continue }
        state.uploads[index] = { ...upload, preview }
      } catch (_) {
        hadError = true
        state.uploadNotice = "照片状态暂时无法恢复，请稍后刷新页面。"
      }
    }
    if (state.appUser?.id !== owner || state.uploadEffectSlug !== slug) return
    if (!hadError) rememberUploads()
    render()
  }

  function enterEffect(slug) {
    if (!state.appUser || !slug || state.uploadEffectSlug === slug) return
    state.uploads.forEach((item) => item?.preview && URL.revokeObjectURL(item.preview))
    state.uploads = []
    state.uploadEffectSlug = slug
    state.uploadNotice = ""
    state.uploadReviewIssues = restoreUploadReviewIssues(slug)
    state.rightsConfirmed = false
    void restoreUploads(slug)
  }

  async function refreshUploadReviews() {
    if (state.uploadReviewRefreshing || !state.appUser) return
    const owner = state.appUser.id
    const slug = state.uploadEffectSlug
    state.uploadReviewRefreshing = true
    try {
      let changed = false
      for (let index = 0; index < state.uploads.length; index++) {
        const entry = state.uploads[index]
        if (!entry?.id || entry.review_status !== "pending") continue
        const upload = await parseResponse(await authFetch(`/api/v1/app/uploads/${encodeURIComponent(entry.id)}`))
        if (state.appUser?.id !== owner || state.uploadEffectSlug !== slug || state.uploads[index]?.id !== entry.id) return
        if (upload.effect_id !== effectBySlug(slug)?.id) {
          if (entry.preview) URL.revokeObjectURL(entry.preview)
          state.uploads[index] = null
          state.uploadNotice = "照片不属于当前效果，请重新上传。"
        } else if (upload.review_status === "rejected" || upload.review_status === "expired") {
          if (entry.preview) URL.revokeObjectURL(entry.preview)
          recordUploadReviewIssue(entry.id, upload.review_status)
          state.uploads[index] = null
          state.uploadNotice = "照片未通过审核或已过期，请更换素材。"
        } else state.uploads[index] = { ...entry, ...upload }
        changed = true
      }
      if (changed) rememberUploads()
    } catch (error) {
      toast(`素材审核状态暂时无法更新：${errorDetail(error)}`, true)
    } finally {
      state.uploadReviewRefreshing = false
      render()
    }
  }

  async function uploadImage(index, file) {
    if (!uploadsAllowed()) return toast(paymentText("上传暂未开放", "Uploads are unavailable"), true)
    if (paymentOnlyRestricted() || accountSetupRestricted()) return
    if (generationAcceptanceRestricted() && (!generationAcceptanceAllowed() || index !== 0 || !selectedVariant(effectBySlug(route().params.get("video")) || allEffects()[0]))) return
    if (!requireAuth(location.hash)) return
    if (state.uploads.some((entry) => entry?.pending)) return
    const effect = effectBySlug(route().params.get("video")) || allEffects()[0]
    if (!effect?.id) return toast("当前效果不可用，请刷新效果目录", true)
    const creativeTheme = creativeThemes.find((item) => item.id === categoryFor(effect)?.slug)
    if (!state.rightsConfirmed) return toast(creativeTheme
      ? "请先确认素材使用权，且素材不含真人肖像、未授权角色或品牌形象"
      : "请先确认你有权使用素材，并已取得相关人物同意", true)
    if (!file?.type.startsWith("image/")) return toast("请选择 JPG、PNG 或 WebP 图片", true)
    const previousPreview = state.uploads[index]?.preview
    const preview = URL.createObjectURL(file)
    state.uploads[index] = { preview, pending: true }
    render()
    const body = new FormData()
    body.append("file", file)
    body.append("rights_confirmed", "true")
    body.append("effect_id", effect.id)
    try {
      const payload = await parseResponse(await authFetch("/api/v1/app/uploads/images", { method: "POST", body }))
      if (previousPreview) URL.revokeObjectURL(previousPreview)
      state.uploads[index] = { ...payload, preview }
      rememberUploads()
      const noun = creativeTheme ? "素材" : "照片"
      toast(payload.review_status === "pending" ? `${noun} ${index + 1} 已上传，等待素材审核` : `${noun} ${index + 1} 上传成功`)
    } catch (error) {
      URL.revokeObjectURL(preview)
      state.uploads[index] = null
      rememberUploads()
      toast(`上传失败：${errorDetail(error)}`, true)
    }
    render()
  }

  function confirmGeneration(effect, variant) {
    if (!generationAllowed()) return
    const root = document.getElementById("overlayRoot")
    root.innerHTML = `<div class="drawer-root" data-close-drawer><section class="drawer" role="dialog" aria-modal="true"><h2>确认生成</h2><p>价格和模型配置将由服务端再次校验，客户端不能修改实际扣币金额。</p><div class="confirm-detail"><span>${esc(effect.title_zh)} · ${variant.duration_seconds} 秒</span><strong>本次消耗 ${variant.coin_cost} ✦</strong><span>生成后可在“作品”中查看进度。</span></div><div class="drawer-actions"><button class="secondary-button" data-close-drawer>取消</button><button class="primary-button" data-confirm-generation>确认并生成</button></div></section></div>`
  }

  async function createTask() {
    if (!generationAllowed()) return toast(paymentText("生成暂未开放", "Generation is unavailable"), true)
    if (paymentOnlyRestricted() || accountSetupRestricted()) return
    if (generationAcceptanceRestricted() && !generationAcceptanceAllowed()) return
    if (state.isSubmitting) return
    const current = route()
    const effect = effectBySlug(current.params.get("video")) || allEffects()[0]
    const variant = selectedVariant(effect)
    if (!effect || !variant) return
    if (state.uploads.some((item) => item?.review_status === "pending")) return toast("请等待素材审核完成", true)
    document.getElementById("overlayRoot").innerHTML = ""
    const uploadIds = state.uploads.slice(0, effect.input_image_count).map((item) => item?.id).filter(Boolean)
    const body = JSON.stringify({ effect_id: effect.id, variant_id: variant.id, upload_ids: uploadIds })
    const fingerprint = `${state.appUser?.id}:${body}`
    // A lost response can hide a successful debit. Retry the same intent with
    // the same key; new photos, variant, or user establish a different intent.
    if (state.generationAttempt?.fingerprint !== fingerprint) {
      state.generationAttempt = { fingerprint, key: crypto.randomUUID() }
    }
    const attempt = state.generationAttempt
    state.isSubmitting = true
    render()
    try {
      const response = await authFetch("/api/v1/app/video-tasks", {
        method: "POST",
        headers: { "Content-Type": "application/json", "Idempotency-Key": attempt.key },
        body,
      })
      const task = await parseResponse(response)
      if (state.generationAttempt === attempt) state.generationAttempt = null
      state.currentTask = task
      state.uploads.forEach((item) => item?.preview && URL.revokeObjectURL(item.preview))
      state.uploads = []
      rememberUploads()
      await Promise.all([loadWallet(false), loadTasks(false), loadCommerce(false)])
      navigate("generation", { id: task.id })
      startPolling(task.id)
    } catch (error) {
      if (generationAcceptanceRestricted()) await loadCommerce(false)
      const message = errorDetail(error)
      if (/insufficient coin/i.test(message)) navigate("wallet")
      toast(`提交失败：${message}`, true)
    } finally {
      state.isSubmitting = false
      if (route().name === "generate") render()
    }
  }

  function stopTaskPolling() {
    clearTimeout(state.polling)
    state.pollingVersion++
  }

  function cacheTask(task) {
    state.currentTask = task
    const index = state.tasks.findIndex((item) => item.id === task.id)
    if (index >= 0) state.tasks[index] = task
    else state.tasks.unshift(task)
  }

  function startPolling(taskId) {
    stopTaskPolling()
    clearTimeout(state.playbackTimer)
    state.playbackErrors = 0
    const version = state.pollingVersion
    const owner = state.appUser?.id
    state.pollingErrors = 0
    state.pollingError = ""
    const poll = async () => {
      if (!state.appUser || version !== state.pollingVersion) return
      try {
        const task = await parseResponse(await authFetch(`/api/v1/app/video-tasks/${taskId}`))
        if (version !== state.pollingVersion || state.appUser?.id !== owner) return
        cacheTask(task)
        state.pollingErrors = 0
        state.pollingError = ""
        if (terminalStatuses.has(task.status)) await loadWallet(false)
        if (version !== state.pollingVersion || state.appUser?.id !== owner) return
        render()
        if (!terminalStatuses.has(task.status)) state.polling = setTimeout(poll, POLL_MS)
        else schedulePlaybackRefresh(task)
      } catch (error) {
        if (version !== state.pollingVersion || state.appUser?.id !== owner) return
        state.pollingError = errorDetail(error)
        if (state.pollingErrors === 0) toast("状态查询中断，正在重试；后台任务会继续", true)
        state.pollingErrors++
        render()
        state.polling = setTimeout(poll, Math.min(2000 * 2 ** (state.pollingErrors - 1), 30000))
      }
    }
    void poll()
  }

  function schedulePlaybackRefresh(task) {
    clearTimeout(state.playbackTimer)
    if (route().name !== "generation" || route().params.get("id") !== task.id) return
    if (task.status !== "succeeded" || !task.playback_url_expires_at) return
    const deadline = Date.parse(task.playback_url_expires_at)
    if (!Number.isFinite(deadline)) return
    state.playbackTimer = setTimeout(() => void refreshPlayback(task.id), Math.max(1000, deadline - Date.now() - 5000))
  }

  function currentTaskView(taskId, owner, version) {
    return state.appUser?.id === owner && state.pollingVersion === version && route().name === "generation" && route().params.get("id") === taskId
  }

  async function refreshPlayback(taskId) {
    if (!state.appUser || state.playbackRefreshing) return
    state.playbackRefreshing = true
    const owner = state.appUser.id
    const version = state.pollingVersion
    try {
      const task = await parseResponse(await authFetch(`/api/v1/app/video-tasks/${taskId}`))
      if (!currentTaskView(taskId, owner, version)) return
      state.playbackErrors = 0
      cacheTask(task)
      const video = document.querySelector(`[data-task-video="${taskId}"]`)
      if (video && task.status === "succeeded" && task.playback_url) {
        const time = video.currentTime
        const playing = !video.paused && !video.ended
        video.addEventListener("loadedmetadata", () => {
          if (Number.isFinite(time) && time > 0 && time < video.duration) video.currentTime = time
          if (playing) void video.play().catch(() => {})
        }, { once: true })
        video.src = mediaUrl(task.playback_url)
        video.load()
      } else render()
      schedulePlaybackRefresh(task)
    } catch (_) {
      if (!currentTaskView(taskId, owner, version)) return
      if (state.playbackErrors === 0) toast("播放地址暂时无法更新，正在重试；也可刷新任务状态", true)
      state.playbackErrors++
      // Retry only the authenticated GET. Never replay a generation or payment.
      clearTimeout(state.playbackTimer)
      state.playbackTimer = setTimeout(() => {
        if (currentTaskView(taskId, owner, version)) void refreshPlayback(taskId)
      }, Math.min(2000 * 2 ** (state.playbackErrors - 1), 30000))
    } finally { state.playbackRefreshing = false }
  }

  async function saveTask(taskId, share = false) {
    if (!state.appUser || state.savingTaskId) return
    state.savingTaskId = taskId
    document.querySelectorAll("[data-download-task], [data-share-task]").forEach(button => { button.disabled = true })
    try {
      const response = await authFetch(`/api/v1/app/video-tasks/${taskId}/download`)
      if (!response.ok) {
        if (response.status === 410) startPolling(taskId)
        await parseResponse(response)
      }
      const blob = await response.blob()
      if (!response.headers.get("content-type")?.startsWith("video/mp4") || blob.size < 12) throw new Error("下载响应不是有效视频，请刷新任务状态")
      const file = new File([blob], `vireal-${taskId}.mp4`, { type: "video/mp4" })
      if (share && navigator.canShare?.({ files: [file] })) {
        try { await navigator.share({ files: [file], title: "Vireal video" }); return }
        catch (error) { if (error.name === "AbortError") return }
      }
      const url = URL.createObjectURL(file)
      const link = document.createElement("a")
      link.href = url; link.download = file.name
      document.body.append(link); link.click(); link.remove()
      setTimeout(() => URL.revokeObjectURL(url), 60000)
      toast("下载已开始；可在浏览器下载或文件中查看")
    } catch (error) { toast(errorDetail(error), true) }
    finally { state.savingTaskId = null; document.querySelectorAll("[data-download-task], [data-share-task]").forEach(button => { button.disabled = false }) }
  }

  function resumeTaskView() {
    const current = route()
    if (!state.appUser) return
    if (current.name === "generation" && current.params.get("id")) startPolling(current.params.get("id"))
    else if (current.name === "works") void loadTasks(false).then(render)
    else if (current.name === "wallet") void refreshPayments()
  }

  async function deleteTask(id) {
    try {
      await parseResponse(await authFetch(`/api/v1/app/video-tasks/${id}`, { method: "DELETE" }))
      state.tasks = state.tasks.filter((item) => item.id !== id)
      toast("作品已删除")
      render()
    } catch (error) { toast(errorDetail(error), true) }
  }

  async function reportTask(form) {
    const id = form.dataset.reportTask
    if (!id || state.reportingTaskId) return
    state.reportingTaskId = id
    const button = form.querySelector('button[type="submit"]')
    if (button) button.disabled = true
    try {
      const report = await parseResponse(await authFetch(`/api/v1/app/video-tasks/${encodeURIComponent(id)}/report`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: form.elements.reason.value, details: form.elements.details.value.trim() }),
      }))
      const review = report.status === "open" ? "pending" : report.status
      const update = (task) => task?.id === id ? { ...task, content_review_status: review, playback_url: null, playback_url_expires_at: null } : task
      state.currentTask = update(state.currentTask)
      state.tasks = state.tasks.map(update)
      toast("举报已提交，作品进入审核")
      render()
      const fresh = await parseResponse(await authFetch(`/api/v1/app/video-tasks/${encodeURIComponent(id)}`))
      state.currentTask = fresh
      state.tasks = state.tasks.map((task) => task.id === id ? fresh : task)
      render()
    } catch (error) { toast(errorDetail(error), true) }
    finally { state.reportingTaskId = null; if (button) button.disabled = false }
  }

  document.addEventListener("submit", (event) => {
    if (creativePreviewOnly) return
    const form = event.target.closest("[data-report-task]")
    if (!form) return
    event.preventDefault()
    void reportTask(form)
  })

  document.addEventListener("click", (event) => {
    if (creativePreviewOnly) {
      const routeButton = event.target.closest("[data-route]")
      if (routeButton?.dataset.route === "home") navigate("home")
      const conceptButton = event.target.closest("[data-concept]")
      if (conceptButton) navigate("concept", { theme: conceptButton.dataset.concept })
      const conceptActionButton = event.target.closest("[data-concept-action]")
      if (conceptActionButton) navigate("concept", { theme: route().params.get("theme") || "character", action: conceptActionButton.dataset.conceptAction })
      return
    }
    if (event.target.closest("[data-retry-auth]")) {
      // Explicit resource reload, never a business-operation replay.
      if (authViewVisible() && !state.isSubmitting && !state.checkoutActive) location.reload()
      return
    }
    if (event.target.closest("[data-refresh-availability]")) { void loadCommerce(); return }
    if (event.target.closest("[data-refresh-account-deletion]")) { void loadAccountDeletion(); return }
    if (event.target.closest("[data-request-account-deletion]")) { void submitAccountDeletion(); return }
    const inspect = event.target.closest("[data-inspect-payment]")
    if (inspect) { void inspectPayment(inspect.dataset.inspectPayment); return }
    const product = event.target.closest("[data-recharge-product]")
    if (product) {
      if (state.checkoutActive) return
      state.rechargeProduct = product.dataset.rechargeProduct
      render()
      return
    }
    if (event.target.closest("[data-refresh-payments]")) {
      const checkout = document.getElementById("paypalCheckout")
      if (checkout?.dataset.mounted === "failed") { releasePayPal(checkout); checkout.dataset.mounted = "" }
      void refreshPayments()
      return
    }
    const routeButton = event.target.closest("[data-route]")
    if (routeButton) {
      const target = routeButton.dataset.route
      if (["works", "wallet", "account", "delete-account"].includes(target) && !state.appUser) requireAuth(`#${target}`)
      else navigate(target)
      return
    }
    const categoryButton = event.target.closest("[data-category]")
    if (categoryButton) { state.categorySlug = categoryButton.dataset.category; render(); return }
    const conceptButton = event.target.closest("[data-concept]")
    if (conceptButton) { navigate("concept", { theme: conceptButton.dataset.concept }); return }
    const conceptActionButton = event.target.closest("[data-concept-action]")
    if (conceptActionButton) {
      if (conceptActionButton.getAttribute?.("aria-pressed") === "true") { conceptActionButton.focus?.(); return }
      requestedActionFocus = conceptActionButton.dataset.conceptAction
      navigate("concept", { theme: route().params.get("theme") || "character", action: conceptActionButton.dataset.conceptAction })
      return
    }
    const effectButton = event.target.closest("[data-effect]")
    if (effectButton) {
      const effect = effectBySlug(effectButton.dataset.effect)
      if (!effect) return
      navigate("generate", { category: effect.category_slug, video: effect.slug })
      return
    }
    const variantButton = event.target.closest("[data-variant]")
    if (variantButton) {
      if (generationAcceptanceRestricted()) return
      const effect = effectBySlug(route().params.get("video")) || allEffects()[0]
      state.selectedVariants[effect.id] = variantButton.dataset.variant
      render()
      return
    }
    const remove = event.target.closest("[data-remove-upload]")
    if (remove) {
      event.preventDefault()
      const index = Number(remove.dataset.removeUpload)
      if (state.uploads[index]?.preview) URL.revokeObjectURL(state.uploads[index].preview)
      state.uploads[index] = null
      rememberUploads()
      render()
      return
    }
    if (event.target.closest("[data-refresh-upload-reviews]")) { void refreshUploadReviews(); return }
    if (event.target.closest("[data-generate]")) {
      if (!generationAllowed()) return toast(paymentText("生成暂未开放", "Generation is unavailable"), true)
      if (generationAcceptanceRestricted() && !generationAcceptanceAllowed()) return
      if (!requireAuth(location.hash)) return
      const effect = effectBySlug(route().params.get("video")) || allEffects()[0]
      const variant = selectedVariant(effect)
      if (!variant) return
      if (state.uploads.filter((item) => item?.id).length < effect.input_image_count) return toast("请先完成图片上传", true)
      if (state.uploads.some((item) => item?.review_status === "pending")) return toast("请等待素材审核完成", true)
      if (!state.wallet || state.wallet.balance < variant.coin_cost) return navigate("wallet")
      confirmGeneration(effect, variant)
      return
    }
    if (event.target.closest("[data-confirm-generation]")) { void createTask(); return }
    if (event.target.closest("[data-close-drawer]")) { document.getElementById("overlayRoot").innerHTML = ""; return }
    const refreshButton = event.target.closest("[data-refresh-task]")
    if (refreshButton) { state.playbackRetryUrl.delete(refreshButton.dataset.refreshTask); startPolling(refreshButton.dataset.refreshTask); return }
    const downloadButton = event.target.closest("[data-download-task]")
    if (downloadButton) { void saveTask(downloadButton.dataset.downloadTask); return }
    const shareButton = event.target.closest("[data-share-task]")
    if (shareButton) { void saveTask(shareButton.dataset.shareTask, true); return }
    const taskButton = event.target.closest("[data-open-task]")
    if (taskButton) {
      const task = state.tasks.find((item) => item.id === taskButton.dataset.openTask)
      state.currentTask = task
      navigate("generation", { id: task.id })
      if (!terminalStatuses.has(task.status)) startPolling(task.id)
      return
    }
    const deleteButton = event.target.closest("[data-delete-task]")
    if (deleteButton) { void deleteTask(deleteButton.dataset.deleteTask); return }
    if (event.target.closest("[data-retry-catalog]")) { state.catalog = null; void loadCatalog(); render(); return }
    const messageButton = event.target.closest("[data-toast]")
    if (messageButton) toast(messageButton.dataset.toast)
    if (event.target.closest("[data-logout]")) {
      void (async () => {
        try { await authFetch("/api/v1/app/auth/logout", { method: "POST" }) } catch (_) {}
        const clerk = window.VirealClerk
        await clerk?.signOut()
        if (clerk && window.VirealClerk === clerk) {
          clerkResources.set(clerk, { session: null, user: null })
          await syncSession()
        }
        navigate("home")
      })()
    }
  })

  document.addEventListener("change", (event) => {
    if (creativePreviewOnly) return
    if (event.target.matches("[data-rights-confirmed]")) { state.rightsConfirmed = event.target.checked; return }
    const input = event.target.closest("[data-upload-index]")
    if (input) void uploadImage(Number(input.dataset.uploadIndex), input.files?.[0])
  })

  window.addEventListener("hashchange", () => {
    if (creativePreviewOnly) { render(); return }
    stopTaskPolling()
    clearTimeout(state.playbackTimer)
    const current = route()
    if (["login", "staging-login", ...signupRoutes].includes(current.name)) state.authView = current.name
    syncStagingLoginURL()
    // The SDK may redirect an existing session before its listener runs. Resume
    // App synchronization without starting another sign-in or selecting a session.
    if (currentAuth().session && !state.appUser && authViewVisible()) void syncSession()
    if (current.name !== "wallet") clearTimeout(state.paymentPolling)
    if (current.name === "works") void loadTasks(false).then(render)
    else if (current.name === "wallet") void refreshPayments()
    else if (current.name === "generate") enterEffect(current.params.get("video"))
    else if (current.name === "generation" && current.params.get("id")) startPolling(current.params.get("id"))
    render()
  })
  window.addEventListener("online", () => { if (!creativePreviewOnly) { toast("网络已恢复"); resumeTaskView() } })
  document.addEventListener("visibilitychange", () => { if (!creativePreviewOnly && !document.hidden) resumeTaskView() })
  document.addEventListener("loadeddata", (event) => {
    // Re-arm player-error recovery only after actual media successfully loaded.
    // An invalid fresh address must not create a request loop.
    const video = event.target
    if (video?.dataset?.taskVideo) state.playbackRetryUrl.delete(video.dataset.taskVideo)
  }, true)
  document.addEventListener("error", (event) => {
    const video = event.target
    if (!video?.dataset?.taskVideo || !state.appUser) return
    if (state.playbackRetryUrl.has(video.dataset.taskVideo)) return
    state.playbackRetryUrl.set(video.dataset.taskVideo, video.src)
    void refreshPlayback(video.dataset.taskVideo)
  }, true)
  window.addEventListener("offline", () => toast("网络连接已断开", true))
  window.addEventListener("vireal:clerk-ready", (event) => {
    if (!creativePreviewOnly) observeClerk(event.detail)
  })
  window.addEventListener("vireal:clerk-error", (event) => {
    if (creativePreviewOnly) return
    clearTimeout(authLoadTimer)
    state.authReady = true
    state.authErrorCode = ["AUTH_NOT_CONFIGURED", "AUTH_LOAD_TIMEOUT"].includes(event.detail?.code)
      ? event.detail.code : "AUTH_LOAD_FAILED"
    if (authViewVisible()) render()
  })

  // Also covers a missing/blocked auth bundle which cannot emit an SDK event.
  if (!creativePreviewOnly) {
    authLoadTimer = setTimeout(() => {
      if (!window.VirealClerk) {
        state.authErrorCode = "AUTH_LOAD_TIMEOUT"
        if (authViewVisible()) render()
      }
    }, AUTH_WAIT_MS)
    syncStagingLoginURL()
  }
  render()
  if (!creativePreviewOnly) {
    void loadCatalog()
    void loadCommerce()
    if (window.VirealClerk) observeClerk(window.VirealClerk)
  }
})()
