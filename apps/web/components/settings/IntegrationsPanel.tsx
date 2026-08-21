'use client'

import { useState } from 'react'
import { CheckCircle, Phone, Calendar, AlertCircle } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Label } from '@/components/ui/label'
import { Badge } from '@/components/ui/badge'
import { Separator } from '@/components/ui/separator'
import { useBusiness, useUpdateBusiness, useConnectCalendar, useDisconnectCalendar } from '@/hooks/useBusiness'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Inline feedback banner
// ---------------------------------------------------------------------------

interface AlertBannerProps {
  variant: 'success' | 'error' | 'info'
  message: string
}

function AlertBanner({ variant, message }: AlertBannerProps) {
  return (
    <div
      role="alert"
      className={cn(
        'flex items-start gap-2 rounded-md px-4 py-3 text-sm',
        variant === 'success' && 'bg-emerald-50 text-emerald-800 border border-emerald-200',
        variant === 'error' && 'bg-red-50 text-red-800 border border-red-200',
        variant === 'info' && 'bg-blue-50 text-blue-800 border border-blue-200'
      )}
    >
      <AlertCircle className="h-4 w-4 mt-0.5 shrink-0" aria-hidden="true" />
      {message}
    </div>
  )
}

// ---------------------------------------------------------------------------
// WhatsApp section
// ---------------------------------------------------------------------------

function WhatsAppSection() {
  const { data: business } = useBusiness()
  const { mutateAsync: updateBusiness, isPending } = useUpdateBusiness()

  const [phoneInput, setPhoneInput] = useState('')
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'error' | 'info'; message: string } | null>(null)

  const isConnected = !!business?.whatsapp_phone_number

  async function handleSavePhone(e: React.FormEvent) {
    e.preventDefault()
    setFeedback(null)
    const trimmed = phoneInput.trim()
    if (!trimmed) return

    try {
      await updateBusiness({ whatsapp_phone_number: trimmed })
      setPhoneInput('')
      setFeedback({
        variant: 'info',
        message:
          'Phone number saved. Note: actual WhatsApp Business API connectivity requires Meta approval and webhook configuration.',
      })
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to save phone number. Please try again.' })
    }
  }

  return (
    <section aria-labelledby="whatsapp-heading">
      <div className="flex items-center gap-3 mb-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-emerald-100">
          <Phone className="h-5 w-5 text-emerald-700" aria-hidden="true" />
        </div>
        <div>
          <h3 id="whatsapp-heading" className="font-semibold text-sm">
            WhatsApp Business
          </h3>
          <p className="text-xs text-muted-foreground">
            Receive and send messages via WhatsApp Business API
          </p>
        </div>
        {isConnected && (
          <Badge variant="success" className="ml-auto">
            <CheckCircle className="h-3 w-3 mr-1" aria-hidden="true" />
            Connected
          </Badge>
        )}
      </div>

      {isConnected ? (
        <div className="rounded-md bg-muted/50 border px-4 py-3 space-y-2">
          <p className="text-sm">
            <span className="font-medium">Phone number: </span>
            <span className="font-mono">{business?.whatsapp_phone_number}</span>
          </p>
          <p className="text-xs text-muted-foreground">
            To change your WhatsApp number, enter a new one below. This requires your number to
            already be registered with the WhatsApp Business API through Meta.
          </p>
          <form onSubmit={handleSavePhone} className="flex gap-2 mt-2">
            <Label htmlFor="whatsapp-new-phone" className="sr-only">
              New WhatsApp phone number
            </Label>
            <Input
              id="whatsapp-new-phone"
              type="tel"
              value={phoneInput}
              onChange={(e) => setPhoneInput(e.target.value)}
              placeholder="+1 555 000 0000"
              className="flex-1"
              disabled={isPending}
              aria-label="New WhatsApp phone number"
            />
            <Button type="submit" variant="outline" size="sm" disabled={isPending || !phoneInput.trim()}>
              {isPending ? 'Saving…' : 'Update'}
            </Button>
          </form>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Enter your WhatsApp Business phone number below. Full API connectivity requires a
            Meta-approved WhatsApp Business account and webhook configuration.
          </p>
          <form onSubmit={handleSavePhone} className="space-y-3">
            <div className="space-y-1.5">
              <Label htmlFor="whatsapp-phone-input">WhatsApp Phone Number</Label>
              <Input
                id="whatsapp-phone-input"
                type="tel"
                value={phoneInput}
                onChange={(e) => setPhoneInput(e.target.value)}
                placeholder="+1 555 000 0000"
                disabled={isPending}
                aria-describedby="whatsapp-phone-note"
              />
              <p id="whatsapp-phone-note" className="text-xs text-muted-foreground">
                Include country code, e.g. +1 for US numbers.
              </p>
            </div>
            <Button type="submit" disabled={isPending || !phoneInput.trim()}>
              {isPending ? 'Saving…' : 'Save Phone Number'}
            </Button>
          </form>
        </div>
      )}

      {feedback && <div className="mt-3"><AlertBanner {...feedback} /></div>}
    </section>
  )
}

