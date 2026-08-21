'use client'

import { useState, useEffect, useRef } from 'react'
import {
  format,
  parseISO,
  isSameDay,
  isSameMonth,
  startOfMonth,
  endOfMonth,
  startOfWeek,
  endOfWeek,
  eachDayOfInterval,
  addMonths,
  subMonths,
  addWeeks,
  subWeeks,
  addDays,
  subDays,
} from 'date-fns'
import {
  Search,
  ChevronLeft,
  ChevronRight,
  CalendarDays,
} from 'lucide-react'
import { Input } from '@/components/ui/input'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { AppointmentStatusBadge } from '@/components/appointments/AppointmentStatusBadge'
import { AppointmentDetailModal } from '@/components/appointments/AppointmentDetailModal'
import { useAppointments, type AppointmentsParams } from '@/hooks/useAppointments'
import type { Appointment, AppointmentStatus } from '@/types/appointments'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

type ViewMode = 'list' | 'day' | 'week' | 'month'

const STATUS_TABS: { label: string; value: AppointmentStatus | 'all' }[] = [
  { label: 'All', value: 'all' },
  { label: 'Pending', value: 'pending' },
  { label: 'Confirmed', value: 'confirmed' },
  { label: 'Completed', value: 'completed' },
  { label: 'Canceled', value: 'canceled' },
  { label: 'Rescheduled', value: 'rescheduled' },
]

const VIEW_TABS: { label: string; value: ViewMode }[] = [
  { label: 'List', value: 'list' },
  { label: 'Day', value: 'day' },
  { label: 'Week', value: 'week' },
  { label: 'Month', value: 'month' },
]

const PAGE_SIZE = 20

// Colors for appointment chips in calendar views — keyed by status
const CHIP_COLOR: Record<AppointmentStatus, string> = {
  pending: 'bg-amber-100 text-amber-800 border-amber-200',
  confirmed: 'bg-blue-100 text-blue-800 border-blue-200',
  completed: 'bg-emerald-100 text-emerald-800 border-emerald-200',
  canceled: 'bg-red-100 text-red-700 border-red-200 line-through opacity-70',
  rescheduled: 'bg-gray-100 text-gray-700 border-gray-200',
}

// ---------------------------------------------------------------------------
// Skeleton row (list view)
// ---------------------------------------------------------------------------

