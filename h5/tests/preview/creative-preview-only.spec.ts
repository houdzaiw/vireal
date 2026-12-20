import { expect, test } from "@playwright/test"

test("static creative preview exposes only three concepts without backend requests", async ({ page }) => {
  const apiRequests: string[] = []
  page.on("request", request => {
    if (/\/api\/|preview\.invalid|clerk|paypal/i.test(request.url())) apiRequests.push(request.url())
  })
  await page.goto("/#home")
  await expect(page.locator('[data-concept="character"]')).toBeVisible()
  await expect(page.locator('[data-concept="pet"]')).toBeVisible()
  await expect(page.locator('[data-concept="object"]')).toBeVisible()
  await expect(page.locator("#app")).not.toContainText("kiss-1")
  await expect(page.locator("[data-upload-index], [data-generate], [data-recharge-product], #clerkSignIn")).toHaveCount(0)

  await page.getByRole("navigation", { name: "预览信息" }).getByRole("link", { name: "隐私与数据" }).click()
  await expect(page.getByRole("heading", { name: "隐私与数据" })).toBeFocused()
  await page.getByRole("navigation", { name: "预览信息" }).getByRole("link", { name: "预览说明" }).click()
  await expect(page.getByRole("heading", { name: "预览说明与使用规则" })).toBeFocused()
  await page.getByRole("navigation", { name: "预览信息" }).getByRole("link", { name: "可接受使用规则" }).click()
  await expect(page.getByRole("heading", { name: "可接受使用规则" })).toBeFocused()
  await expect(page.locator("#app")).toContainText("不得用于色情或性暗示")
  await page.getByRole("navigation", { name: "预览信息" }).getByRole("link", { name: "付款与退款说明" }).click()
  await expect(page.getByRole("heading", { name: "付款与退款说明" })).toBeFocused()
  await expect(page.locator("#app")).toContainText("本预览目前不收款")
  await page.getByRole("button", { name: "返回预览首页" }).click()

  await page.locator('[data-concept="pet"]').click()
  await expect(page.getByRole("heading", { name: "宠物趣事" })).toBeFocused()
  await expect(page.locator("#app")).toContainText("非 AI 生成结果")
  await expect(page.getByRole("heading", { name: "一张照片，生成 5 秒短片" })).toBeVisible()
  await expect(page.locator(".pet-trial video source")).toHaveAttribute("src", "/assets/pet-orange-trial.mp4")
  await expect(page.locator(".pet-trial-source a")).toHaveAttribute("href", "https://commons.wikimedia.org/wiki/File:Bailey.jpg")
  await expect(page.locator(".pet-trial")).toContainText("不代表每次生成效果")
  await page.locator(".pet-trial video").evaluate(async (video: HTMLVideoElement) => {
    await video.play()
  })
  await expect.poll(() => page.locator(".pet-trial video").evaluate((video: HTMLVideoElement) => video.currentTime)).toBeGreaterThan(0)
  expect(await page.locator(".pet-trial video").evaluate((video: HTMLVideoElement) => video.videoWidth)).toBeGreaterThan(0)
  await page.getByRole("button", { name: "轻跳" }).click()
  await expect(page.locator(".concept-stage.motion-hop")).toBeVisible()
  await expect(page.getByRole("button", { name: "轻跳" })).toBeFocused()
  await page.goto("/#concept?theme=object")
  await expect(page.getByRole("heading", { name: "物品脑洞" })).toBeVisible()
  await expect(page.locator(".pet-trial")).toHaveCount(0)
  await page.goto("/#concept?theme=character")
  await expect(page.getByRole("heading", { name: "原创角色" })).toBeVisible()
  await page.goto("/#generate?video=kiss-1")
  await expect(page.locator('[data-concept="character"]')).toBeVisible()
  for (const route of ["wallet", "login", "account", "register"]) {
    await page.goto(`/#${route}`)
    await expect(page.locator('[data-concept="character"]')).toBeVisible()
  }
  await page.goto("/#terms")
  await expect(page.getByRole("heading", { name: "预览说明与使用规则" })).toBeVisible()
  await expect(page.locator("#app")).not.toContainText("PayPal")
  await page.goto("/#privacy")
  await expect(page.getByRole("heading", { name: "隐私与数据" })).toBeVisible()
  await page.goto("/#acceptable-use")
  await expect(page.getByRole("heading", { name: "可接受使用规则" })).toBeVisible()
  await page.goto("/#refunds")
  await expect(page.getByRole("heading", { name: "付款与退款说明" })).toBeVisible()
  await expect(page.getByRole("link", { name: "联系邮箱" })).toHaveAttribute("href", "mailto:li522903183@gmail.com")
  expect(apiRequests).toEqual([])
})

test("creative preview remains readable and touchable at phone width", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 })
  for (const [route, selectors] of [
    ["home", [".concept-card", ".creative-preview-footer a"]],
    ["concept?theme=character", [".concept-back", ".concept-action", ".creative-preview-footer a"]],
    ["concept?theme=pet", [".concept-back", ".concept-action", ".creative-preview-footer a"]],
    ["privacy", [".creative-preview-footer a"]],
    ["acceptable-use", [".creative-preview-footer a"]],
    ["refunds", [".creative-preview-footer a"]],
  ] as const) {
    await page.goto(`/#${route}`)
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true)
    for (const selector of selectors) {
      const minimumHeight = await page.locator(selector).first().evaluate(element => element.getBoundingClientRect().height)
      expect(minimumHeight, `${route}: ${selector} touch target`).toBeGreaterThanOrEqual(44)
    }
  }
  await page.goto("/#home")
  const cardWidth = await page.locator(".concept-card").first().evaluate(element => element.getBoundingClientRect().width)
  expect(cardWidth).toBeGreaterThanOrEqual(300)
  const cardCopySize = await page.locator(".concept-card p").first().evaluate(element => parseFloat(getComputedStyle(element).fontSize))
  expect(cardCopySize).toBeGreaterThanOrEqual(12)
  await page.goto("/#concept?theme=character")
  const actionSize = await page.locator(".concept-action").first().evaluate(element => parseFloat(getComputedStyle(element).fontSize))
  expect(actionSize).toBeGreaterThanOrEqual(14)
})
