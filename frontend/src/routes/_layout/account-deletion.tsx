import { useQuery } from "@tanstack/react-query"
import { createFileRoute, redirect } from "@tanstack/react-router"
import type { ColumnDef } from "@tanstack/react-table"
import { useState } from "react"

import {
  AdminAppService,
  type AppAccountDeletionRequestAdminPublic,
  UsersService,
} from "@/client"
import {
  CopyId,
  DateTime,
  EmptyState,
  PageHeader,
  StatusBadge,
} from "@/components/AppAdmin/common"
import { DataTable } from "@/components/Common/DataTable"
import { Button } from "@/components/ui/button"

const PAGE_SIZE = 50

export const Route = createFileRoute("/_layout/account-deletion")({
  component: AccountDeletionQueue,
  beforeLoad: async () => {
    const { data: user } = await UsersService.readUserMe()
    if (!user.is_superuser) throw redirect({ to: "/" })
  },
  head: () => ({
    meta: [{ title: "Account Deletion - App Server Platform" }],
  }),
})

const inventoryLabels: Record<string, string> = {
  devices: "Devices",
  identities: "Login identities",
  sessions: "Sessions",
  uploads: "Uploads",
  video_tasks: "Video tasks",
  video_webhook_events: "Video webhook events",
  reports_as_reporter: "Reports submitted",
  reports_on_owned_tasks: "Reports on owned videos",
  contents: "Posts",
  content_images: "Post images",
  generations: "Legacy generations",
  coin_accounts: "Coin accounts",
  coin_ledger_entries: "Coin ledger entries",
  orders: "Orders",
  order_events: "Order events",
  payment_cases: "Payment cases",
  paypal_replacements: "PayPal replacements",
  inflight_video_tasks: "Video tasks still running",
  open_payment_cases: "Payment cases still open",
  orders_scheduled_for_reconciliation: "Orders awaiting reconciliation",
  upload_object_keys: "Upload key records retained",
  upload_objects_pending_deletion: "Uploads awaiting storage deletion",
  video_output_object_keys: "Video outputs awaiting storage deletion",
  video_outputs_awaiting_review: "Video outputs awaiting review",
  profile_avatar_urls: "Profile avatar URLs to check",
  generation_reference_image_urls: "Legacy reference image URLs to check",
  generation_character_image_urls: "Legacy character image URLs to check",
  generation_output_urls: "Legacy output URLs to check",
  provider_output_urls: "Provider output URLs to check",
  media_read_grants: "Short-lived media read grants",
}

const columns = (
  inspect: (requestId: string) => void,
): ColumnDef<AppAccountDeletionRequestAdminPublic>[] => [
  {
    accessorKey: "id",
    header: "Request ID",
    cell: ({ row }) => <CopyId id={row.original.id} />,
  },
  {
    accessorKey: "app_user_id",
    header: "App user",
    cell: ({ row }) =>
      row.original.app_user_id ? (
        <CopyId id={row.original.app_user_id} />
      ) : (
        <span className="text-muted-foreground">Removed</span>
      ),
  },
  {
    accessorKey: "status",
    header: "Status",
    cell: ({ row }) => <StatusBadge status={row.original.status} />,
  },
  {
    accessorKey: "requested_at",
    header: "Requested",
    cell: ({ row }) => <DateTime value={row.original.requested_at} />,
  },
  {
    accessorKey: "due_at",
    header: "Due",
    cell: ({ row }) => (
      <div className="flex flex-col gap-1">
        <DateTime value={row.original.due_at} />
        {row.original.status !== "completed" &&
          Date.parse(row.original.due_at) < Date.now() && (
            <span className="font-semibold text-destructive">Overdue</span>
          )}
      </div>
    ),
  },
  {
    accessorKey: "retention_notice",
    header: "Retention disclosed",
    cell: ({ row }) => (
      <span className="block max-w-xs whitespace-normal text-sm">
        {row.original.retention_notice}
      </span>
    ),
  },
  {
    accessorKey: "completed_at",
    header: "Completed",
    cell: ({ row }) => <DateTime value={row.original.completed_at} />,
  },
  {
    id: "inventory",
    header: "Linked records",
    cell: ({ row }) => (
      <Button
        variant="outline"
        size="sm"
        disabled={!row.original.app_user_id}
        onClick={() => inspect(row.original.id)}
      >
        View counts
      </Button>
    ),
  },
]

