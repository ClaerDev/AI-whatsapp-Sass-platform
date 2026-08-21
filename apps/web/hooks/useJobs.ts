'use client'

/**
 * TanStack Query hooks for background job status tracking.
 *
 * Requirements: 19.5, 19.6
 */

import { useQuery } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type { JobStatus } from '@/types/jobs'

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchDocumentJobStatus(documentId: string): Promise<JobStatus> {
  const res = await apiClient.get<JobStatus>(`/jobs/document/${documentId}`)
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/**
 * Polls the embedding job status for a specific knowledge document.
 *
 * Polling is active (every 3 seconds) only while the document is in
 * `pending` or `processing` state. Once the job reaches a terminal state
 * (`complete`, `failed`, or `not_found`) polling stops automatically.
 *
 * @param documentId       The UUID of the KnowledgeDocument to track.
 * @param processingStatus The document's current `processing_status` from
 *                         the knowledge documents list. Used to decide
 *                         whether polling should be active.
 */
export function useDocumentJobStatus(
  documentId: string,
  processingStatus?: string
) {
  // Poll while the document is in a non-terminal state.
  const shouldPoll =
    processingStatus === 'pending' || processingStatus === 'processing'

  return useQuery({
    queryKey: ['job-status', 'document', documentId],
    queryFn: () => fetchDocumentJobStatus(documentId),
    enabled: !!documentId,
    refetchInterval: shouldPoll ? 3_000 : false,
  })
}
