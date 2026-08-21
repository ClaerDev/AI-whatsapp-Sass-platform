'use client'

import { Badge, type BadgeProps } from '@/components/ui/badge'
import type { ConversationStatus } from '@/types/conversations'

interface ConversationStatusBadgeProps {
  status: ConversationStatus
  className?: string
}

const STATUS_CONFIG: Record<
  ConversationStatus,
  { label: string; variant: BadgeProps['variant'] }
> = {
  active: { label: 'Active', variant: 'success' },
  waiting_for_human: { label: 'Waiting for Human', variant: 'warning' },
  resolved: { label: 'Resolved', variant: 'info' },
  archived: { label: 'Archived', variant: 'muted' },
}

export function ConversationStatusBadge({ status, className }: ConversationStatusBadgeProps) {
  const config = STATUS_CONFIG[status] ?? { label: status, variant: 'outline' as const }
  return (
    <Badge variant={config.variant} className={className}>
      {config.label}
    </Badge>
  )
}
