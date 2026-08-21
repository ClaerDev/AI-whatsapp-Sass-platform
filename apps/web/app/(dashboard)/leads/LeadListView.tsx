'use client'

import { useState, useEffect, useRef } from 'react'
import { formatDistanceToNow, format } from 'date-fns'
import { Search, ChevronLeft, ChevronRight, Users } from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { LeadStatusBadge } from '@/components/leads/LeadStatusBadge'
import { LeadDetailModal } from '@/components/leads/LeadDetailModal'
import { useLeads, type LeadsParams } from '@/hooks/useLeads'
import type { Lead, LeadQualificationStatus } from '@/types/leads'
import { cn } from '@/lib/utils'

const STATUS_TABS: { label: string; value: LeadQualificationStatus | 'all' }[] = [
  { label: 'All', value: 'all' },
  { label: 'New', value: 'new' },
  { label: 'Contacted', value: 'contacted' },
  { label: 'Qualified', value: 'qualified' },
  { label: 'Unqualified', value: 'unqualified' },
  { label: 'Converted', value: 'converted' },
]

const PAGE_SIZE = 20

function SkeletonRow() {
  return (
    <div className="grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-3 items-center animate-pulse">
      <div className="space-y-1.5">
        <div className="h-4 w-32 rounded bg-muted" />
        <div className="h-3 w-24 rounded bg-muted" />
      </div>
      <div className="h-3 w-36 rounded bg-muted" />
      <div className="h-3 w-28 rounded bg-muted" />
      <div className="h-5 w-20 rounded-full bg-muted" />
      <div className="h-3 w-16 rounded bg-muted" />
    </div>
  )
}

export function LeadListView() {
  const [statusFilter, setStatusFilter] = useState<LeadQualificationStatus | 'all'>('all')
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [page, setPage] = useState(1)
  const [selectedLeadId, setSelectedLeadId] = useState<string | null>(null)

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
  }, [statusFilter, dateFrom, dateTo])

  const params: LeadsParams = {
    page,
    page_size: PAGE_SIZE,
    status: statusFilter,
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(dateFrom ? { date_from: dateFrom } : {}),
    ...(dateTo ? { date_to: dateTo } : {}),
  }

  const { data, isLoading, isError } = useLeads(params)

  const totalPages = data?.pages ?? 1
  const leads: Lead[] = data?.items ?? []

  // Date input shared classes — mimic the Input component style
  const dateInputClass = cn(
    'h-9 rounded-md border border-input bg-background px-3 py-1 text-sm',
    'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
    'text-foreground placeholder:text-muted-foreground'
  )

  return (
    <div className="space-y-4">
      {/* Filters row — top */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        {/* Status tabs */}
        <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter leads by status">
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
            placeholder="Search leads…"
            className="pl-8"
            aria-label="Search leads by name, phone, or email"
          />
        </div>
      </div>

      {/* Date range filter */}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted-foreground font-medium">Date range:</span>
        <div className="flex items-center gap-2">
          <label htmlFor="date-from" className="sr-only">
            From date
          </label>
          <input
            id="date-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            max={dateTo || undefined}
            className={dateInputClass}
            aria-label="Filter from date"
          />
          <span className="text-muted-foreground">to</span>
          <label htmlFor="date-to" className="sr-only">
            To date
          </label>
          <input
            id="date-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            min={dateFrom || undefined}
            className={dateInputClass}
            aria-label="Filter to date"
          />
          {(dateFrom || dateTo) && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setDateFrom('')
                setDateTo('')
              }}
              aria-label="Clear date filter"
            >
              Clear
            </Button>
          )}
        </div>
      </div>

      {/* Table */}
      <Card>
        {/* Header */}
        <div className="grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-2 border-b text-xs font-medium text-muted-foreground uppercase tracking-wide">
          <span>Customer</span>
          <span>Email</span>
          <span>Service Interest</span>
          <span className="min-w-[110px] text-right">Status</span>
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
              <Users className="h-8 w-8 opacity-40" />
              <p className="text-sm">Failed to load leads. Please try again.</p>
            </div>
          )}

          {!isLoading && !isError && leads.length === 0 && (
            <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
              <Users className="h-8 w-8 opacity-40" />
              <p className="text-sm">No leads found.</p>
            </div>
          )}

          {!isLoading &&
            !isError &&
            leads.map((lead) => (
              <button
                key={lead.id}
                onClick={() => setSelectedLeadId(lead.id)}
                className={cn(
                  'w-full grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-3 items-center text-left',
                  'border-b last:border-b-0 hover:bg-muted/50 transition-colors cursor-pointer'
                )}
                aria-label={`View lead: ${lead.customer_name ?? lead.customer_phone}`}
              >
                {/* Customer name + phone */}
                <div className="min-w-0">
                  <p className="font-medium text-sm truncate">
                    {lead.customer_name ?? 'Unknown Customer'}
                  </p>
                  <p className="text-xs text-muted-foreground truncate">{lead.customer_phone}</p>
                </div>

                {/* Email */}
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground truncate">
                    {lead.customer_email ?? '—'}
                  </p>
                </div>

                {/* Service interest */}
                <div className="min-w-0">
                  <p className="text-sm text-muted-foreground truncate">
                    {lead.service_interest ?? '—'}
                  </p>
                </div>

                {/* Status badge */}
                <div className="min-w-[110px] flex justify-end">
                  <LeadStatusBadge status={lead.qualification_status} />
                </div>

                {/* Created date */}
                <div className="min-w-[100px] text-right">
                  <span className="text-xs text-muted-foreground">
                    {formatDistanceToNow(new Date(lead.created_at), { addSuffix: true })}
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

      {/* Lead detail modal */}
      {selectedLeadId && (
        <LeadDetailModal
          leadId={selectedLeadId}
          onClose={() => setSelectedLeadId(null)}
        />
      )}
    </div>
  )
}
