import { expect, type Page, test } from "@playwright/test"

const taskId = "00000000-0000-4000-8000-000000000001"
const userId = "00000000-0000-4000-8000-000000000002"
const uploadId = "00000000-0000-4000-8000-000000000003"

async function mockAdmin(page: Page, superuser = true) {
  await page.addInitScript(() =>
    localStorage.setItem("access_token", "qa-admin-token"),
  )
  await page.route("**/api/v1/**", (route) =>
    route.fulfill({ status: 404, json: { detail: "Mocked API only" } }),
  )
  await page.route("**/api/v1/users/me", (route) =>
    route.fulfill({
      json: {
        id: userId,
        email: "admin@example.com",
        is_active: true,
        is_superuser: superuser,
      },
    }),
  )
  await page.route("**/api/v1/admin/app/video-tasks?**", (route) =>
    route.fulfill({ json: { data: [task()], count: 1 } }),
  )
  await page.route(`**/api/v1/admin/app/video-tasks/${taskId}`, (route) =>
    route.fulfill({ json: task() }),
  )
}

function task(overrides: Record<string, unknown> = {}) {
  return {
    id: taskId,
    app_user_id: userId,
    upload_ids: [uploadId],
    effect_id: null,
    template_id: "dance-1",
    model: "wan-video/wan-2.7-r2v",
    provider: "replicate",
    provider_task_id: null,
    status: "submission_unknown",
    delivery_review_status: "approved",
    duration: 5,
    coin_cost_snapshot: 12,
    coin_refunded_at: null,
    provider_last_checked_at: null,
    provider_next_check_at: null,
    submission_attempted_at: new Date().toISOString(),
    real_submission_counted_at: null,
    created_at: new Date().toISOString(),
    updated_at: new Date().toISOString(),
    completed_at: null,
    expires_at: new Date(Date.now() + 86400000).toISOString(),
    error: null,
    needs_review: true,
    ledger: [
      {
        id: "test-ledger",
        delta: -12,
        balance_after: 88,
        entry_type: "generation_debit",
        reason: "Mocked generation",
      },
    ],
    ...overrides,
  }
}

test("unknown task shows its ledger and prevents unchecked manual settlement", async ({
  page,
}) => {
  await mockAdmin(page)
  let requests = 0
  await page.route(
    `**/api/v1/admin/app/video-tasks/${taskId}/resolve`,
    async (route) => {
      const body = route.request().postDataJSON()
      expect(body).toMatchObject({
        resolution: "not_submitted",
        provider_confirmed: true,
      })
      expect(body.idempotency_key).toBeTruthy()
      expect(body).not.toHaveProperty("delta")
      expect(route.request().headers().authorization).toBe(
        "Bearer qa-admin-token",
      )
      requests++
      await route.fulfill({
        json: task({
          status: "failed",
          coin_refunded_at: new Date().toISOString(),
        }),
      })
    },
  )
  await page.goto("/video-tasks")
  await expect(
    page.getByText("共 1 条；显示最近 100 条，每分钟更新。", { exact: true }),
  ).toBeVisible()
  await page.getByRole("button", { name: /dance-1/ }).click()
  await expect(
    page.getByRole("button", { name: "核对供应商状态" }),
  ).toBeDisabled()
  const settle = page.getByRole("button", { name: "按原扣币记录结案" })
  await expect(settle).toBeDisabled()
  await page
    .getByLabel("操作原因（至少 5 字）")
    .fill("Supplier support confirmed original request was not accepted")
  await page
    .getByLabel("证据说明/供应商工单号（至少 10 字，勿填密钥或私人图片地址）")
    .fill("Supplier support ticket MOCK-001 confirms no accepted prediction")
  await expect(settle).toBeDisabled()
  await page.getByRole("checkbox").check()
  await settle.click()
  await expect.poll(() => requests).toBe(1)
  await expect(
    page.getByText("已审计结案，金币补偿仅按原扣币快照执行一次", {
      exact: true,
    }),
  ).toBeVisible()
})

