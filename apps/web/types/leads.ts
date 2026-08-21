export type LeadQualificationStatus =
  | 'new'
  | 'contacted'
  | 'qualified'
  | 'unqualified'
  | 'converted'

export interface Lead {
  id: string
  tenant_id: string
  conversation_id?: string
  customer_name?: string
  customer_phone: string
  customer_email?: string
  service_interest?: string
  qualification_status: LeadQualificationStatus
  notes?: string
  created_at: string
  updated_at: string
}

export interface LeadListResponse {
  items: Lead[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface LeadUpdate {
  customer_name?: string
  customer_email?: string
  service_interest?: string
  qualification_status?: LeadQualificationStatus
  notes?: string
}
