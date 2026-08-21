'use client'

import { useState } from 'react'
import { format } from 'date-fns'
import { Trash2, FileText, BookOpen } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Card, CardContent } from '@/components/ui/card'
import { DocumentStatusBadge } from '@/components/knowledge/DocumentStatusBadge'
import { useDeleteDocument } from '@/hooks/useKnowledge'
import type { KnowledgeDocument } from '@/types/knowledge'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatFileSize(bytes: number | undefined): string {
  if (bytes == null) return '—'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}

function formatFileType(fileType: string | undefined): string {
  if (!fileType) return '—'
  // Normalise common MIME types to friendlier labels
  if (fileType.includes('pdf')) return 'PDF'
  if (fileType.includes('wordprocessingml') || fileType.includes('docx')) return 'DOCX'
  if (fileType === 'text/plain') return 'TXT'
  return fileType.split('/').pop()?.toUpperCase() ?? fileType
}

// ---------------------------------------------------------------------------
// Skeleton row
// ---------------------------------------------------------------------------

function SkeletonRow() {
  return (
    <div className="grid grid-cols-[1fr_80px_80px_60px_auto_auto] gap-4 px-4 py-3 items-center animate-pulse">
      <div className="space-y-1.5">
        <div className="h-4 w-48 rounded bg-muted" />
      </div>
      <div className="h-3 w-12 rounded bg-muted" />
      <div className="h-3 w-16 rounded bg-muted" />
      <div className="h-3 w-8 rounded bg-muted" />
      <div className="h-5 w-20 rounded-full bg-muted" />
      <div className="h-3 w-24 rounded bg-muted" />
    </div>
  )
}

// ---------------------------------------------------------------------------
// Delete row — inline confirmation
// ---------------------------------------------------------------------------

interface DeleteControlProps {
  documentId: string
  disabled?: boolean
}

function DeleteControl({ documentId, disabled }: DeleteControlProps) {
  const [confirming, setConfirming] = useState(false)
  const { mutate: deleteDocument, isPending } = useDeleteDocument()

  function handleDelete() {
    deleteDocument(documentId)
  }

  if (confirming) {
    return (
      <div className="flex items-center gap-1.5">
        <span className="text-xs text-destructive font-medium whitespace-nowrap">Delete?</span>
        <Button
          variant="destructive"
          size="sm"
          onClick={handleDelete}
          disabled={isPending}
          aria-label="Confirm delete"
          className="h-7 px-2 text-xs"
        >
          {isPending ? 'Deleting…' : 'Yes'}
        </Button>
        <Button
          variant="outline"
          size="sm"
          onClick={() => setConfirming(false)}
          disabled={isPending}
          aria-label="Cancel delete"
          className="h-7 px-2 text-xs"
        >
          No
        </Button>
      </div>
    )
  }

  return (
    <Button
      variant="ghost"
      size="icon"
      onClick={() => setConfirming(true)}
      disabled={disabled || isPending}
      aria-label="Delete document"
      className="h-8 w-8 text-muted-foreground hover:text-destructive"
    >
      <Trash2 className="h-4 w-4" />
    </Button>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

interface DocumentTableProps {
  documents: KnowledgeDocument[]
  isLoading: boolean
  isError: boolean
}

export function DocumentTable({ documents, isLoading, isError }: DocumentTableProps) {
  return (
    <Card>
      {/* Table header */}
      <div className="grid grid-cols-[1fr_80px_80px_60px_auto_auto] gap-4 px-4 py-2 border-b text-xs font-medium text-muted-foreground uppercase tracking-wide">
        <span>Title</span>
        <span>Type</span>
        <span>Size</span>
        <span>Chunks</span>
        <span className="min-w-[90px]">Status</span>
        <span className="min-w-[130px] text-right">Uploaded</span>
      </div>

      <CardContent className="p-0">
        {/* Loading state */}
        {isLoading && (
          <div>
            {Array.from({ length: 5 }).map((_, i) => (
              <SkeletonRow key={i} />
            ))}
          </div>
        )}

        {/* Error state */}
        {isError && (
          <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
            <BookOpen className="h-8 w-8 opacity-40" />
            <p className="text-sm">Failed to load documents. Please try again.</p>
          </div>
        )}

        {/* Empty state */}
        {!isLoading && !isError && documents.length === 0 && (
          <div className="flex flex-col items-center justify-center py-16 text-muted-foreground gap-2">
            <FileText className="h-8 w-8 opacity-40" />
            <p className="text-sm">No documents uploaded yet.</p>
            <p className="text-xs">Upload a document above to get started.</p>
          </div>
        )}

        {/* Document rows */}
        {!isLoading &&
          !isError &&
          documents.map((doc) => (
            <div
              key={doc.id}
              className={cn(
                'grid grid-cols-[1fr_80px_80px_60px_auto_auto] gap-4 px-4 py-3 items-center',
                'border-b last:border-b-0'
              )}
            >
              {/* Title */}
              <div className="min-w-0 flex items-center gap-2">
                <FileText
                  className="h-4 w-4 shrink-0 text-muted-foreground"
                  aria-hidden="true"
                />
                <span className="text-sm font-medium truncate" title={doc.title}>
                  {doc.title}
                </span>
              </div>

              {/* File type */}
              <span className="text-sm text-muted-foreground">
                {formatFileType(doc.file_type)}
              </span>

              {/* File size */}
              <span className="text-sm text-muted-foreground">
                {formatFileSize(doc.file_size)}
              </span>

              {/* Chunk count */}
              <span className="text-sm text-muted-foreground">
                {doc.chunk_count > 0 ? doc.chunk_count : '—'}
              </span>

              {/* Processing status badge */}
              <div className="min-w-[90px]">
                <DocumentStatusBadge status={doc.processing_status} />
              </div>

              {/* Uploaded date + delete */}
              <div className="min-w-[130px] flex items-center justify-end gap-2">
                <span className="text-xs text-muted-foreground whitespace-nowrap">
                  {format(new Date(doc.created_at), 'MMM d, yyyy')}
                </span>
                <DeleteControl documentId={doc.id} />
              </div>
            </div>
          ))}
      </CardContent>
    </Card>
  )
}
