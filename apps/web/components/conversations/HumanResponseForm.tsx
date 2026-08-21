'use client'

import { useState, useRef, type FormEvent } from 'react'
import { Send } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useSendMessage } from '@/hooks/useConversations'
import { cn } from '@/lib/utils'

interface HumanResponseFormProps {
  conversationId: string
  disabled?: boolean
}

export function HumanResponseForm({ conversationId, disabled = false }: HumanResponseFormProps) {
  const [content, setContent] = useState('')
  const textareaRef = useRef<HTMLTextAreaElement>(null)
  const { mutate: sendMessage, isPending } = useSendMessage()

  function handleSubmit(e: FormEvent) {
    e.preventDefault()
    const trimmed = content.trim()
    if (!trimmed || isPending) return

    sendMessage(
      { conversationId, content: trimmed },
      {
        onSuccess: () => {
          setContent('')
          textareaRef.current?.focus()
        },
      }
    )
  }

  function handleKeyDown(e: React.KeyboardEvent<HTMLTextAreaElement>) {
    // Send on Ctrl+Enter or Cmd+Enter
    if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
      handleSubmit(e as unknown as FormEvent)
    }
  }

  return (
    <form
      onSubmit={handleSubmit}
      className="flex flex-col gap-2 border-t pt-4"
      aria-label="Send a message"
    >
      <div className="relative">
        <textarea
          ref={textareaRef}
          value={content}
          onChange={(e) => setContent(e.target.value)}
          onKeyDown={handleKeyDown}
          placeholder="Type your reply… (Ctrl+Enter to send)"
          disabled={disabled || isPending}
          rows={3}
          className={cn(
            'w-full resize-none rounded-lg border border-input bg-background px-3 py-2 text-sm',
            'placeholder:text-muted-foreground focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
            'disabled:cursor-not-allowed disabled:opacity-50'
          )}
        />
      </div>
      <div className="flex justify-end">
        <Button
          type="submit"
          size="sm"
          disabled={!content.trim() || disabled || isPending}
        >
          <Send className="mr-1.5" />
          {isPending ? 'Sending…' : 'Send'}
        </Button>
      </div>
    </form>
  )
}
