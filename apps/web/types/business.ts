export interface BusinessHours {
  open: string    // "HH:MM"
  close: string   // "HH:MM"
  enabled: boolean
}

export interface AIConfiguration {
  temperature?: number          // 0.0–1.0
  response_length?: 'short' | 'medium' | 'long'
  formality?: 'casual' | 'neutral' | 'formal'
}

export interface Business {
  id: string
  name: string
  whatsapp_phone_number?: string
  whatsapp_business_account_id?: string
  calendar_provider?: string          // "google" | null
  calendar_access_token?: string
  calendar_token_expiry?: string
  business_hours?: Record<string, BusinessHours>
  ai_configuration?: AIConfiguration
  greeting_message?: string
  created_at: string
  updated_at: string
}

export interface BusinessUpdate {
  name?: string
  whatsapp_phone_number?: string | null
  greeting_message?: string
  business_hours?: Record<string, BusinessHours>
  ai_configuration?: AIConfiguration
  calendar_provider?: string | null
  calendar_access_token?: string | null
  calendar_token_expiry?: string | null
}

export interface CalendarConnectResponse {
  authorization_url: string
}
