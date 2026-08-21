'use client'

import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type {
  KnowledgeDocument,
  KnowledgeDocumentListResponse,
  KnowledgeSearchRequest,
  KnowledgeSearchResponse,
} from '@/types/knowledge'

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

/**
 * Returns the appropriate refetch interval for the document list.
 *
 * - 3 seconds while any document is still pending or processing (fast poll
 *   so the UI reflects the transition to completed/failed promptly).
 * - 10 seconds otherwise (keep the list in sync without excessive requests).
 */
function getRefetchInterval(data: KnowledgeDocumentListResponse | undefined): number {
  if (!data) return 10_000
  const hasActiveJob = data.items.some(
    (doc) => doc.processing_status === 'pending' || doc.processing_status === 'processing'
  )
  return hasActiveJob ? 3_000 : 10_000
}

// ---------------------------------------------------------------------------
// Query params
// ---------------------------------------------------------------------------

export interface KnowledgeDocumentsParams {
  page?: number
  page_size?: number
}

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchKnowledgeDocuments(
  params: KnowledgeDocumentsParams
): Promise<KnowledgeDocumentListResponse> {
  const res = await apiClient.get<KnowledgeDocumentListResponse>('/knowledge/documents', {
    params,
  })
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/** Fetches a paginated list of knowledge documents.
 *
 * Polls every 3 seconds while any document is pending/processing (fast
 * feedback for the embedding job progress), and falls back to 10 seconds
 * once all documents have reached a terminal state.
 *
 * Requirements: 19.6
 */
export function useKnowledgeDocuments(params: KnowledgeDocumentsParams = {}) {
  return useQuery({
    queryKey: ['knowledge-documents', params],
    queryFn: () => fetchKnowledgeDocuments(params),
    placeholderData: keepPreviousData,
    refetchInterval: (query) => getRefetchInterval(query.state.data),
  })
}

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

/** Uploads a document file to the knowledge base. */
export function useUploadDocument() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (file: File) => {
      const fd = new FormData()
      fd.append('file', file)
      const res = await apiClient.post<KnowledgeDocument>('/knowledge/documents', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
      })
      return res.data
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['knowledge-documents'] })
    },
  })
}

/** Deletes a knowledge document by id. */
export function useDeleteDocument() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (documentId: string) => {
      await apiClient.delete(`/knowledge/documents/${documentId}`)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['knowledge-documents'] })
    },
  })
}

/** Searches knowledge base chunks using semantic similarity. */
export function useKnowledgeSearch() {
  return useMutation({
    mutationFn: async (request: KnowledgeSearchRequest): Promise<KnowledgeSearchResponse> => {
      const res = await apiClient.post<KnowledgeSearchResponse>('/knowledge/search', request)
      return res.data
    },
  })
}
