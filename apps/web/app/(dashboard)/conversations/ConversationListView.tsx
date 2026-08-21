'use client'

import { useState, useEffect, useRef } from 'react'
import { useRouter } from 'next/navigation'
import { formatDistanceToNow, format } from 'date-fns'
import { Search, ChevronLeft, ChevronRight, MessageSquare } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ConversationStatusBadge } from '@/components/conversations/ConversationStatusBadge'
import { useConversations, type ConversationsParams } from '@/hooks/useConversations'
import type { Conversation, ConversationStatus } from '@/types/conversations'
import { cn } from '@/lib/utils'

const STATUS_TABS: { label: string; value: ConversationStatus | 'all' }[] = [
  { label: 'All', value: 'all' },
  { label: 'Active', value: 'active' },
  { label: 'Waiting for Human', value: 'waiting_for_human' },
  { label: 'Resolved', value: 'resolved' },
  { label: 'Archived', value: 'archived' },
]

const PAGE_SIZE = 20

function SkeletonRow() {
  return (
    <div className="grid grid-cols-[1fr_auto_auto_auto] gap-4 px-4 py-3 items-center animate-pulse">
      <div className="space-y-1.5">
        <div className="h-4 w-32 rounded bg-muted" />
        <div className="h-3 w-24 rounded bg-muted" />
      </div>
      <div className="h-5 w-24 rounded-full bg-muted" />
      <div className="h-3 w-20 rounded bg-muted" />
      <div className="h-3 w-16 rounded bg-muted" />
    </div>
  )
}

export function ConversationListView() {
  const router = useRouter()

  const [statusFilter, setStatusFilter] = useState<ConversationStatus | 'all'>('all')
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [page, setPage] = useState(1)

  // Debounce search input 300 ms
  const debounceTimer = useRef<ReturnType<typeof setTimeout> | null>(null)
  useEffect(() => {
    if (debounceTimer.current) clearTimeout(debounceTimer.current)
    debounceTimer.current = setTimeout(() => {
      setDebouncedSearch(searchInput)
      setPage(1)
    }, 300)
    return () => {
      if (debounceTimer.current) clearTimeout(debounceTimer.current)
    }
  }, [searchInput])

  // Reset page when filters change
  useEffect(() => {
    setPage(1)
  }, [statusFilter])

  const params: ConversationsParams = {
    page,
    page_size: PAGE_SIZE,
    status: statusFilter,
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
  }

  const { data, isLoading, isError } = useConversations(params)

  const totalPages = data?.pages ?? 1
  const conversations: Conversation[] = data?.items ?? []

  return (
    <div className="space-y-4">
      {/* Filters row */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {/* Status tabs */}
        <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter by status">
          {STATUS_TABS.map((tab) => (
            <button
              key={tab.value}
              role="tab"
              aria-selected={statusFilter === tab.value}
              onClick={() => setStatusFilter(tab.value)}
              className={cn(
                'rounded-full px-3 py-1 text-sm font-medium transition-colors',
                statusFilter === tab.value
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted text-muted-foreground hover:bg-muted/80'
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Search */}
        <div className="relative w-full sm:w-64">
          <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
          <Input
            value={searchInput}
            onChange={(e) => setSearchInput(e.target.value)}
            placeholder="Search customer…"
            className="pl-8"
            aria-label="Search conversations by customer"
          />
        </div>
      </div>

      {/* Table */}
      <Card>
        {/* Header */}
        <div className="grid grid-cols-[1fr_auto_auto_auto] gap-4 px-4 py-2 border-b text-xs font-medium text-muted-foreground uppercase tracking-wide">
          <span>Customer</span>
          <span className="min-w-[130px] text-right">Status</span>
          <span className="min-w-[120px] text-right">Last Message</span>
          <span className="min-w-[100px] text-right">Created</span>
        </div>

        <CardContent className="p-0">
          {isLoading && (
            <div>
              {Array.from({ length: 6 }).map((_, i) => (
                <SkeletonRow key={i} />
              ))}
            </div>
          )}

          {isError && (
            <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
              <MessageSquare className="h-8 w-8 opacity-40" />
              <p className="text-sm">Failed to load conversations. Please try again.</p>
            </div>
          )}

          {!isLoading && !isError && conversations.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
              <MessageSquare className="h-8 w-8 opacity-40" />
              <p className="text-sm">No conversations found.</p>
            </div>
          )}

          {!isLoading &&
            !isError &&
            conversations.map((conv) => (
              <button
                key={conv.id}
                onClick={() => router.push(`/dashboard/conversations/${conv.id}`)}
                className={cn(
                  'w-full grid grid-cols-[1fr_auto_auto_auto] gap-4 px-4 py-3 items-center text-left',
                  'border-b last:border-b-0 hover:bg-muted/50 transition-colors cursor-pointer'
                )}
              >
                <div className="min-w-0">
                  <p className="font-medium text-sm truncate">
                    {conv.customer_name ?? 'Unknown Customer'}
                  </p>
                  <p className="text-xs text-muted-foreground truncate">
                    {conv.customer_phone_number}
                  </p>
                </div>

                <div className="min-w-[130px] flex justify-end">
                  <ConversationStatusBadge status={conv.status} />
                </div>

                <div className="min-w-[120px] text-right">
                  <span className="text-xs text-muted-foreground">
                    {conv.last_message_at
                      ? formatDistanceToNow(new Date(conv.last_message_at), { addSuffix: true })
                      : '—'}
                  </span>
                </div>

                <div className="min-w-[100px] text-right">
                  <span className="text-xs text-muted-foreground">
                    {format(new Date(conv.created_at), 'MMM d, yyyy')}
                  </span>
                </div>
              </button>
            ))}
        </CardContent>
      </Card>

      {/* Pagination */}
      {!isLoading && !isError && (data?.total ?? 0) > 0 && (
        <div className="flex items-center justify-between text-sm text-muted-foreground">
          <span>
            Page {page} of {totalPages} &bull; {data?.total} total
          </span>
          <div className="flex gap-2">
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage((p) => Math.max(1, p - 1))}
              disabled={page === 1}
              aria-label="Previous page"
            >
              <ChevronLeft className="h-4 w-4" />
              Prev
            </Button>
            <Button
              variant="outline"
              size="sm"
              onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
              disabled={page >= totalPages}
              aria-label="Next page"
            >
              Next
              <ChevronRight className="h-4 w-4" />
            </Button>
          </div>
        </div>
      )}
    </div>
  )
}
