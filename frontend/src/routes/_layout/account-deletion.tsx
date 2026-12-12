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

const columns: ColumnDef<AppAccountDeletionRequestAdminPublic>[] = [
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
]

function AccountDeletionQueue() {
  const [page, setPage] = useState(0)
  const [showCompleted, setShowCompleted] = useState(false)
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
        <DataTable columns={columns} data={queue.data.data} />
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
