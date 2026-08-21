'use client'

import { useState, useEffect } from 'react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Slider } from '@/components/ui/slider'
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from '@/components/ui/select'
import { useBusiness, useUpdateBusiness } from '@/hooks/useBusiness'
import type { AIConfiguration } from '@/types/business'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Types
// ---------------------------------------------------------------------------

type ResponseLength = 'short' | 'medium' | 'long'
type Formality = 'casual' | 'neutral' | 'formal'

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
// Defaults
// ---------------------------------------------------------------------------

const DEFAULT_CONFIG: Required<AIConfiguration> = {
  temperature: 0.7,
  response_length: 'medium',
  formality: 'neutral',
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function AIConfigForm() {
  const { data: business, isLoading } = useBusiness()
  const { mutateAsync: updateBusiness, isPending } = useUpdateBusiness()

  const [temperature, setTemperature] = useState<number>(DEFAULT_CONFIG.temperature)
  const [responseLength, setResponseLength] = useState<ResponseLength>(DEFAULT_CONFIG.response_length)
  const [formality, setFormality] = useState<Formality>(DEFAULT_CONFIG.formality)
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'error'; message: string } | null>(null)

  // Populate when data loads
  useEffect(() => {
    if (business?.ai_configuration) {
      const cfg = business.ai_configuration
      if (cfg.temperature !== undefined) setTemperature(cfg.temperature)
      if (cfg.response_length) setResponseLength(cfg.response_length as ResponseLength)
      if (cfg.formality) setFormality(cfg.formality as Formality)
    }
  }, [business])

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFeedback(null)
    try {
      await updateBusiness({
        ai_configuration: { temperature, response_length: responseLength, formality },
      })
      setFeedback({ variant: 'success', message: 'AI configuration saved successfully.' })
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to save configuration. Please try again.' })
    }
  }

  if (isLoading) {
    return (
      <div className="space-y-6 animate-pulse">
        {[...Array(3)].map((_, i) => (
          <div key={i} className="space-y-2">
            <div className="h-4 w-32 rounded bg-muted" />
            <div className="h-9 rounded bg-muted" />
          </div>
        ))}
      </div>
    )
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-6" noValidate>
      {/* Temperature */}
      <div className="space-y-3">
        <div className="flex items-center justify-between">
          <Label htmlFor="temperature-slider">
            Temperature
          </Label>
          <span
            className="text-sm font-mono text-muted-foreground tabular-nums"
            aria-live="polite"
            aria-atomic="true"
          >
            {temperature.toFixed(1)}
          </span>
        </div>
        <Slider
          id="temperature-slider"
          min={0}
          max={1}
          step={0.1}
          value={[temperature]}
          onValueChange={([val]) => setTemperature(val)}
          disabled={isPending}
          aria-label="AI temperature"
          aria-valuemin={0}
          aria-valuemax={1}
          aria-valuenow={temperature}
        />
        <p className="text-xs text-muted-foreground">
          Lower values produce more focused, deterministic responses. Higher values produce more varied and creative responses.
        </p>
      </div>

      {/* Response Length */}
      <div className="space-y-1.5">
        <Label htmlFor="response-length-trigger">Response Length</Label>
        <Select
          value={responseLength}
          onValueChange={(val) => setResponseLength(val as ResponseLength)}
          disabled={isPending}
        >
          <SelectTrigger id="response-length-trigger" aria-label="Select response length">
            <SelectValue placeholder="Select length" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="short">Short — brief, concise replies</SelectItem>
            <SelectItem value="medium">Medium — balanced detail</SelectItem>
            <SelectItem value="long">Long — thorough, detailed responses</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {/* Formality */}
      <div className="space-y-1.5">
        <Label htmlFor="formality-trigger">Formality</Label>
        <Select
          value={formality}
          onValueChange={(val) => setFormality(val as Formality)}
          disabled={isPending}
        >
          <SelectTrigger id="formality-trigger" aria-label="Select formality level">
            <SelectValue placeholder="Select formality" />
          </SelectTrigger>
          <SelectContent>
            <SelectItem value="casual">Casual — friendly and relaxed tone</SelectItem>
            <SelectItem value="neutral">Neutral — professional and balanced</SelectItem>
            <SelectItem value="formal">Formal — polite and business-oriented</SelectItem>
          </SelectContent>
        </Select>
      </div>

      {feedback && <AlertBanner variant={feedback.variant} message={feedback.message} />}

      <Button type="submit" disabled={isPending}>
        {isPending ? 'Saving…' : 'Save AI Configuration'}
      </Button>
    </form>
  )
}
