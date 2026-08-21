'use client'

/**
 * JobStatusBadge — displays the current status of a background job.
 *
 * Accepts both ARQ job status strings (`queued`, `in_progress`, `complete`,
 * `failed`, `not_found`) and document processing status strings (`pending`,
 * `processing`, `completed`), normalising them to a consistent display.
 *
 * Requirements: 19.6
 */

import { CheckCircle2, Clock, Loader2, XCircle } from 'lucide-react'
import { Badge } from '@/components/ui/badge'

interface JobStatusBadgeProps {
  /** Job or document processing status string. */
  status: string
  className?: string
}

interface StatusConfig {
  label: string
  variant: 'default' | 'secondary' | 'destructive' | 'outline' | 'success' | 'warning' | 'info'
  icon: React.ElementType
  spin?: boolean
}

const STATUS_CONFIG: Record<string, StatusConfig> = {
  pending: {
    label: 'Pending',
    variant: 'warning',
    icon: Clock,
  },
  queued: {
    label: 'Queued',
    variant: 'warning',
    icon: Clock,
  },
  processing: {
    label: 'Processing',
    variant: 'info',
    icon: Loader2,
    spin: true,
  },
  in_progress: {
    label: 'Processing',
    variant: 'info',
    icon: Loader2,
    spin: true,
  },
  complete: {
    label: 'Ready',
    variant: 'success',
    icon: CheckCircle2,
  },
  completed: {
    label: 'Ready',
    variant: 'success',
    icon: CheckCircle2,
  },
  failed: {
    label: 'Failed',
    variant: 'destructive',
    icon: XCircle,
  },
  not_found: {
    label: 'Unknown',
    variant: 'outline',
    icon: Clock,
  },
}

const FALLBACK_CONFIG: StatusConfig = {
  label: 'Unknown',
  variant: 'outline',
  icon: Clock,
}

export function JobStatusBadge({ status, className }: JobStatusBadgeProps) {
  const config = STATUS_CONFIG[status] ?? FALLBACK_CONFIG
  const Icon = config.icon

  return (
    <Badge variant={config.variant} className={`gap-1 text-xs ${className ?? ''}`}>
      <Icon
        className={`h-3 w-3 ${config.spin ? 'animate-spin' : ''}`}
        aria-hidden="true"
      />
      {config.label}
    </Badge>
  )
}
