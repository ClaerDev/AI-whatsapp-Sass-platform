'use client'

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useRouter } from 'next/navigation'
import { format } from 'date-fns'
import { X, ExternalLink, Trash2, Save, AlertTriangle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { LeadStatusBadge } from '@/components/leads/LeadStatusBadge'
import { useLead, useUpdateLead, useDeleteLead } from '@/hooks/useLeads'
import type { LeadQualificationStatus, LeadUpdate } from '@/types/leads'
import { cn } from '@/lib/utils'

interface LeadDetailModalProps {
  leadId: string
  onClose: () => void
}

const QUALIFICATION_STATUSES: { value: LeadQualificationStatus; label: string }[] = [
  { value: 'new', label: 'New' },
  { value: 'contacted', label: 'Contacted' },
  { value: 'qualified', label: 'Qualified' },
  { value: 'unqualified', label: 'Unqualified' },
  { value: 'converted', label: 'Converted' },
]

function SkeletonField() {
  return <div className="h-9 rounded-md bg-muted animate-pulse" />
}

export function LeadDetailModal({ leadId, onClose }: LeadDetailModalProps) {
  const router = useRouter()
  const panelRef = useRef<HTMLDivElement>(null)

  const { data: lead, isLoading, isError } = useLead(leadId)
  const { mutate: updateLead, isPending: isUpdating, isSuccess: isUpdated, reset: resetUpdate } = useUpdateLead()
  const { mutate: deleteLead, isPending: isDeleting } = useDeleteLead()

  // Form state — initialised from fetched lead
  const [customerName, setCustomerName] = useState('')
  const [customerEmail, setCustomerEmail] = useState('')
  const [serviceInterest, setServiceInterest] = useState('')
  const [qualificationStatus, setQualificationStatus] = useState<LeadQualificationStatus>('new')
  const [notes, setNotes] = useState('')

  // Confirm delete dialog
  const [showDeleteConfirm, setShowDeleteConfirm] = useState(false)

  // Populate form when lead is loaded
  useEffect(() => {
    if (lead) {
      setCustomerName(lead.customer_name ?? '')
      setCustomerEmail(lead.customer_email ?? '')
      setServiceInterest(lead.service_interest ?? '')
      setQualificationStatus(lead.qualification_status)
      setNotes(lead.notes ?? '')
      resetUpdate()
    }
  }, [lead, resetUpdate])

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
    if (!lead) return

    const data: LeadUpdate = {
      customer_name: customerName.trim() || undefined,
      customer_email: customerEmail.trim() || undefined,
      service_interest: serviceInterest.trim() || undefined,
      qualification_status: qualificationStatus,
      notes: notes.trim() || undefined,
    }
    updateLead({ leadId: lead.id, data })
  }

  function handleDelete() {
    if (!lead) return
    deleteLead(lead.id, {
      onSuccess: () => {
        onClose()
      },
    })
  }

  function handleBackdropClick(e: React.MouseEvent<HTMLDivElement>) {
    // Only close when clicking directly on the backdrop, not the panel
    if (e.target === e.currentTarget) onClose()
  }

  const isBusy = isUpdating || isDeleting

  return (
    // Backdrop
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/40 backdrop-blur-sm"
      onClick={handleBackdropClick}
      aria-modal="true"
      role="dialog"
      aria-label="Lead details"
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
            <h2 className="text-lg font-semibold">Lead Details</h2>
            {lead && !isLoading && (
              <LeadStatusBadge status={lead.qualification_status} />
            )}
          </div>
          <Button
            variant="ghost"
            size="icon"
            onClick={onClose}
            aria-label="Close lead details"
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
              <div className="h-24 rounded-md bg-muted animate-pulse" />
            </div>
          )}

          {isError && (
            <div className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
              <AlertTriangle className="h-8 w-8 opacity-40" />
              <p className="text-sm">Failed to load lead information.</p>
            </div>
          )}

          {!isLoading && !isError && lead && (
            <>
              {/* Read-only metadata */}
              <div className="text-sm text-muted-foreground space-y-1">
                <p>
                  <span className="font-medium text-foreground">Phone:</span>{' '}
                  {lead.customer_phone}
                </p>
                <p>
                  <span className="font-medium text-foreground">Created:</span>{' '}
                  {format(new Date(lead.created_at), 'MMM d, yyyy HH:mm')}
                </p>
                <p>
                  <span className="font-medium text-foreground">Last updated:</span>{' '}
                  {format(new Date(lead.updated_at), 'MMM d, yyyy HH:mm')}
                </p>
              </div>

              {/* Link to conversation */}
              {lead.conversation_id && (
                <div>
                  <Button
                    variant="outline"
                    size="sm"
                    onClick={() =>
                      router.push(`/dashboard/conversations/${lead.conversation_id}`)
                    }
                    className="gap-1.5"
                  >
                    <ExternalLink className="h-3.5 w-3.5" />
                    View Related Conversation
                  </Button>
                </div>
              )}

              {/* Edit form */}
              <form onSubmit={handleSave} className="space-y-4" aria-label="Edit lead">
                <div className="space-y-1.5">
                  <Label htmlFor="lead-name">Customer Name</Label>
                  <Input
                    id="lead-name"
                    value={customerName}
                    onChange={(e) => setCustomerName(e.target.value)}
                    placeholder="Enter customer name"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="lead-email">Email</Label>
                  <Input
                    id="lead-email"
                    type="email"
                    value={customerEmail}
                    onChange={(e) => setCustomerEmail(e.target.value)}
                    placeholder="customer@example.com"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="lead-service">Service Interest</Label>
                  <Input
                    id="lead-service"
                    value={serviceInterest}
                    onChange={(e) => setServiceInterest(e.target.value)}
                    placeholder="e.g. Consultation, Haircut, Legal advice"
                    disabled={isBusy}
                  />
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="lead-status">Qualification Status</Label>
                  <select
                    id="lead-status"
                    value={qualificationStatus}
                    onChange={(e) =>
                      setQualificationStatus(e.target.value as LeadQualificationStatus)
                    }
                    disabled={isBusy}
                    className={cn(
                      'w-full h-9 rounded-md border border-input bg-background px-3 py-1 text-sm',
                      'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
                      'disabled:cursor-not-allowed disabled:opacity-50'
                    )}
                  >
                    {QUALIFICATION_STATUSES.map((s) => (
                      <option key={s.value} value={s.value}>
                        {s.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1.5">
                  <Label htmlFor="lead-notes">Notes</Label>
                  <textarea
                    id="lead-notes"
                    value={notes}
                    onChange={(e) => setNotes(e.target.value)}
                    placeholder="Add any notes about this lead…"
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

              {/* Delete section */}
              <div className="pt-2 border-t">
                {!showDeleteConfirm ? (
                  <Button
                    variant="destructive"
                    size="sm"
                    onClick={() => setShowDeleteConfirm(true)}
                    disabled={isBusy}
                    className="gap-1.5"
                  >
                    <Trash2 className="h-4 w-4" />
                    Delete Lead
                  </Button>
                ) : (
                  <div className="space-y-2">
                    <p className="text-sm text-destructive font-medium">
                      Are you sure you want to delete this lead? This cannot be undone.
                    </p>
                    <div className="flex gap-2">
                      <Button
                        variant="destructive"
                        size="sm"
                        onClick={handleDelete}
                        disabled={isBusy}
                      >
                        {isDeleting ? 'Deleting…' : 'Yes, Delete'}
                      </Button>
                      <Button
                        variant="outline"
                        size="sm"
                        onClick={() => setShowDeleteConfirm(false)}
                        disabled={isBusy}
                      >
                        Cancel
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
