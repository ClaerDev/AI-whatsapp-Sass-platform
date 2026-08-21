'use client'

import { useEffect, useRef } from 'react'
import { useRouter } from 'next/navigation'
import { formatDistanceToNow } from 'date-fns'
import { ArrowLeft, UserCheck, CheckCircle, AlertTriangle, RefreshCw } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { ConversationStatusBadge } from '@/components/conversations/ConversationStatusBadge'
import { MessageBubble } from '@/components/conversations/MessageBubble'
import { HumanResponseForm } from '@/components/conversations/HumanResponseForm'
import {
  useConversation,
  useConversationMessages,
  useUpdateConversationStatus,
} from '@/hooks/useConversations'
import type { ConversationStatus } from '@/types/conversations'
import { cn } from '@/lib/utils'

interface ConversationDetailViewProps {
  conversationId: string
}

function SkeletonBubble({ align }: { align: 'left' | 'right' }) {
  return (
    <div className={cn('flex flex-col gap-1 max-w-[60%] animate-pulse', align === 'right' ? 'self-end items-end' : 'self-start items-start')}>
      <div className="h-3 w-16 rounded bg-muted" />
      <div className={cn('h-10 w-48 rounded-2xl', align === 'right' ? 'bg-blue-200' : 'bg-muted')} />
    </div>
  )
}

export function ConversationDetailView({ conversationId }: ConversationDetailViewProps) {
  const router = useRouter()
  const messagesEndRef = useRef<HTMLDivElement>(null)

  const {
    data: conversation,
    isLoading: convLoading,
    isError: convError,
  } = useConversation(conversationId)

  const {
    data: messagesData,
    isLoading: messagesLoading,
    isError: messagesError,
  } = useConversationMessages(conversationId)

  const { mutate: updateStatus, isPending: isStatusPending } = useUpdateConversationStatus()

  const messages = messagesData?.items ?? []

  // Auto-scroll to latest message whenever messages update
  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages.length])

  function handleStatusChange(status: ConversationStatus) {
    updateStatus({ conversationId, status })
  }

  const status = conversation?.status

  // Show response form when human interaction is needed or resolved (for follow-up)
  const showResponseForm = status === 'waiting_for_human' || status === 'resolved' || status === 'active'

  return (
    <div className="flex flex-col h-full gap-4">
      {/* Header */}
      <div className="flex items-start justify-between gap-4 flex-wrap">
        <div className="flex items-center gap-3">
          <Button
            variant="ghost"
            size="icon"
            onClick={() => router.push('/dashboard/conversations')}
            aria-label="Back to conversations"
          >
            <ArrowLeft className="h-4 w-4" />
          </Button>

          {convLoading ? (
            <div className="space-y-1.5 animate-pulse">
              <div className="h-5 w-36 rounded bg-muted" />
              <div className="h-3 w-24 rounded bg-muted" />
            </div>
          ) : convError ? (
            <p className="text-sm text-destructive">Failed to load conversation.</p>
          ) : conversation ? (
            <div>
              <div className="flex items-center gap-2">
                <h1 className="text-xl font-bold">
                  {conversation.customer_name ?? 'Unknown Customer'}
                </h1>
                <ConversationStatusBadge status={conversation.status} />
              </div>
              <p className="text-sm text-muted-foreground">
                {conversation.customer_phone_number}
                {conversation.last_message_at && (
                  <>
                    {' '}
                    &bull; Last message{' '}
                    {formatDistanceToNow(new Date(conversation.last_message_at), {
                      addSuffix: true,
                    })}
                  </>
                )}
              </p>
            </div>
          ) : null}
        </div>

        {/* Status action controls */}
        {conversation && (
          <div className="flex items-center gap-2 flex-wrap">
            {(status === 'active' || status === 'waiting_for_human') && (
              <Button
                variant="outline"
                size="sm"
                disabled={isStatusPending}
                onClick={() => handleStatusChange('resolved')}
              >
                <CheckCircle className="mr-1.5 h-4 w-4" />
                Mark Resolved
              </Button>
            )}
            {status === 'active' && (
              <Button
                variant="outline"
                size="sm"
                disabled={isStatusPending}
                onClick={() => handleStatusChange('waiting_for_human')}
              >
                <UserCheck className="mr-1.5 h-4 w-4" />
                Escalate to Human
              </Button>
            )}
            {status === 'resolved' && (
              <Button
                variant="outline"
                size="sm"
                disabled={isStatusPending}
                onClick={() => handleStatusChange('active')}
              >
                <RefreshCw className="mr-1.5 h-4 w-4" />
                Reopen
              </Button>
            )}
            {status === 'archived' && (
              <Button
                variant="outline"
                size="sm"
                disabled={isStatusPending}
                onClick={() => handleStatusChange('active')}
              >
                <RefreshCw className="mr-1.5 h-4 w-4" />
                Unarchive
              </Button>
            )}
          </div>
        )}
      </div>

      {/* Message thread */}
      <Card className="flex-1 min-h-0 flex flex-col">
        <CardContent className="flex-1 overflow-y-auto p-4">
          <div className="flex flex-col gap-4">
            {messagesLoading && (
              <>
                <SkeletonBubble align="left" />
                <SkeletonBubble align="right" />
                <SkeletonBubble align="left" />
                <SkeletonBubble align="right" />
              </>
            )}

            {messagesError && (
              <div className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
                <AlertTriangle className="h-8 w-8 opacity-40" />
                <p className="text-sm">Failed to load messages.</p>
              </div>
            )}

            {!messagesLoading && !messagesError && messages.length === 0 && (
              <div className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
                <p className="text-sm">No messages yet.</p>
              </div>
            )}

            {!messagesLoading &&
              !messagesError &&
              messages.map((message) => (
                <MessageBubble key={message.id} message={message} />
              ))}

            {/* Scroll anchor */}
            <div ref={messagesEndRef} />
          </div>
        </CardContent>

        {/* Human response form */}
        {showResponseForm && (
          <div className="px-4 pb-4">
            <HumanResponseForm
              conversationId={conversationId}
              disabled={convLoading || !conversation}
            />
          </div>
        )}
      </Card>
    </div>
  )
}