// ---------------------------------------------------------------------------
// Google Calendar section
// ---------------------------------------------------------------------------

function GoogleCalendarSection() {
  const { data: business } = useBusiness()
  const { mutateAsync: connectCalendar, isPending: isConnecting } = useConnectCalendar()
  const { mutateAsync: disconnectCalendar, isPending: isDisconnecting } = useDisconnectCalendar()
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'error' | 'info'; message: string } | null>(null)

  const isConnected =
    business?.calendar_provider === 'google' && !!business?.calendar_access_token

  async function handleConnect() {
    setFeedback(null)
    try {
      const { authorization_url } = await connectCalendar()
      // Redirect to Google OAuth
      window.location.href = authorization_url
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to initiate Google Calendar connection. Please try again.' })
    }
  }

  async function handleDisconnect() {
    setFeedback(null)
    try {
      await disconnectCalendar()
      setFeedback({ variant: 'success', message: 'Google Calendar disconnected successfully.' })
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to disconnect Google Calendar. Please try again.' })
    }
  }

  return (
    <section aria-labelledby="calendar-heading">
      <div className="flex items-center gap-3 mb-4">
        <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-blue-100">
          <Calendar className="h-5 w-5 text-blue-700" aria-hidden="true" />
        </div>
        <div>
          <h3 id="calendar-heading" className="font-semibold text-sm">
            Google Calendar
          </h3>
          <p className="text-xs text-muted-foreground">
            Sync appointments and availability with Google Calendar
          </p>
        </div>
        {isConnected && (
          <Badge variant="success" className="ml-auto">
            <CheckCircle className="h-3 w-3 mr-1" aria-hidden="true" />
            Connected
          </Badge>
        )}
      </div>

      {isConnected ? (
        <div className="rounded-md bg-muted/50 border px-4 py-3 space-y-3">
          <p className="text-sm text-muted-foreground">
            Google Calendar is connected. Your AI receptionist will check availability and create
            events in your calendar automatically.
          </p>
          {business?.calendar_token_expiry && (
            <p className="text-xs text-muted-foreground">
              Token expires:{' '}
              <span className="font-mono">
                {new Date(business.calendar_token_expiry).toLocaleDateString()}
              </span>
            </p>
          )}
          <Button
            variant="outline"
            size="sm"
            onClick={handleDisconnect}
            disabled={isDisconnecting}
            aria-label="Disconnect Google Calendar"
          >
            {isDisconnecting ? 'Disconnecting…' : 'Disconnect Google Calendar'}
          </Button>
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-sm text-muted-foreground">
            Connect your Google Calendar so the AI can check your availability and book appointments
            directly. You&apos;ll be redirected to Google to authorize access.
          </p>
          <Button
            onClick={handleConnect}
            disabled={isConnecting}
            aria-label="Connect Google Calendar"
          >
            {isConnecting ? 'Redirecting to Google…' : 'Connect Google Calendar'}
          </Button>
        </div>
      )}

      {feedback && <div className="mt-3"><AlertBanner {...feedback} /></div>}
    </section>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function IntegrationsPanel() {
  const { isLoading } = useBusiness()

  if (isLoading) {
    return (
      <div className="space-y-6 animate-pulse">
        {[...Array(2)].map((_, i) => (
          <div key={i} className="space-y-3">
            <div className="flex items-center gap-3">
              <div className="h-9 w-9 rounded-lg bg-muted" />
              <div className="space-y-1">
                <div className="h-4 w-32 rounded bg-muted" />
                <div className="h-3 w-48 rounded bg-muted" />
              </div>
            </div>
            <div className="h-20 rounded bg-muted" />
          </div>
        ))}
      </div>
    )
  }

  return (
    <div className="space-y-6">
      <WhatsAppSection />
      <Separator />
      <GoogleCalendarSection />
    </div>
  )
}