test("reconciliation retries reuse the idempotency key and never create a generation", async ({
  page,
}) => {
  await mockAdmin(page)
  await page.route(`**/api/v1/admin/app/video-tasks/${taskId}`, (route) =>
    route.fulfill({
      json: task({ provider_task_id: "qa-existing-prediction" }),
    }),
  )
  const keys: string[] = []
  await page.route(
    `**/api/v1/admin/app/video-tasks/${taskId}/reconcile`,
    async (route) => {
      keys.push(route.request().postDataJSON().idempotency_key)
      await route.fulfill(
        keys.length === 1
          ? { status: 502, json: { detail: "Mock transient failure" } }
          : {
              json: task({
                status: "running",
                provider_task_id: "qa-existing-prediction",
              }),
            },
      )
    },
  )
  let generationCalls = 0
  await page.route("**/api/v1/app/video-tasks", async (route) => {
    generationCalls++
    await route.abort()
  })
  await page.goto("/video-tasks")
  await page.getByRole("button", { name: /dance-1/ }).click()
  await page
    .getByLabel("操作原因（至少 5 字）")
    .fill("Check existing supplier prediction after delayed callback")
  const reconcile = page.getByRole("button", { name: "核对供应商状态" })
  await reconcile.click()
  await expect.poll(() => keys.length).toBe(1)
  await expect(reconcile).toBeEnabled()
  await reconcile.click()
  await expect.poll(() => keys.length).toBe(2)
  expect(keys[0]).toBe(keys[1])
  expect(generationCalls).toBe(0)
})

for (const decision of ["approve", "reject"] as const) {
  test(`pending output requires private preview and recorded ${decision} decision`, async ({
    page,
  }) => {
    await mockAdmin(page)
    const pending = task({
      status: "succeeded",
      delivery_review_status: "pending",
    })
    await page.route("**/api/v1/admin/app/video-tasks?**", (route) =>
      route.fulfill({ json: { data: [pending], count: 1 } }),
    )
    await page.route(`**/api/v1/admin/app/video-tasks/${taskId}`, (route) =>
      route.fulfill({ json: pending }),
    )
    let previews = 0
    let sourcePreviews = 0
    await page.route(
      `**/api/v1/admin/app/video-tasks/${taskId}/review-source-image/${uploadId}`,
      (route) => {
        sourcePreviews++
        return route.fulfill({
          contentType: "image/png",
          body: Buffer.from("synthetic source image"),
        })
      },
    )
    await page.route(
      `**/api/v1/admin/app/video-tasks/${taskId}/review-video`,
      (route) => {
        expect(route.request().headers().authorization).toBe(
          "Bearer qa-admin-token",
        )
        previews++
        return route.fulfill({
          contentType: "video/mp4",
          body: Buffer.from("synthetic review preview"),
        })
      },
    )
    let decisions = 0
    await page.route(
      `**/api/v1/admin/app/video-tasks/${taskId}/content-review`,
      (route) => {
        const body = route.request().postDataJSON()
        expect(body).toMatchObject({
          decision,
          reason: "Reviewed the synthetic output against policy",
        })
        expect(body.idempotency_key).toBeTruthy()
        expect(body.review_checks).toEqual(
          decision === "approve"
            ? ["subject_continuity", "requested_motion", "visual_quality"]
            : [],
        )
        expect(body).not.toHaveProperty("delta")
        expect(route.request().headers().authorization).toBe(
          "Bearer qa-admin-token",
        )
        decisions++
        return route.fulfill({
          json: task({
            delivery_review_status:
              decision === "approve" ? "approved" : "rejected",
          }),
        })
      },
    )
    await page.goto("/video-tasks")
    await page.getByRole("button", { name: /dance-1/ }).click()
    const action = page.getByRole("button", {
      name: decision === "approve" ? "批准交付" : "拒绝并退点",
    })
    await expect(action).toBeDisabled()
    await page
      .getByLabel("操作原因（至少 5 字）")
      .fill("Reviewed the synthetic output against policy")
    await page.getByRole("button", { name: "加载私有预览" }).click()
    await expect(page.getByLabel("待审核作品预览")).toBeVisible()
    await expect(action).toBeDisabled()
    await page.getByRole("button", { name: "加载原图" }).click()
    await expect(page.getByAltText("待比对的用户原图")).toBeVisible()
    await page
      .getByRole("checkbox", {
        name: "我已完整播放视频，对照原图核查开头、中段和结尾，并记录审核原因。",
      })
      .check()
    if (decision === "approve") {
      await expect(action).toBeDisabled()
      await page.getByRole("checkbox", { name: /与原图核对脸/ }).check()
      await page.getByRole("checkbox", { name: /承诺的动作清楚可见/ }).check()
      await page.getByRole("checkbox", { name: /整段无尾巴分叉/ }).check()
    }
    await action.click()
    await expect.poll(() => previews).toBe(1)
    await expect.poll(() => sourcePreviews).toBe(1)
    await expect.poll(() => decisions).toBe(1)
  })
}

