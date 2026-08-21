export type DocumentProcessingStatus = 'pending' | 'processing' | 'completed' | 'failed'

// ---------------------------------------------------------------------------
// Knowledge search
// ---------------------------------------------------------------------------

export interface KnowledgeSearchRequest {
  query: string
  top_k?: number
  similarity_threshold?: number
}

export interface SearchResultItem {
  chunk_text: string
  similarity_score: number
  chunk_index: number
  document_title: string
  document_id: string
  metadata?: Record<string, unknown>
}

export interface KnowledgeSearchResponse {
  query: string
  results: SearchResultItem[]
  total_results: number
}

export interface KnowledgeDocument {
  id: string
  tenant_id: string
  title: string
  content?: string
  file_type?: string
  file_size?: number
  chunk_count: number
  processing_status: DocumentProcessingStatus
  created_at: string
  updated_at: string
}

export interface KnowledgeDocumentListResponse {
  items: KnowledgeDocument[]
  total: number
  page: number
  page_size: number
  pages: number
}
