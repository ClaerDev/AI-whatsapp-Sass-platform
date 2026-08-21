'use client'

import { useState, useEffect } from 'react'
import { Button } from '@/components/ui/button'
import { Label } from '@/components/ui/label'
import { Switch } from '@/components/ui/switch'
import { useBusiness, useUpdateBusiness } from '@/hooks/useBusiness'
import type { BusinessHours } from '@/types/business'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Constants
// ---------------------------------------------------------------------------

const DAYS = ['monday', 'tuesday', 'wednesday', 'thursday', 'friday', 'saturday', 'sunday'] as const
type Day = (typeof DAYS)[number]

const DAY_LABELS: Record<Day, string> = {
  monday: 'Monday',
  tuesday: 'Tuesday',
  wednesday: 'Wednesday',
  thursday: 'Thursday',
  friday: 'Friday',
  saturday: 'Saturday',
  sunday: 'Sunday',
}

const DEFAULT_HOURS: BusinessHours = { open: '09:00', close: '17:00', enabled: false }

function buildDefaultHours(): Record<string, BusinessHours> {
  return Object.fromEntries(
    DAYS.map((day) => [
      day,
      {
        ...DEFAULT_HOURS,
        enabled: day !== 'saturday' && day !== 'sunday',
      },
    ])
  )
}

// ---------------------------------------------------------------------------
// Inline feedback banner (shared pattern)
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
// Time input subcomponent
// ---------------------------------------------------------------------------

interface TimeInputProps {
  id: string
  value: string
  onChange: (_val: string) => void
  disabled?: boolean
  label: string
}

function TimeInput({ id, value, onChange, disabled, label }: TimeInputProps) {
  return (
    <div className="flex items-center gap-1.5">
      <label htmlFor={id} className="sr-only">
        {label}
      </label>
      <input
        id={id}
        type="time"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        disabled={disabled}
        className={cn(
          'h-8 rounded-md border border-input bg-background px-2 py-1 text-sm',
          'focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring',
          disabled && 'opacity-50 cursor-not-allowed text-muted-foreground'
        )}
      />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function BusinessHoursForm() {
  const { data: business, isLoading } = useBusiness()
  const { mutateAsync: updateBusiness, isPending } = useUpdateBusiness()

  const [hours, setHours] = useState<Record<string, BusinessHours>>(buildDefaultHours)
  const [feedback, setFeedback] = useState<{ variant: 'success' | 'error'; message: string } | null>(null)

  // Populate when data loads
  useEffect(() => {
    if (business?.business_hours) {
      setHours((prev) => {
        const merged = { ...prev }
        for (const day of DAYS) {
          if (business.business_hours![day]) {
            merged[day] = { ...DEFAULT_HOURS, ...business.business_hours![day] }
          }
        }
        return merged
      })
    }
  }, [business])

  function updateDay(day: Day, field: keyof BusinessHours, value: string | boolean) {
    setHours((prev) => ({
      ...prev,
      [day]: { ...prev[day], [field]: value },
    }))
  }

  async function handleSubmit(e: React.FormEvent) {
    e.preventDefault()
    setFeedback(null)
    try {
      await updateBusiness({ business_hours: hours })
      setFeedback({ variant: 'success', message: 'Business hours saved successfully.' })
    } catch {
      setFeedback({ variant: 'error', message: 'Failed to save hours. Please try again.' })
    }
  }

  if (isLoading) {
    return (
      <div className="space-y-3 animate-pulse">
        {DAYS.map((day) => (
          <div key={day} className="h-10 rounded bg-muted" />
        ))}
      </div>
    )
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-5" noValidate>
      <div className="rounded-md border divide-y">
        {DAYS.map((day) => {
          const dayHours = hours[day] ?? DEFAULT_HOURS
          const isEnabled = dayHours.enabled

          return (
            <div
              key={day}
              className={cn(
                'flex items-center gap-4 px-4 py-3',
                !isEnabled && 'opacity-60'
              )}
            >
              {/* Day name */}
              <span className="w-24 text-sm font-medium">{DAY_LABELS[day]}</span>

              {/* Toggle */}
              <div className="flex items-center gap-2">
                <Switch
                  id={`${day}-enabled`}
                  checked={isEnabled}
                  onCheckedChange={(checked) => updateDay(day, 'enabled', checked)}
                  disabled={isPending}
                  aria-label={`Enable ${DAY_LABELS[day]}`}
                />
                <Label
                  htmlFor={`${day}-enabled`}
                  className={cn(
                    'text-xs select-none cursor-pointer',
                    isEnabled ? 'text-foreground' : 'text-muted-foreground'
                  )}
                >
                  {isEnabled ? 'Open' : 'Closed'}
                </Label>
              </div>

              {/* Time inputs */}
              <div className="flex items-center gap-2 ml-auto">
                <TimeInput
                  id={`${day}-open`}
                  label={`${DAY_LABELS[day]} opening time`}
                  value={dayHours.open}
                  onChange={(val) => updateDay(day, 'open', val)}
                  disabled={!isEnabled || isPending}
                />
                <span className="text-muted-foreground text-sm">–</span>
                <TimeInput
                  id={`${day}-close`}
                  label={`${DAY_LABELS[day]} closing time`}
                  value={dayHours.close}
                  onChange={(val) => updateDay(day, 'close', val)}
                  disabled={!isEnabled || isPending}
                />
              </div>
            </div>
          )
        })}
      </div>

      {feedback && <AlertBanner variant={feedback.variant} message={feedback.message} />}

      <Button type="submit" disabled={isPending}>
        {isPending ? 'Saving…' : 'Save Business Hours'}
      </Button>
    </form>
  )
}
