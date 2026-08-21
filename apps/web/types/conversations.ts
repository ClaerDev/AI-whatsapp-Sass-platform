export type ConversationStatus = 'active' | 'waiting_for_human' | 'resolved' | 'archived'
export type SenderType = 'customer' | 'ai' | 'human'

export interface Conversation {
  id: string
  tenant_id: string
  customer_phone_number: string
  customer_name?: string
  status: ConversationStatus
  last_message_at?: string
  created_at: string
  updated_at: string
  archived_at?: string
}

export interface Message {
  id: string
  conversation_id: string
  sender_type: SenderType
  content: string
  message_type: string
  metadata?: Record<string, unknown>
  whatsapp_message_id?: string
  created_at: string
}

export interface ConversationListResponse {
  items: Conversation[]
  total: number
  page: number
  page_size: number
  pages: number
}

export interface MessageListResponse {
  items: Message[]
  total: number
}
