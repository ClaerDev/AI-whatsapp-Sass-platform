export type AppointmentStatus = 'pending' | 'confirmed' | 'completed' | 'canceled' | 'rescheduled'

export interface Appointment {
  id: string
  tenant_id: string
  conversation_id?: string
  lead_id?: string
  customer_name: string
  customer_phone: string
  customer_email?: string
  service_type?: string
  start_time: string // ISO 8601
  end_time: string // ISO 8601
  status: AppointmentStatus
  calendar_event_id?: string
  notes?: string
  created_at: string
  updated_at: string
}

export interface AppointmentListResponse {
  items: Appointment[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface AppointmentUpdate {
  customer_name?: string
  customer_email?: string
  service_type?: string
  start_time?: string
  end_time?: string
  status?: AppointmentStatus
  notes?: string
}
