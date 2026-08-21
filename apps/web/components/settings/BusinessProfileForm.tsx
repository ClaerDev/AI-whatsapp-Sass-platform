'use client'

import { useState, useEffect } from 'react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Textarea } from '@/components/ui/textarea'
import { useBusiness, useUpdateBusiness } from '@/hooks/useBusiness'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Inline feedback banner
// ---------------------------------------------------------------------------

interface AlertBannerProps {
  variant: 'success' | 'error'
  message: string
}

function AlertBanner({ variant, message }: AlertBannerProps) {
  return (
    <div
      role="alert"
      className={cn(
        'rounded-md px-4 py-3 text-sm',
        variant === 'success' && 'bg-emerald-50 text-emerald-800 border border-emerald-200',
        variant === 'error' && 'bg-red-50 text-red-800 border border-red-200'
      )}
    >
      {message}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Component
// ---------------------------------------------------------------------------

export function BusinessProfileForm() {
  const { data: business, isLoading } = useBusiness()
  const { mutateAsync: updateBusiness, isPending } = useUpdateBusiness()

  const [name, setName] = useState('')
  const [greetingMessage, setGreetingMessage] = useState('')
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'error'; message: string } | null>(null)

  // Populate form when data loads
  useEffect(() => {
    if (business) {
      setName(business.name ?? '')
      setGreetingMessage(business.greeting_message ?? '')
    }
  }, [business])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFeedback(null)

    try {
      await updateBusiness({ name: name.trim(), greeting_message: greetingMessage })
      setFeedback({ variant: 'success', message: 'Business profile saved successfully.' })
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to save changes. Please try again.' })
    }
  }

  if (isLoading) {
    return (
      <div className="space-y-4 animate-pulse">
        {[...Array(3)].map((_, i) => (
          <div key={i} className="space-y-1.5">
            <div className="h-4 w-28 rounded bg-muted" />
            <div className="h-9 rounded bg-muted" />
          </div>
        ))}
      </div>
    )
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5" noValidate>
      {/* Business name */}
      <div className="space-y-1.5">
        <Label htmlFor="business-name">Business Name</Label>
        <Input
          id="business-name"
          type="text"
          value={name}
          onChange={(e) => setName(e.target.value)}
          placeholder="Acme Clinic"
          required
          aria-required="true"
          disabled={isPending}
        />
      </div>

      {/* WhatsApp phone (read-only) */}
      <div className="space-y-1.5">
        <Label htmlFor="whatsapp-phone">WhatsApp Phone Number</Label>
        <Input
          id="whatsapp-phone"
          type="tel"
          value={business?.whatsapp_phone_number ?? ''}
          readOnly
          disabled
          placeholder="Not connected"
          aria-readonly="true"
          aria-describedby="whatsapp-phone-hint"
        />
        <p id="whatsapp-phone-hint" className="text-xs text-muted-foreground">
          To change your WhatsApp number, go to the Integrations tab.
        </p>
      </div>

      {/* Greeting message */}
      <div className="space-y-1.5">
        <Label htmlFor="greeting-message">Greeting Message</Label>
        <Textarea
          id="greeting-message"
          value={greetingMessage}
          onChange={(e) => setGreetingMessage(e.target.value)}
          placeholder="Hi! I'm your AI assistant. How can I help you today?"
          rows={3}
          disabled={isPending}
          aria-describedby="greeting-message-hint"
        />
        <p id="greeting-message-hint" className="text-xs text-muted-foreground">
          This is the first message sent to new customers when they contact you.
        </p>
      </div>

      {/* Feedback */}
      {feedback && <AlertBanner variant={feedback.variant} message={feedback.message} />}

      <Button type="submit" disabled={isPending || !name.trim()}>
        {isPending ? 'Saving…' : 'Save Profile'}
      </Button>
    </form>
  )
}