function AccountDeletionQueue() {
  const [page, setPage] = useState(0)
  const [showCompleted, setShowCompleted] = useState(false)
  const [selectedRequestId, setSelectedRequestId] = useState<string | null>(
    null,
  )
  const status = showCompleted ? "completed" : "open"
  const queue = useQuery({
    queryKey: ["admin-account-deletion", status, page],
    queryFn: async () =>
      (
        await AdminAppService.readAccountDeletionRequests({
          query: { skip: page * PAGE_SIZE, limit: PAGE_SIZE, status },
        })
      ).data,
  })
  const inventory = useQuery({
    queryKey: ["admin-account-deletion-inventory", selectedRequestId],
    enabled: selectedRequestId !== null,
    queryFn: async () => {
      if (!selectedRequestId) throw new Error("No request selected")
      return (
        await AdminAppService.readAccountDeletionInventory({
          path: { request_id: selectedRequestId },
        })
      ).data
    },
  })

  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Account deletion requests"
        description="Review user requests and deadlines. Completion requires verified removal of account data and any required retention review."
        action={
          <Button variant="outline" onClick={() => void queue.refetch()}>
            Refresh
          </Button>
        }
      />
      <div className="flex gap-2">
        <Button
          variant={showCompleted ? "outline" : "default"}
          onClick={() => {
            setShowCompleted(false)
            setPage(0)
          }}
        >
          Open requests
        </Button>
        <Button
          variant={showCompleted ? "default" : "outline"}
          onClick={() => {
            setShowCompleted(true)
            setPage(0)
          }}
        >
          Completed
        </Button>
      </div>
      {queue.isPending ? (
        <p className="text-muted-foreground">Loading requests...</p>
      ) : queue.isError ? (
        <p role="alert" className="text-destructive">
          Unable to load deletion requests. Refresh to retry.
        </p>
      ) : queue.data.data.length === 0 ? (
        <EmptyState
          title={showCompleted ? "No completed requests" : "No open requests"}
          description="Requests will appear here after an App user submits one."
        />
      ) : (
        <DataTable
          columns={columns(setSelectedRequestId)}
          data={queue.data.data}
        />
      )}
      {selectedRequestId && (
        <section
          className="rounded-lg border p-4"
          aria-label="Linked record counts"
        >
          <div className="mb-3 flex items-center justify-between gap-3">
            <h2 className="font-semibold">Linked records</h2>
            <div className="flex gap-2">
              <Button
                variant="outline"
                size="sm"
                onClick={() => void inventory.refetch()}
              >
                Refresh counts
              </Button>
              <Button
                variant="outline"
                size="sm"
                onClick={() => setSelectedRequestId(null)}
              >
                Close
              </Button>
            </div>
          </div>
          <p className="mb-3 text-sm text-muted-foreground">
            Read-only database counts. Deleted uploads retain key records for
            audit, while the pending count tracks objects still requiring
            storage deletion. These counts overlap the totals above. Verify
            provider state, retention rules and external storage before
            completing deletion.
          </p>
          {inventory.isPending ? (
            <p className="text-muted-foreground">Loading counts...</p>
          ) : inventory.isError ? (
            <p role="alert" className="text-destructive">
              Unable to load linked records. Select the request again to retry.
            </p>
          ) : (
            <dl className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
              {Object.entries(inventory.data.counts).map(([key, count]) => (
                <div
                  key={key}
                  className="flex justify-between gap-3 border-b py-1 text-sm"
                >
                  <dt>{inventoryLabels[key] ?? key}</dt>
                  <dd className="font-medium">{count}</dd>
                </div>
              ))}
            </dl>
          )}
        </section>
      )}
      {queue.data && queue.data.count > 0 && (
        <div className="flex items-center justify-end gap-3 text-sm text-muted-foreground">
          <span>
            {page * PAGE_SIZE + 1}–
            {Math.min((page + 1) * PAGE_SIZE, queue.data.count)} of{" "}
            {queue.data.count}
          </span>
          <Button
            variant="outline"
            disabled={page === 0}
            onClick={() => setPage((value) => value - 1)}
          >
            Previous
          </Button>
          <Button
            variant="outline"
            disabled={(page + 1) * PAGE_SIZE >= queue.data.count}
            onClick={() => setPage((value) => value + 1)}
          >
            Next
          </Button>
        </div>
      )}
    </div>
  )
}
