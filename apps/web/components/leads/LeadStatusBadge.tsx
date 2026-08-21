'use client'

import { Badge, type BadgeProps } from '@/components/ui/badge'
import type { LeadQualificationStatus } from '@/types/leads'

interface LeadStatusBadgeProps {
  status: LeadQualificationStatus
  className?: string
}

const STATUS_CONFIG: Record<
  LeadQualificationStatus,
  { label: string; variant: BadgeProps['variant'] }
> = {
  new: { label: 'New', variant: 'muted' },
  contacted: { label: 'Contacted', variant: 'info' },
  qualified: { label: 'Qualified', variant: 'success' },
  unqualified: { label: 'Unqualified', variant: 'warning' },
  converted: { label: 'Converted', variant: 'default' },
}

export function LeadStatusBadge({ status, className }: LeadStatusBadgeProps) {
  const config = STATUS_CONFIG[status] ?? { label: status, variant: 'outline' as const }
  return (
    <Badge variant={config.variant} className={className}>
      {config.label}
    </Badge>
  )
}
