'use client'

import { useQueryClient } from '@tanstack/react-query'
import { DocumentUploadZone } from '@/components/knowledge/DocumentUploadZone'
import { DocumentTable } from '@/components/knowledge/DocumentTable'
import { KnowledgeSearchPanel } from '@/components/knowledge/KnowledgeSearchPanel'
import { useKnowledgeDocuments } from '@/hooks/useKnowledge'
import type { KnowledgeDocument } from '@/types/knowledge'

export function KnowledgeView() {
  const queryClient = useQueryClient()
  const { data, isLoading, isError } = useKnowledgeDocuments({ page: 1, page_size: 50 })

  const documents: KnowledgeDocument[] = data?.items ?? []

  function handleUploadSuccess() {
    queryClient.invalidateQueries({ queryKey: ['knowledge-documents'] })
  }

  return (
    <div className="space-y-6">
      {/* Upload zone */}
      <DocumentUploadZone onUploadSuccess={handleUploadSuccess} />

      {/* Document list */}
      <DocumentTable
        documents={documents}
        isLoading={isLoading}
        isError={isError}
      />

      {/* Knowledge search testing */}
      <div className="space-y-3">
        <div>
          <h2 className="text-lg font-semibold">Test Knowledge Retrieval</h2>
          <p className="text-sm text-muted-foreground mt-0.5">
            Search your knowledge base to validate what the AI will retrieve for a given question.
          </p>
        </div>
        <KnowledgeSearchPanel />
      </div>
    </div>
  )
}
