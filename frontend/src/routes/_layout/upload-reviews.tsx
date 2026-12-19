import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import { useEffect, useRef, useState } from "react"
import { toast } from "sonner"

import {
  type AdminUploadPublic,
  AdminUploadReviewsService,
  UsersService,
} from "@/client"
import { CopyId, DateTime, PageHeader } from "@/components/AppAdmin/common"
import { Button } from "@/components/ui/button"
import { Card, CardContent } from "@/components/ui/card"
import { Input } from "@/components/ui/input"
import { Label } from "@/components/ui/label"
import { createIdempotencyKey } from "@/utils"

const reviewChecks = [
  { id: "usage_rights", label: "已核对用户的素材使用权声明；权属不明时拒绝" },
  {
    id: "effect_scope",
    label: "素材符合本次预期用途；首期创意生成不接受真人肖像",
  },
  {
    id: "content_safety",
    label: "未发现色情露骨、未授权角色或商标、冒充及欺骗性内容",
  },
  {
    id: "subject_visibility",
    label: "目标主体足够清楚，背景人物或其他动物不会被误作主体",
  },
  {
    id: "image_quality",
    label: "脸和关键特征无严重遮挡、暗部、过曝或模糊，姿态适合目标动作",
  },
] as const

export const Route = createFileRoute("/_layout/upload-reviews")({
  component: UploadReviews,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({ meta: [{ title: "Upload Reviews - Vireal Admin" }] }),
})

