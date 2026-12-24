(() => {
  "use strict"

  // This entry is built only for the static preview. It has no API, account,
  // upload, model or payment code, and imports no application modules.
  const support = "li522903183@gmail.com"
  const back = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M19 12H5m7 7-7-7 7-7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  const arrow = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M5 12h14m-7-7 7 7-7 7" stroke-linecap="round" stroke-linejoin="round"/></svg>'
  const themes = [
    { id: "character", number: "01", title: "原创角色", copy: "让自己画的角色做一个轻松小动作", material: "自己创作或已获明确授权的角色插画", example: "纸片小宇航员打招呼", actions: ["挥手", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创小宇航员插画"><circle cx="120" cy="112" r="86" fill="#b6a7ff" opacity=".12"/><path d="M83 77q37-54 74 0l9 55q-46 40-92 0z" fill="#e8e2ff"/><ellipse cx="120" cy="93" rx="37" ry="29" fill="#4c4979"/><circle cx="108" cy="94" r="4" fill="#fff"/><circle cx="133" cy="94" r="4" fill="#fff"/><path d="M86 148q34 22 68 0l12 41H74z" fill="#9e90ef"/><path d="M82 151 57 132" stroke="#e8e2ff" stroke-width="13" stroke-linecap="round"/><path class="wave-arm" d="M158 151 183 132" stroke="#e8e2ff" stroke-width="13" stroke-linecap="round"/><path d="M95 186v19m50-19v19" stroke="#e8e2ff" stroke-width="15" stroke-linecap="round"/></svg>' },
    { id: "pet", number: "02", title: "宠物趣事", copy: "用自己拍的宠物照片讲一个小笑话", material: "自己拍摄或已获授权的宠物照片", example: "小狗歪头发现玩具", actions: ["歪头", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创小狗插画"><circle cx="120" cy="112" r="86" fill="#ffd79b" opacity=".12"/><path d="M79 78q-25-18-30 20l29 25m83-45q25-18 30 20l-29 25" fill="#ae7c60"/><path d="M77 85q43-39 86 0l8 71q-50 35-101 0z" fill="#efd2ae"/><circle cx="97" cy="111" r="5" fill="#342b38"/><circle cx="143" cy="111" r="5" fill="#342b38"/><ellipse cx="120" cy="131" rx="10" ry="7" fill="#342b38"/><path d="M120 137q-4 12-14 8m14-8q4 12 14 8" fill="none" stroke="#342b38" stroke-width="3" stroke-linecap="round"/><path d="M88 173q32 14 64 0l12 32H76z" fill="#a888e3"/></svg>' },
    { id: "object", number: "03", title: "物品脑洞", copy: "让玩具和日常物品成为短片主角", material: "自己拍摄或已获授权的玩具、杯子等物品照片", example: "一只杯子开心转圈", actions: ["转圈", "轻跳"], art: '<svg viewBox="0 0 240 220" role="img" aria-label="原创杯子插画"><circle cx="120" cy="112" r="86" fill="#9fe5de" opacity=".12"/><path d="M62 69h113l-12 101q-42 35-88 0z" fill="#8bded9"/><path d="M176 83q29 0 25 30-2 19-33 23" fill="none" stroke="#8bded9" stroke-width="13"/><circle cx="102" cy="113" r="5" fill="#1e5962"/><circle cx="139" cy="113" r="5" fill="#1e5962"/><path d="M108 134q13 13 25 0" fill="none" stroke="#1e5962" stroke-width="4" stroke-linecap="round"/><path d="M73 184h92" stroke="#cff8ee" stroke-width="9" stroke-linecap="round"/></svg>' },
  ]
  const app = document.getElementById("app")
  let renderedPage = null
  let requestedActionFocus = null

  function route() {
    const [name, query = ""] = (location.hash.slice(1) || "home").split("?")
    return { name: ["concept", "terms", "privacy", "acceptable-use", "refunds"].includes(name) ? name : "home", params: new URLSearchParams(query) }
  }

  function navigate(name, params = {}) {
    const query = new URLSearchParams(params).toString()
    location.hash = `${name}${query ? `?${query}` : ""}`
  }

  function header() {
    return '<header class="public-header top-safe"><button class="brand-button" data-route="home"><span class="brand-mark">VIREAL</span><span class="brand-sub">DRAW · MOVE · LAUGH</span></button></header>'
  }

  function footer() {
    return `<footer class="creative-preview-footer"><span>Vireal · 创意短动画预览</span><nav aria-label="预览信息"><a href="#terms">预览说明</a><a href="#privacy">隐私与数据</a><a href="#acceptable-use">可接受使用规则</a><a href="#refunds">付款与退款说明</a><a href="mailto:${support}">联系邮箱</a></nav></footer>`
  }

  function shell(content) {
    app.innerHTML = `<main class="phone-shell">${content}</main>`
  }

  function homePage() {
    const concepts = themes.map(({ id, number, title, copy }) => `<button class="concept-card" data-concept="${id}" aria-label="查看${title}创作流程"><span class="concept-number">${number}</span><span class="concept-status">流程演示</span><strong>${title}</strong><p>${copy}</p><span class="concept-link">查看方案 ${arrow}</span></button>`).join("")
    shell(`<section class="page home-page page-enter">${header()}<div class="creative-intro"><span class="creative-kicker">VIREAL / CREATIVE STUDIO</span><h1>让好玩的想法<br><span>动起来</span></h1><p>用原创角色、宠物和日常物品创作轻松短动画。先体验创作流程；新效果尚未开放上传或生成。</p></div><div class="concept-grid" aria-label="创作主题流程演示">${concepts}</div><div class="empty-panel" data-creative-preview-closed><h2>首批创作效果筹备中</h2><p>目前仅开放流程预览；暂不接收照片、生成任务或付款。</p></div>${footer()}</section>`)
  }

  function petTrial() {
    return '<section class="pet-trial" aria-labelledby="pet-trial-title"><span class="pet-trial-kicker">真实模型试片 · 内测样本</span><h2 id="pet-trial-title">一张照片，生成 5 秒短片</h2><p>下方视频由 CC0 猫咪照片经 AI 模型生成，仅展示一次内部测试结果。尚未完成多样本质量验收，不代表每次生成效果，也不是可购买的效果。</p><div class="pet-trial-media"><figure><img src="/assets/pet-orange-source.jpg" alt="作为输入的橘猫原始照片" loading="lazy"><figcaption>输入照片</figcaption></figure><figure><video controls playsinline preload="none" poster="/assets/pet-orange-source.jpg" aria-label="橘猫照片生成的 5 秒 AI 模型试片"><source src="/assets/pet-orange-trial.mp4" type="video/mp4">浏览器暂不支持播放此视频。</video><figcaption>AI 模型试片 · 5 秒</figcaption></figure></div><p class="pet-trial-source">原图：<a href="https://commons.wikimedia.org/wiki/File:Bailey.jpg" target="_blank" rel="noopener noreferrer">Wikimedia Commons · CC0 1.0</a>。网页视频已压缩并加上“AI生成”标识，原始生成文件保存在内部验收记录中。</p></section>'
  }

  function conceptPage(params) {
    const theme = themes.find(item => item.id === params.get("theme")) || themes[0]
    const action = theme.actions.includes(params.get("action")) ? params.get("action") : theme.actions[0]
    const motionClass = action === "挥手" ? "motion-wave" : action === "歪头" ? "motion-tilt" : action === "转圈" ? "motion-turn" : "motion-hop"
    const options = theme.actions.map(item => `<button class="concept-action${item === action ? " selected" : ""}" data-concept-action="${item}" aria-pressed="${item === action}">${item}</button>`).join("")
    shell(`<section class="page screen-page concept-page page-enter">${header()}<button class="concept-back" data-route="home">${back} 返回发现</button><div class="concept-eyebrow">PREVIEW / ${theme.number}</div><h1 class="screen-title">${theme.title}</h1><p class="concept-lead">${theme.copy}</p><div class="concept-stage ${motionClass}"><span class="stage-label">界面动效示意 · 非 AI 生成结果</span><div class="concept-art">${theme.art}</div><span class="stage-caption">${theme.example}</span></div><div class="concept-actions" role="group" aria-label="示意动作">${options}</div>${theme.id === "pet" ? petTrial() : ""}<div class="concept-section"><h2>创作流程</h2><ol class="concept-steps"><li><span>01</span><div><strong>准备素材</strong><p>${theme.material}</p></div></li><li><span>02</span><div><strong>选择动作</strong><p>拟从测试通过的固定动作中选择，不输入自由指令。</p></div></li><li><span>03</span><div><strong>审核与生成</strong><p>素材审核通过后才能生成；成片审核通过后才能查看、下载或分享。</p></div></li></ol></div><div class="concept-guard"><strong>预发布阶段</strong><p>这是一页产品流程演示。尚未接收照片，也不会提交生成任务或扣费。真人肖像、未授权角色与品牌形象不在首期素材范围内。</p></div><button class="secondary-button concept-return" data-route="home">返回探索其他主题</button>${footer()}</section>`)
  }

  function legalPage(kind) {
    const heading = kind === "terms" ? "预览说明与使用规则" : kind === "privacy" ? "隐私与数据" : kind === "refunds" ? "付款与退款说明" : "可接受使用规则"
    const copy = kind === "terms"
      ? "本页面由李启辉（Vireal）提供，展示原创角色、宠物趣事和物品脑洞三个创作方向。主题页里的插画动效是界面示意，不是 AI 生成视频；宠物页另有一段真实 AI 模型内部试片，使用 CC0 原图，仍在质量验收中，不代表普遍效果。当前不提供账户注册、照片上传、视频生成或付款；演示内容不是可购买或可交付的商品。真实创作服务开放时将另行公布适用的功能、条款和价格。"
      : kind === "privacy"
        ? "本预览页面不要求注册，不提供照片上传、视频生成或付款，也不会向身份或支付服务发出请求。访问页面时，网站托管服务会处理提供页面所需的网络请求。如果你主动发邮件反馈，我们会使用邮件地址和内容回复并处理反馈。请勿在反馈邮件中发送敏感照片、证件或银行卡信息；如需查询或删除已发送的个人信息，请通过同一邮箱联系我们。真实创作服务开放前将更新适用的隐私说明。"
        : kind === "refunds"
          ? "本预览目前不收款，没有可购买的宠物视频商品或新订单，因此不会产生新的付款或退款。已有 Vireal 历史订单、金币余额或退款问题，请通过下方邮箱提供订单号申请人工核查；不要重复支付待确认的订单，也请勿在邮件中发送银行卡资料。未来如开放付费服务，会在购买前公布实际价格、交付内容、失败处理和适用的退款规则，保留法律赋予的权利。"
          : "本预览目前不接受用户素材或生成请求。未来如开放宠物照片动画，仅允许上传自己拍摄或已获授权的猫狗照片；不得提交真人肖像、未成年人形象、未经授权的角色或品牌素材，也不得用于色情或性暗示、暴力伤害、欺骗、骚扰、侵犯隐私、侵权或其他违法有害内容。我们会拒绝不符合规则的素材或请求；实际开放范围、审核与申诉流程将在正式服务启用前公布。"
    shell(`<section class="page screen-page creative-preview-legal">${header()}<h1 class="screen-title">${heading}</h1><div class="profile-card"><p class="screen-copy">${copy}</p><p class="screen-copy">联系邮箱：<a href="mailto:${support}">${support}</a></p><p class="screen-copy">更新日期：${["acceptable-use", "refunds"].includes(kind) ? "2026-12-20" : "2026-12-19"}</p></div><button class="secondary-button" data-route="home">返回预览首页</button>${footer()}</section>`)
  }

  function render() {
    const current = route()
    const page = current.name === "concept" ? `concept:${current.params.get("theme") || "character"}` : current.name
    const focusedAction = requestedActionFocus || (document.activeElement && app.contains(document.activeElement) && document.activeElement.matches("[data-concept-action]")
      ? document.activeElement.dataset.conceptAction : null)
    requestedActionFocus = null
    const headingWasFocused = document.activeElement && app.contains(document.activeElement) && document.activeElement.matches("h1")
    if (current.name === "concept") conceptPage(current.params)
    else if (["terms", "privacy", "acceptable-use", "refunds"].includes(current.name)) legalPage(current.name)
    else homePage()
    const routeChanged = page !== renderedPage
    renderedPage = page
    if (routeChanged || headingWasFocused) {
      const heading = app.querySelector("h1")
      if (heading) { heading.tabIndex = -1; heading.focus({ preventScroll: true }) }
    } else if (focusedAction) {
      const selected = [...app.querySelectorAll("[data-concept-action]")].find((button) => button.dataset.conceptAction === focusedAction)
      selected?.focus({ preventScroll: true })
    }
  }

  document.addEventListener("click", event => {
    const routeButton = event.target.closest("[data-route]")
    if (routeButton?.dataset.route === "home") navigate("home")
    const conceptButton = event.target.closest("[data-concept]")
    if (conceptButton && themes.some(item => item.id === conceptButton.dataset.concept)) navigate("concept", { theme: conceptButton.dataset.concept })
    const actionButton = event.target.closest("[data-concept-action]")
    if (actionButton) {
      const current = route()
      const theme = themes.find(item => item.id === current.params.get("theme"))
      if (theme?.actions.includes(actionButton.dataset.conceptAction)) {
        if (actionButton.getAttribute("aria-pressed") === "true") { actionButton.focus(); return }
        requestedActionFocus = actionButton.dataset.conceptAction
        navigate("concept", { theme: theme.id, action: actionButton.dataset.conceptAction })
      }
    }
  })
  window.addEventListener("hashchange", render)
  render()
})()
