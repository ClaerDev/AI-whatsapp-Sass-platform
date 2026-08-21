'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useRouter } from 'next/navigation'
import { format, parseISO } from 'date-fns'
import { X, ExternalLink, XCircle, Save, AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { AppointmentStatusBadge } from '@/components/appointments/AppointmentStatusBadge'
import { useAppointment, useUpdateAppointment, useCancelAppointment } from '@/hooks/useAppointments'
import type { AppointmentStatus, AppointmentUpdate } from '@/types/appointments'
import { cn } from '@/lib/utils'

interface AppointmentDetailModalProps {
  appointmentId: string
  onClose: () => void
}

const APPOINTMENT_STATUSES: { value: AppointmentStatus; label: string }[] = [
  { value: 'pending', label: 'Pending' },
  { value: 'confirmed', label: 'Confirmed' },
  { value: 'completed', label: 'Completed' },
  { value: 'canceled', label: 'Canceled' },
  { value: 'rescheduled', label: 'Rescheduled' },
]

/** Convert ISO 8601 string to datetime-local input value (YYYY-MM-DDTHH:mm) */
function toDatetimeLocal(iso: string): string {
  if (!iso) return ''
  try {
    return format(parseISO(iso), "yyyy-MM-dd'T'HH:mm")
  } catch {
    return ''
  }
}

/** Convert datetime-local value back to ISO string */
function fromDatetimeLocal(value: string): string {
  if (!value) return ''
  try {
    return new Date(value).toISOString()
  } catch {
    return ''
  }
}

function SkeletonField() {
  return <div className="h-9 rounded-md bg-muted animate-pulse" />
}

export function AppointmentDetailModal({ appointmentId, onClose }: AppointmentDetailModalProps) {
  const router = useRouter()
  const panelRef = useRef<HTMLDivElement>(null)

  const { data: appointment, isLoading, isError } = useAppointment(appointmentId)
  const {
    mutate: updateAppointment,
    isPending: isUpdating,
    isSuccess: isUpdated,
    reset: resetUpdate,
  } = useUpdateAppointment()
  const { mutate: cancelAppointment, isPending: isCanceling } = useCancelAppointment()

  // Form state — initialised from fetched appointment
  const [customerName, setCustomerName] = useState('')
  const [customerEmail, setCustomerEmail] = useState('')
  const [serviceType, setServiceType] = useState('')
  const [status, setStatus] = useState<AppointmentStatus>('pending')
  const [startTime, setStartTime] = useState('')
  const [endTime, setEndTime] = useState('')
  const [notes, setNotes] = useState('')

  // Confirm cancel dialog
  const [showCancelConfirm, setShowCancelConfirm] = useState(false)

  // Populate form when appointment is loaded
  useEffect(() => {
    if (appointment) {
      setCustomerName(appointment.customer_name ?? '')
      setCustomerEmail(appointment.customer_email ?? '')
      setServiceType(appointment.service_type ?? '')
      setStatus(appointment.status)
      setStartTime(toDatetimeLocal(appointment.start_time))
      setEndTime(toDatetimeLocal(appointment.end_time))
      setNotes(appointment.notes ?? '')
      resetUpdate()
    }
  }, [appointment, resetUpdate])

  // Close on Escape key
  useEffect(() => {
    function handleKeyDown(e: KeyboardEvent) {
      if (e.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  // Focus trap: move focus into panel on open
  useEffect(() => {
    panelRef.current?.focus()
  }, [])

  function handleSave(e: FormEvent) {
    e.preventDefault()
    if (!appointment) return

    const data: AppointmentUpdate = {
      customer_name: customerName.trim() || undefined,
      customer_email: customerEmail.trim() || undefined,
      service_type: serviceType.trim() || undefined,
      status,
      start_time: startTime ? fromDatetimeLocal(startTime) : undefined,
      end_time: endTime ? fromDatetimeLocal(endTime) : undefined,
      notes: notes.trim() || undefined,
    }
    updateAppointment({ appointmentId: appointment.id, data })
  }

  function handleCancel() {
    if (!appointment) return
    cancelAppointment(appointment.id, {
      onSuccess: () => {
        onClose()
      },
    })
  }

  function handleBackdropClick(e: React.MouseEvent<HTMLDivElement>) {
    if (e.target === e.currentTarget) onClose()
  }

  const isBusy = isUpdating || isCanceling

  return (
    // Backdrop
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-sm"
      onClick={handleBackdropClick}
      aria-modal="true"
      role="dialog"
      aria-label="Appointment details"
    >
      {/* Slide-over panel */}
      <div
        ref={panelRef}
        tabIndex={-1}
        className={cn(
          'relative flex flex-col h-full w-full max-w-lg bg-background shadow-2xl',
          'outline-none overflow-y-auto'
        )}
      >
        {/* Panel header */}
        <div className="flex items-center justify-between px-6 py-4 border-b sticky top-0 bg-background z-10">
          <div className="flex items-center gap-3">
            <h2 className="text-lg font-semibold">Appointment Details</h2>
            {appointment && !isLoading && (
              <AppointmentStatusBadge status={appointment.status} />
            )}
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label="Close appointment details"
          >
            <X className="h-4 w-4" />
          </Button>
        </div>

        {/* Panel body */}
        <div className="flex-1 px-6 py-5 space-y-6">
          {isLoading && (
            <div className="space-y-4">
              <div className="h-4 w-28 rounded bg-muted animate-pulse" />
              <SkeletonField />
              <SkeletonField />
              <SkeletonField />
              <SkeletonField />
              <SkeletonField />
              <div className="h-24 rounded-md bg-muted animate-pulse" />
            </div>
          )}

          {isError && (
            <div className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
              <AlertTriangle className="h-8 w-8 opacity-40" />
              <p className="text-sm">Failed to load appointment information.</p>
            </div>
          )}

          {!isLoading && !isError && appointment && (
            <>
              {/* Read-only metadata */}
              <div className="text-sm text-muted-foreground space-y-1">
                <p>
                  <span className="font-medium text-foreground">Phone:</span>{' '}
                  {appointment.customer_phone}
                </p>
                <p>
                  <span className="font-medium text-foreground">Start:</span>{' '}
                  {format(parseISO(appointment.start_time), 'MMM d, yyyy HH:mm')}
                </p>
                <p>
                  <span className="font-medium text-foreground">End:</span>{' '}
                  {format(parseISO(appointment.end_time), 'MMM d, yyyy HH:mm')}
                </p>
                <p>
                  <span className="font-medium text-foreground">Created:</span>{' '}
                  {format(parseISO(appointment.created_at), 'MMM d, yyyy HH:mm')}
                </p>
                <p>
                  <span className="font-medium text-foreground">Last updated:</span>{' '}
                  {format(parseISO(appointment.updated_at), 'MMM d, yyyy HH:mm')}
                </p>
              </div>

              {/* Links to related records */}
              {(appointment.conversation_id || appointment.lead_id) && (
                <div className="flex flex-wrap gap-2">
                  {appointment.conversation_id && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() =>
                        router.push(`/dashboard/conversations/${appointment.conversation_id}`)
                      }
                      className="gap-1.5"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      View Related Conversation
                    </Button>
                  )}
                  {appointment.lead_id && (
                    <Button
                      variant="outline"
                      size="sm"
                      onClick={() =>
                        router.push(`/dashboard/leads?leadId=${appointment.lead_id}`)
                      }
                      className="gap-1.5"
                    >
                      <ExternalLink className="h-3.5 w-3.5" />
                      View Related Lead
                    </Button>
                  )}
                </div>
              )}

              {/* Edit form */}
              <form onSubmit={handleSave} className="space-y-4" aria-label="Edit appointment">
                <div className="space-y-1.5">
                  <Label htmlFor="appt-name">Customer Name</Label>
                  <Input
                    id="appt-name"
                    value={customerName}
                    onChange={(e) => setCustomerName(e.target.value)}
                    placeholder="Enter customer name"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-email">Email</Label>
                  <Input
                    id="appt-email"
                    type="email"
                    value={customerEmail}
                    onChange={(e) => setCustomerEmail(e.target.value)}
                    placeholder="customer@example.com"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-service">Service Type</Label>
                  <Input
                    id="appt-service"
                    value={serviceType}
                    onChange={(e) => setServiceType(e.target.value)}
                    placeholder="e.g. Consultation, Haircut, Follow-up"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-status">Status</Label>
                  <select
                    id="appt-status"
                    value={status}
                    onChange={(e) => setStatus(e.target.value as AppointmentStatus)}
                    disabled={isBusy}
                    className={cn(
                      'w-full h-9 rounded-md border border-input bg-background px-3 py-1 text-sm',
                      'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
                      'disabled:cursor-not-allowed disabled:opacity-50'
                    )}
                  >
                    {APPOINTMENT_STATUSES.map((s) => (
                      <option key={s.value} value={s.value}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-start">Start Time</Label>
                  <Input
                    id="appt-start"
                    type="datetime-local"
                    value={startTime}
                    onChange={(e) => setStartTime(e.target.value)}
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-end">End Time</Label>
                  <Input
                    id="appt-end"
                    type="datetime-local"
                    value={endTime}
                    onChange={(e) => setEndTime(e.target.value)}
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="appt-notes">Notes</Label>
                  <textarea
                    id="appt-notes"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Add any notes about this appointment…"
                    rows={4}
                    disabled={isBusy}
                    className={cn(
                      'w-full resize-none rounded-md border border-input bg-background px-3 py-2 text-sm',
                      'placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
                      'disabled:cursor-not-allowed disabled:opacity-50'
                    )}
                  />
                </div>

                {/* Save feedback */}
                {isUpdated && (
                  <p className="text-sm text-emerald-600 font-medium" role="status">
                    Changes saved successfully.
                  </p>
                )}

                <Button type="submit" disabled={isBusy} className="w-full gap-1.5">
                  <Save className="h-4 w-4" />
                  {isUpdating ? 'Saving…' : 'Save Changes'}
                </Button>
              </form>

              {/* Cancel appointment section */}
              <div className="pt-2 border-t">
                {!showCancelConfirm ? (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setShowCancelConfirm(true)}
                    disabled={isBusy || appointment.status === 'canceled'}
                    className="gap-1.5"
                  >
                    <XCircle className="h-4 w-4" />
                    Cancel Appointment
                  </Button>
                ) : (
                  <div className="space-y-2">
                    <p className="text-sm text-destructive font-medium">
                      Are you sure you want to cancel this appointment? This cannot be undone.
                    </p>
                    <div className="flex gap-2">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={handleCancel}
                        disabled={isBusy}
                      >
                        {isCanceling ? 'Canceling…' : 'Yes, Cancel'}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setShowCancelConfirm(false)}
                        disabled={isBusy}
                      >
                        Keep Appointment
                      </Button>
                    </div>
                  </div>
                )}
              </div>
            </>
          )}
        </div>
      </div>
    </div>
  )
}
