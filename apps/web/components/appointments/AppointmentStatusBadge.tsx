'use client'

import { Badge, type BadgeProps } from '@/components/ui/badge'
import type { AppointmentStatus } from '@/types/appointments'

interface AppointmentStatusBadgeProps {
  status: AppointmentStatus
  className?: string
}

const STATUS_CONFIG: Record<
  AppointmentStatus,
  { label: string; variant: BadgeProps['variant'] }
> = {
  pending: { label: 'Pending', variant: 'warning' },
  confirmed: { label: 'Confirmed', variant: 'info' },
  completed: { label: 'Completed', variant: 'success' },
  canceled: { label: 'Canceled', variant: 'destructive' },
  rescheduled: { label: 'Rescheduled', variant: 'muted' },
}

export function AppointmentStatusBadge({ status, className }: AppointmentStatusBadgeProps) {
  const config = STATUS_CONFIG[status] ?? { label: status, variant: 'outline' as const }
  return (
    <Badge variant={config.variant} className={className}>
      {config.label}
    </Badge>
  )
}