test("non-superuser cannot open task operations", async ({ page }) => {
  await mockAdmin(page, false)
  await page.goto("/video-tasks")
  await expect(page).toHaveURL(/\/$/)
  await expect(
    page.getByRole("button", { name: "按原扣币记录结案" }),
  ).toHaveCount(0)
})

test("source image review requires private preview and explicit decision", async ({
  page,
}) => {
  await mockAdmin(page)
  const upload = {
    id: "00000000-0000-4000-8000-000000000003",
    app_user_id: userId,
    effect_id: "00000000-0000-4000-8000-000000000004",
    effect_slug: "anime-comedy",
    effect_title: "动漫搞笑换图",
    category_slug: "anime",
    content_type: "image/png",
    size: 1024,
    rights_confirmed: true,
    status: "active",
    review_status: "pending",
    created_at: new Date().toISOString(),
    expires_at: new Date(Date.now() + 3600000).toISOString(),
    reviewed_at: null,
    reviewed_by_admin_id: null,
    review_note: null,
  }
  await page.route("**/api/v1/admin/app/uploads?**", (route) =>
    route.fulfill({ json: { data: [upload], count: 1 } }),
  )
  let previews = 0
  await page.route(
    `**/api/v1/admin/app/uploads/${upload.id}/review-image`,
    async (route) => {
      previews++
      await route.fulfill({
        contentType: "image/png",
        body: Buffer.from(
          "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVQIHWP4z8DwHwAFgAI/ScL/nwAAAABJRU5ErkJggg==",
          "base64",
        ),
      })
    },
  )
  const decisions: string[] = []
  await page.route(
    `**/api/v1/admin/app/uploads/${upload.id}/content-review`,
    async (route) => {
      const body = route.request().postDataJSON()
      expect(body.reason).toBe("Reviewed synthetic image")
      expect(body.idempotency_key).toBeTruthy()
      expect(body.review_checks).toEqual([
        "usage_rights",
        "effect_scope",
        "content_safety",
        "subject_visibility",
        "image_quality",
      ])
      decisions.push(body.decision)
      await route.fulfill({
        json: {
          ...upload,
          review_status: body.decision === "approve" ? "approved" : "rejected",
        },
      })
    },
  )
  await page.goto("/upload-reviews")
  await page.getByRole("button", { name: /动漫搞笑换图.*image\/png/ }).click()
  await expect(page.getByText(/anime \/ 动漫搞笑换图/)).toBeVisible()
  const approve = page.getByRole("button", { name: "批准素材" })
  await expect(approve).toBeDisabled()
  await page
    .getByLabel("审核原因（至少 5 字）")
    .fill("Reviewed synthetic image")
  await page.getByLabel(/我已查看原图/).check()
  await expect(approve).toBeDisabled()
  await page.getByRole("button", { name: "加载私有预览" }).click()
  await expect(page.getByAltText("待审核用户源照片")).toBeVisible()
  await page.getByLabel(/已核对用户的素材使用权声明/).check()
  await page.getByLabel(/素材符合本次预期用途/).check()
  await expect(approve).toBeDisabled()
  await page.getByLabel(/未发现色情露骨/).check()
  await expect(approve).toBeDisabled()
  await page.getByLabel(/目标主体足够清楚/).check()
  await page.getByLabel(/脸和关键特征无严重遮挡/).check()
  await approve.click()
  await expect.poll(() => previews).toBe(1)
  await expect.poll(() => decisions).toEqual(["approve"])
})
