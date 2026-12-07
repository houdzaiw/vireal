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
  await page.getByRole("button", { name: "返回预览首页" }).click()

  await page.locator('[data-concept="pet"]').click()
  await expect(page.getByRole("heading", { name: "宠物趣事" })).toBeFocused()
  await expect(page.locator("#app")).toContainText("非 AI 生成结果")
  await page.getByRole("button", { name: "轻跳" }).click()
  await expect(page.locator(".concept-stage.motion-hop")).toBeVisible()
  await expect(page.getByRole("button", { name: "轻跳" })).toBeFocused()
  await page.goto("/#concept?theme=object")
  await expect(page.getByRole("heading", { name: "物品脑洞" })).toBeVisible()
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
  await expect(page.getByRole("link", { name: "联系邮箱" })).toHaveAttribute("href", "mailto:li522903183@gmail.com")
  expect(apiRequests).toEqual([])
})