function SkeletonRow() {
  return (
    <div className="grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-3 items-center animate-pulse">
      <div className="space-y-1.5">
        <div className="h-4 w-32 rounded bg-muted" />
        <div className="h-3 w-24 rounded bg-muted" />
      </div>
      <div className="h-3 w-28 rounded bg-muted" />
      <div className="h-3 w-36 rounded bg-muted" />
      <div className="h-5 w-24 rounded-full bg-muted" />
      <div className="h-8 w-20 rounded bg-muted" />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Appointment chip (used in calendar cells)
// ---------------------------------------------------------------------------

interface AppointmentChipProps {
  appointment: Appointment
  onClick: () => void
}

function AppointmentChip({ appointment, onClick }: AppointmentChipProps) {
  return (
    <button
      onClick={onClick}
      className={cn(
        'w-full text-left text-xs px-1.5 py-0.5 rounded border truncate',
        CHIP_COLOR[appointment.status]
      )}
      aria-label={`Appointment: ${appointment.customer_name} at ${format(parseISO(appointment.start_time), 'HH:mm')}`}
    >
      {format(parseISO(appointment.start_time), 'HH:mm')} {appointment.customer_name}
    </button>
  )
}

// ---------------------------------------------------------------------------
// Month view
// ---------------------------------------------------------------------------

interface MonthViewProps {
  currentDate: Date
  appointments: Appointment[]
  onSelectAppointment: (id: string) => void
}

function MonthView({ currentDate, appointments, onSelectAppointment }: MonthViewProps) {
  const start = startOfWeek(startOfMonth(currentDate), { weekStartsOn: 1 })
  const end = endOfWeek(endOfMonth(currentDate), { weekStartsOn: 1 })
  const days = eachDayOfInterval({ start, end })
  const today = new Date()

  const dayNames = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']

  return (
    <div className="border rounded-lg overflow-hidden">
      {/* Day name headers */}
      <div className="grid grid-cols-7 border-b bg-muted/50">
        {dayNames.map((name) => (
          <div key={name} className="px-2 py-2 text-xs font-medium text-muted-foreground text-center">
            {name}
          </div>
        ))}
      </div>

      {/* Calendar grid */}
      <div className="grid grid-cols-7">
        {days.map((day) => {
          const dayAppts = appointments.filter((a) => isSameDay(parseISO(a.start_time), day))
          const isToday = isSameDay(day, today)
          const isCurrentMonth = isSameMonth(day, currentDate)

          return (
            <div
              key={day.toISOString()}
              className={cn(
                'min-h-[100px] p-1.5 border-b border-r last:border-r-0',
                !isCurrentMonth && 'bg-muted/30'
              )}
            >
              <span
                className={cn(
                  'text-xs font-medium inline-flex items-center justify-center w-6 h-6 rounded-full mb-1',
                  isToday && 'bg-primary text-primary-foreground',
                  !isToday && isCurrentMonth && 'text-foreground',
                  !isToday && !isCurrentMonth && 'text-muted-foreground'
                )}
              >
                {format(day, 'd')}
              </span>
              <div className="space-y-0.5">
                {dayAppts.slice(0, 3).map((appt) => (
                  <AppointmentChip
                    key={appt.id}
                    appointment={appt}
                    onClick={() => onSelectAppointment(appt.id)}
                  />
                ))}
                {dayAppts.length > 3 && (
                  <p className="text-xs text-muted-foreground px-1">
                    +{dayAppts.length - 3} more
                  </p>
                )}
              </div>
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Week view
// ---------------------------------------------------------------------------

interface WeekViewProps {
  currentDate: Date
  appointments: Appointment[]
  onSelectAppointment: (id: string) => void
}

function WeekView({ currentDate, appointments, onSelectAppointment }: WeekViewProps) {
  const weekDays = Array.from({ length: 7 }, (_, i) =>
    addDays(startOfWeek(currentDate, { weekStartsOn: 1 }), i)
  )
  const today = new Date()

  return (
    <div className="border rounded-lg overflow-hidden">
      <div className="grid grid-cols-7 border-b bg-muted/50">
        {weekDays.map((day) => {
          const isToday = isSameDay(day, today)
          return (
            <div
              key={day.toISOString()}
              className={cn(
                'px-2 py-2 text-center',
                isToday && 'bg-primary/10'
              )}
            >
              <p className="text-xs text-muted-foreground">{format(day, 'EEE')}</p>
              <span
                className={cn(
                  'text-sm font-semibold inline-flex items-center justify-center w-7 h-7 rounded-full mx-auto',
                  isToday && 'bg-primary text-primary-foreground'
                )}
              >
                {format(day, 'd')}
              </span>
            </div>
          )
        })}
      </div>
      <div className="grid grid-cols-7 min-h-[300px]">
        {weekDays.map((day) => {
          const dayAppts = appointments
            .filter((a) => isSameDay(parseISO(a.start_time), day))
            .sort(
              (a, b) =>
                parseISO(a.start_time).getTime() - parseISO(b.start_time).getTime()
            )
          return (
            <div
              key={day.toISOString()}
              className="border-r last:border-r-0 p-1.5 space-y-0.5"
            >
              {dayAppts.map((appt) => (
                <AppointmentChip
                  key={appt.id}
                  appointment={appt}
                  onClick={() => onSelectAppointment(appt.id)}
                />
              ))}
            </div>
          )
        })}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Day view
// ---------------------------------------------------------------------------

interface DayViewProps {
  currentDate: Date
  appointments: Appointment[]
  onSelectAppointment: (id: string) => void
}

function DayView({ currentDate, appointments, onSelectAppointment }: DayViewProps) {
  const dayAppts = appointments
    .filter((a) => isSameDay(parseISO(a.start_time), currentDate))
    .sort(
      (a, b) =>
        parseISO(a.start_time).getTime() - parseISO(b.start_time).getTime()
    )

  return (
    <div className="border rounded-lg overflow-hidden">
      <div className="px-4 py-3 bg-muted/50 border-b">
        <h3 className="font-semibold text-sm">
          {format(currentDate, 'EEEE, MMMM d, yyyy')}
        </h3>
        <p className="text-xs text-muted-foreground mt-0.5">
          {dayAppts.length} appointment{dayAppts.length !== 1 ? 's' : ''}
        </p>
      </div>

      {dayAppts.length === 0 ? (
        <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
          <CalendarDays className="h-8 w-8 opacity-40" />
          <p className="text-sm">No appointments for this day.</p>
        </div>
      ) : (
        <div className="divide-y">
          {dayAppts.map((appt) => (
            <button
              key={appt.id}
              onClick={() => onSelectAppointment(appt.id)}
              className="w-full flex items-start gap-4 px-4 py-3 text-left hover:bg-muted/50 transition-colors"
              aria-label={`Appointment: ${appt.customer_name} at ${format(parseISO(appt.start_time), 'HH:mm')}`}
            >
              <div className="text-sm font-medium text-muted-foreground min-w-[80px]">
                {format(parseISO(appt.start_time), 'HH:mm')}
                <br />
                <span className="text-xs font-normal">
                  {format(parseISO(appt.end_time), 'HH:mm')}
                </span>
              </div>
              <div className="flex-1 min-w-0">
                <p className="font-medium text-sm truncate">{appt.customer_name}</p>
                {appt.service_type && (
                  <p className="text-xs text-muted-foreground truncate">{appt.service_type}</p>
                )}
              </div>
              <AppointmentStatusBadge status={appt.status} />
            </button>
          ))}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function AppointmentListView() {
  const [viewMode, setViewMode] = useState<ViewMode>('list')
  const [statusFilter, setStatusFilter] = useState<AppointmentStatus | 'all'>('all')
  const [searchInput, setSearchInput] = useState('')
  const [debouncedSearch, setDebouncedSearch] = useState('')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')
  const [page, setPage] = useState(1)
  const [selectedAppointmentId, setSelectedAppointmentId] = useState<string | null>(null)
  const [calendarDate, setCalendarDate] = useState(new Date())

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

  const params: AppointmentsParams = {
    page,
    page_size: PAGE_SIZE,
    status: statusFilter,
    ...(debouncedSearch ? { search: debouncedSearch } : {}),
    ...(dateFrom ? { date_from: dateFrom } : {}),
    ...(dateTo ? { date_to: dateTo } : {}),
    view: viewMode,
  }

  const { data, isLoading, isError } = useAppointments(params)

  const totalPages = data?.pages ?? 1
  const appointments: Appointment[] = data?.items ?? []

  // Date input shared classes
  const dateInputClass = cn(
    'h-9 rounded-md border border-input bg-background px-3 py-1 text-sm',
    'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
    'text-foreground placeholder:text-muted-foreground'
  )

  // Calendar navigation
  function handleCalendarPrev() {
    if (viewMode === 'month') setCalendarDate((d) => subMonths(d, 1))
    else if (viewMode === 'week') setCalendarDate((d) => subWeeks(d, 1))
    else if (viewMode === 'day') setCalendarDate((d) => subDays(d, 1))
  }

  function handleCalendarNext() {
    if (viewMode === 'month') setCalendarDate((d) => addMonths(d, 1))
    else if (viewMode === 'week') setCalendarDate((d) => addWeeks(d, 1))
    else if (viewMode === 'day') setCalendarDate((d) => addDays(d, 1))
  }

  function calendarTitle() {
    if (viewMode === 'month') return format(calendarDate, 'MMMM yyyy')
    if (viewMode === 'week') {
      const weekStart = startOfWeek(calendarDate, { weekStartsOn: 1 })
      const weekEnd = endOfWeek(calendarDate, { weekStartsOn: 1 })
      return `${format(weekStart, 'MMM d')} – ${format(weekEnd, 'MMM d, yyyy')}`
    }
    if (viewMode === 'day') return format(calendarDate, 'MMMM d, yyyy')
    return ''
  }

  const showCalendarNav = viewMode !== 'list'

  return (
    <div className="space-y-4">
      {/* Top row: view toggle + status tabs */}
      <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between flex-wrap">
        {/* View toggle */}
        <div className="flex gap-1" role="tablist" aria-label="Calendar view mode">
          {VIEW_TABS.map((tab) => (
            <button
              key={tab.value}
              role="tab"
              aria-selected={viewMode === tab.value}
              onClick={() => setViewMode(tab.value)}
              className={cn(
                'rounded-md px-3 py-1.5 text-sm font-medium transition-colors',
                viewMode === tab.value
                  ? 'bg-primary text-primary-foreground'
                  : 'bg-muted text-muted-foreground hover:bg-muted/80'
              )}
            >
              {tab.label}
            </button>
          ))}
        </div>

        {/* Search (list view only) */}
        {viewMode === 'list' && (
          <div className="relative w-full sm:w-64">
            <Search className="absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground" />
            <Input
              value={searchInput}
              onChange={(e) => setSearchInput(e.target.value)}
              placeholder="Search appointments…"
              className="pl-8"
              aria-label="Search appointments by customer name"
            />
          </div>
        )}
      </div>

      {/* Status filter tabs */}
      <div className="flex flex-wrap gap-1" role="tablist" aria-label="Filter appointments by status">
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

      {/* Date range filter */}
      <div className="flex flex-wrap items-center gap-3 text-sm">
        <span className="text-muted-foreground font-medium">Date range:</span>
        <div className="flex items-center gap-2">
          <label htmlFor="appt-date-from" className="sr-only">
            From date
          </label>
          <input
            id="appt-date-from"
            type="date"
            value={dateFrom}
            onChange={(e) => setDateFrom(e.target.value)}
            max={dateTo || undefined}
            className={dateInputClass}
            aria-label="Filter appointments from date"
          />
          <span className="text-muted-foreground">to</span>
          <label htmlFor="appt-date-to" className="sr-only">
            To date
          </label>
          <input
            id="appt-date-to"
            type="date"
            value={dateTo}
            onChange={(e) => setDateTo(e.target.value)}
            min={dateFrom || undefined}
            className={dateInputClass}
            aria-label="Filter appointments to date"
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

      {/* Calendar navigation (non-list views) */}
      {showCalendarNav && (
        <div className="flex items-center gap-3">
          <Button
            variant="outline"
            size="sm"
            onClick={handleCalendarPrev}
            aria-label="Previous period"
          >
            <ChevronLeft className="h-4 w-4" />
          </Button>
          <span className="text-sm font-semibold min-w-[180px] text-center">
            {calendarTitle()}
          </span>
          <Button
            variant="outline"
            size="sm"
            onClick={handleCalendarNext}
            aria-label="Next period"
          >
            <ChevronRight className="h-4 w-4" />
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setCalendarDate(new Date())}
            aria-label="Go to today"
          >
            Today
          </Button>
        </div>
      )}

      {/* Loading / Error states */}
      {isLoading && viewMode !== 'list' && (
        <div className="flex items-center justify-center py-16 text-muted-foreground">
          <div className="animate-pulse text-sm">Loading appointments…</div>
        </div>
      )}

      {isError && (
        <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
          <CalendarDays className="h-8 w-8 opacity-40" />
          <p className="text-sm">Failed to load appointments. Please try again.</p>
        </div>
      )}

      {/* Calendar views */}
      {!isError && viewMode === 'month' && (
        <MonthView
          currentDate={calendarDate}
          appointments={appointments}
          onSelectAppointment={setSelectedAppointmentId}
        />
      )}

      {!isError && viewMode === 'week' && (
        <WeekView
          currentDate={calendarDate}
          appointments={appointments}
          onSelectAppointment={setSelectedAppointmentId}
        />
      )}

      {!isError && viewMode === 'day' && (
        <DayView
          currentDate={calendarDate}
          appointments={appointments}
          onSelectAppointment={setSelectedAppointmentId}
        />
      )}

      {/* List view */}
      {viewMode === 'list' && (
        <>
          <Card>
            {/* Header */}
            <div className="grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-2 border-b text-xs font-medium text-muted-foreground uppercase tracking-wide">
              <span>Customer</span>
              <span>Service</span>
              <span>Date &amp; Time</span>
              <span className="min-w-[120px] text-right">Status</span>
              <span className="min-w-[80px] text-right">Actions</span>
            </div>

            <CardContent className="p-0">
              {isLoading && (
                <div>
                  {Array.from({ length: 6 }).map((_, i) => (
                    <SkeletonRow key={i} />
                  ))}
                </div>
              )}

              {!isLoading && !isError && appointments.length === 0 && (
                <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
                  <CalendarDays className="h-8 w-8 opacity-40" />
                  <p className="text-sm">No appointments found.</p>
                </div>
              )}

              {!isLoading &&
                !isError &&
                appointments.map((appt) => (
                  <button
                    key={appt.id}
                    onClick={() => setSelectedAppointmentId(appt.id)}
                    className={cn(
                      'w-full grid grid-cols-[1fr_1fr_1fr_auto_auto] gap-4 px-4 py-3 items-center text-left',
                      'border-b last:border-b-0 hover:bg-muted/50 transition-colors cursor-pointer'
                    )}
                    aria-label={`View appointment: ${appt.customer_name}`}
                  >
                    {/* Customer */}
                    <div className="min-w-0">
                      <p className="font-medium text-sm truncate">{appt.customer_name}</p>
                      <p className="text-xs text-muted-foreground truncate">{appt.customer_phone}</p>
                    </div>

                    {/* Service */}
                    <div className="min-w-0">
                      <p className="text-sm text-muted-foreground truncate">
                        {appt.service_type ?? '—'}
                      </p>
                    </div>

                    {/* Date & Time */}
                    <div className="min-w-0">
                      <p className="text-sm text-muted-foreground truncate">
                        {format(parseISO(appt.start_time), 'MMM d, yyyy HH:mm')}
                      </p>
                    </div>

                    {/* Status badge */}
                    <div className="min-w-[120px] flex justify-end">
                      <AppointmentStatusBadge status={appt.status} />
                    </div>

                    {/* Actions placeholder — click row to open modal */}
                    <div className="min-w-[80px] flex justify-end">
                      <span className="text-xs text-muted-foreground">View</span>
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
        </>
      )}

      {/* Appointment detail modal */}
      {selectedAppointmentId && (
        <AppointmentDetailModal
          appointmentId={selectedAppointmentId}
          onClose={() => setSelectedAppointmentId(null)}
        />
      )}
    </div>
  )
}
