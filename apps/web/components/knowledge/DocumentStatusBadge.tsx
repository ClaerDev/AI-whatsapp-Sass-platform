'use client'

import { Badge, type BadgeProps } from '@/components/ui/badge'
import type { DocumentProcessingStatus } from '@/types/knowledge'

interface DocumentStatusBadgeProps {
  status: DocumentProcessingStatus
  className?: string
}

const STATUS_CONFIG: Record<
  DocumentProcessingStatus,
  { label: string; variant: BadgeProps['variant'] }
> = {
  pending: { label: 'Pending', variant: 'warning' },
  processing: { label: 'Processing', variant: 'info' },
  completed: { label: 'Ready', variant: 'success' },
  failed: { label: 'Failed', variant: 'destructive' },
}

export function DocumentStatusBadge({ status, className }: DocumentStatusBadgeProps) {
  const config = STATUS_CONFIG[status] ?? { label: status, variant: 'outline' as const }
  return (
    <Badge variant={config.variant} className={className}>
      {config.label}
    </Badge>
  )
}