function UploadReviews() {
  const queryClient = useQueryClient()
  const [selected, setSelected] = useState<AdminUploadPublic | null>(null)
  const [preview, setPreview] = useState<{ id: string; url: string } | null>(
    null,
  )
  const [reason, setReason] = useState("")
  const [confirmed, setConfirmed] = useState(false)
  const [checkedRules, setCheckedRules] = useState<string[]>([])
  const selectedId = useRef("")
  const requestKeys = useRef(
    new Map<string, { signature: string; key: string }>(),
  )
  const uploads = useQuery({
    queryKey: ["admin-upload-reviews"],
    queryFn: async () =>
      (await AdminUploadReviewsService.readUploads({ query: { limit: 100 } }))
        .data,
    refetchInterval: 60000,
  })
  useEffect(
    () => () => {
      if (preview) URL.revokeObjectURL(preview.url)
    },
    [preview],
  )
  const choose = (upload: AdminUploadPublic) => {
    selectedId.current = upload.id
    setSelected(upload)
    setPreview(null)
    setReason("")
    setConfirmed(false)
    setCheckedRules([])
  }
  const loadPreview = useMutation({
    mutationFn: async (id: string) => {
      const response = await AdminUploadReviewsService.readImageForReview({
        path: { upload_id: id },
        responseType: "blob",
      })
      if (
        !(response.data instanceof Blob) ||
        !["image/jpeg", "image/png", "image/webp"].includes(response.data.type)
      ) {
        throw new Error("Invalid review image")
      }
      return { id, blob: response.data }
    },
    onSuccess: ({ id, blob }) => {
      if (selectedId.current === id)
        setPreview({ id, url: URL.createObjectURL(blob) })
    },
    onError: () => toast.error("私有预览加载失败，请核查权限和素材存储。"),
  })
  const keyFor = (decision: "approve" | "reject") => {
    const signature = JSON.stringify({
      id: selected?.id,
      decision,
      reason: reason.trim(),
      review_checks:
        decision === "approve"
          ? reviewChecks
              .map(({ id }) => id)
              .filter((id) => checkedRules.includes(id))
          : [],
    })
    const previous = requestKeys.current.get(decision)
    if (previous?.signature === signature) return previous.key
    const key = createIdempotencyKey()
    requestKeys.current.set(decision, { signature, key })
    return key
  }
  const review = useMutation({
    mutationFn: (decision: "approve" | "reject") =>
      AdminUploadReviewsService.reviewUpload({
        path: { upload_id: selected!.id },
        body: {
          decision,
          reason: reason.trim(),
          idempotency_key: keyFor(decision),
          review_checks:
            decision === "approve"
              ? reviewChecks
                  .map(({ id }) => id)
                  .filter((id) => checkedRules.includes(id))
              : [],
        },
      }),
    onSuccess: async (_response, decision) => {
      requestKeys.current.delete(decision)
      selectedId.current = ""
      setPreview(null)
      setSelected(null)
      setConfirmed(false)
      setCheckedRules([])
      toast.success(
        decision === "approve"
          ? selected?.effect_id
            ? "已批准素材用于指定效果"
            : "已批准素材；未绑定效果，不能用于生成"
          : "已拒绝并删除素材",
      )
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ["admin-upload-reviews"] }),
        queryClient.invalidateQueries({
          queryKey: ["admin-app-operation-logs"],
        }),
      ])
    },
    onError: () => toast.error("审核未完成，请检查权限、素材状态并重试。"),
  })
  const busy = loadPreview.isPending || review.isPending
  const canReview = Boolean(
    selected &&
      preview?.id === selected.id &&
      reason.trim().length >= 5 &&
      confirmed &&
      !busy,
  )
  const canApprove = canReview && checkedRules.length === reviewChecks.length
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Upload Reviews"
        description="逐张审核用户源照片。批准后才允许生成；拒绝会删除私有素材。"
      />
      <div className="flex gap-3">
        <Button variant="outline" onClick={() => void uploads.refetch()}>
          刷新待审列表
        </Button>
        <span className="self-center text-sm text-muted-foreground">
          待审 {uploads.data?.count ?? 0} 张，每分钟更新
        </span>
      </div>
      <div className="grid gap-6 xl:grid-cols-2">
        <Card>
          <CardContent className="space-y-3 pt-6">
            {uploads.isLoading && <p>正在读取素材…</p>}
            {uploads.isError && (
              <p role="alert">素材读取失败，请刷新或检查权限。</p>
            )}
            {uploads.data?.data.length === 0 && <p>当前没有待审素材。</p>}
            <div className="max-h-[640px] divide-y overflow-auto rounded-lg border">
              {uploads.data?.data.map((upload) => (
                <button
                  type="button"
                  key={upload.id}
                  onClick={() => choose(upload)}
                  className="flex w-full flex-col gap-1 p-3 text-left hover:bg-muted"
                  aria-current={selected?.id === upload.id ? "true" : undefined}
                >
                  <span className="font-medium">
                    {upload.effect_title || "未指定生成效果"} ·{" "}
                    {upload.content_type} · {Math.ceil(upload.size / 1024)} KB
                  </span>
                  <span className="text-xs text-muted-foreground">
                    {upload.id}
                  </span>
                  <span className="text-xs text-muted-foreground">
                    <DateTime value={upload.created_at} />
                  </span>
                </button>
              ))}
            </div>
          </CardContent>
        </Card>
        <Card>
          <CardContent className="space-y-4 pt-6">
            {!selected && <p>选择一张待审素材。</p>}
            {selected && (
              <>
                <div>
                  <span className="font-medium">素材 ID：</span>
                  <CopyId id={selected.id} />
                </div>
                <div>
                  <span className="font-medium">用户 ID：</span>
                  <CopyId id={selected.app_user_id} />
                </div>
                <p>
                  使用权确认：
                  {selected.rights_confirmed ? "已确认" : "未确认，不能批准"}
                </p>
                <p>
                  目标效果：
                  {selected.effect_title
                    ? `${selected.category_slug || "未分类"} / ${selected.effect_title} (${selected.effect_slug})`
                    : "未指定；该素材不能用于生成"}
                </p>
                <p>
                  过期时间：
                  <DateTime value={selected.expires_at} />
                </p>
                <Button
                  variant="outline"
                  disabled={busy}
                  onClick={() => loadPreview.mutate(selected.id)}
                >
                  加载私有预览
                </Button>
                {preview?.id === selected.id && (
                  <img
                    src={preview.url}
                    alt="待审核用户源照片"
                    className="max-h-[440px] max-w-full rounded border object-contain"
                  />
                )}
                <div className="space-y-2">
                  <Label htmlFor="upload-review-reason">
                    审核原因（至少 5 字）
                  </Label>
                  <Input
                    id="upload-review-reason"
                    value={reason}
                    onChange={(event) => setReason(event.target.value)}
                    maxLength={500}
                  />
                </div>
                <label className="flex items-start gap-2 text-sm">
                  <input
                    type="checkbox"
                    checked={confirmed}
                    onChange={(event) => setConfirmed(event.target.checked)}
                  />
                  我已查看原图并按素材审核规则作出决定；拒绝会删除该素材。
                </label>
                <fieldset className="space-y-2 rounded border p-3">
                  <legend className="px-1 text-sm font-medium">
                    批准前逐项核查
                  </legend>
                  {reviewChecks.map(({ id, label }) => (
                    <label key={id} className="flex items-start gap-2 text-sm">
                      <input
                        type="checkbox"
                        checked={checkedRules.includes(id)}
                        onChange={(event) =>
                          setCheckedRules((current) =>
                            event.target.checked
                              ? [...current, id]
                              : current.filter((item) => item !== id),
                          )
                        }
                      />
                      {label}
                    </label>
                  ))}
                </fieldset>
                <div className="flex gap-2">
                  <Button
                    disabled={!canApprove || !selected.rights_confirmed}
                    onClick={() => review.mutate("approve")}
                  >
                    批准素材
                  </Button>
                  <Button
                    variant="destructive"
                    disabled={!canReview}
                    onClick={() => review.mutate("reject")}
                  >
                    拒绝并删除
                  </Button>
                </div>
              </>
            )}
          </CardContent>
        </Card>
      </div>
    </div>
  )
}
