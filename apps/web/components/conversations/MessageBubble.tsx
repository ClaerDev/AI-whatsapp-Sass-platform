'use client'

import { format } from 'date-fns'
import { cn } from '@/lib/utils'
import type { Message, SenderType } from '@/types/conversations'

interface MessageBubbleProps {
  message: Message
}

const SENDER_LABEL: Record<SenderType, string> = {
  customer: 'Customer',
  ai: 'AI Assistant',
  human: 'Agent',
}

export function MessageBubble({ message }: MessageBubbleProps) {
  const isCustomer = message.sender_type === 'customer'
  const isAi = message.sender_type === 'ai'
  const isHuman = message.sender_type === 'human'

  return (
    <div
      className={cn(
        'flex flex-col gap-1 max-w-[75%]',
        isCustomer ? 'self-start items-start' : 'self-end items-end'
      )}
    >
      <span className="text-xs text-muted-foreground px-1">
        {SENDER_LABEL[message.sender_type]}
      </span>
      <div
        className={cn(
          'rounded-2xl px-4 py-2 text-sm leading-relaxed break-words',
          isCustomer && 'bg-muted text-foreground rounded-tl-sm',
          isAi && 'bg-blue-500 text-white rounded-tr-sm',
          isHuman && 'bg-emerald-500 text-white rounded-tr-sm'
        )}
      >
        {message.content}
      </div>
      <span className="text-xs text-muted-foreground px-1">
        {format(new Date(message.created_at), 'HH:mm, MMM d')}
      </span>
    </div>
  )
}
