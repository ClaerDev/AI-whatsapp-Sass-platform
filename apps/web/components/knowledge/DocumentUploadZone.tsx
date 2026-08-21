'use client'

import { useState, useRef, useCallback, type DragEvent, type ChangeEvent } from 'react'
import { UploadCloud, FileText, X, CheckCircle2, AlertCircle, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { useUploadDocument } from '@/hooks/useKnowledge'
import { cn } from '@/lib/utils'

const ACCEPTED_TYPES = ['.txt', '.pdf', '.docx']
const ACCEPTED_MIME = [
  'text/plain',
  'application/pdf',
  'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
]

interface DocumentUploadZoneProps {
  onUploadSuccess?: () => void
}

export function DocumentUploadZone({ onUploadSuccess }: DocumentUploadZoneProps) {
  const [isDragOver, setIsDragOver] = useState(false)
  const [selectedFile, setSelectedFile] = useState<File | null>(null)
  const [uploadError, setUploadError] = useState<string | null>(null)
  const [uploadSucceeded, setUploadSucceeded] = useState(false)
  const fileInputRef = useRef<HTMLInputElement>(null)

  const { mutate: uploadDocument, isPending: isUploading } = useUploadDocument()

  function isValidFile(file: File): boolean {
    return ACCEPTED_MIME.includes(file.type) || ACCEPTED_TYPES.some((ext) => file.name.endsWith(ext))
  }

  function pickFile(file: File) {
    setUploadError(null)
    setUploadSucceeded(false)
    if (!isValidFile(file)) {
      setUploadError(`Unsupported file type. Please upload a .txt, .pdf, or .docx file.`)
      setSelectedFile(null)
      return
    }
    setSelectedFile(file)
  }

  const handleDragOver = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    setIsDragOver(true)
  }, [])

  const handleDragLeave = useCallback((e: DragEvent<HTMLDivElement>) => {
    e.preventDefault()
    e.stopPropagation()
    setIsDragOver(false)
  }, [])

  const handleDrop = useCallback(
    (e: DragEvent<HTMLDivElement>) => {
      e.preventDefault()
      e.stopPropagation()
      setIsDragOver(false)
      const file = e.dataTransfer.files[0]
      if (file) pickFile(file)
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    []
  )

  function handleFileChange(e: ChangeEvent<HTMLInputElement>) {
    const file = e.target.files?.[0]
    if (file) pickFile(file)
    // Reset input so the same file can be re-selected after clearing
    e.target.value = ''
  }

  function handleClearFile() {
    setSelectedFile(null)
    setUploadError(null)
    setUploadSucceeded(false)
  }

  function handleUpload() {
    if (!selectedFile) return
    setUploadError(null)
    uploadDocument(selectedFile, {
      onSuccess: () => {
        setSelectedFile(null)
        setUploadSucceeded(true)
        onUploadSuccess?.()
        // Auto-clear success message after 4 s
        setTimeout(() => setUploadSucceeded(false), 4000)
      },
      onError: (err: unknown) => {
        const message =
          err instanceof Error ? err.message : 'Upload failed. Please try again.'
        setUploadError(message)
      },
    })
  }

  return (
    <div className="space-y-3">
      {/* Drop zone */}
      <div
        role="region"
        aria-label="Document upload zone"
        onDragOver={handleDragOver}
        onDragLeave={handleDragLeave}
        onDrop={handleDrop}
        onClick={() => !isUploading && fileInputRef.current?.click()}
        className={cn(
          'relative flex flex-col items-center justify-center gap-2 rounded-lg border-2 border-dashed',
          'px-6 py-10 text-center cursor-pointer transition-colors select-none',
          isDragOver
            ? 'border-primary bg-primary/5'
            : 'border-muted-foreground/25 hover:border-primary/50 hover:bg-muted/30',
          isUploading && 'pointer-events-none opacity-60'
        )}
      >
        <UploadCloud
          className={cn(
            'h-10 w-10 transition-colors',
            isDragOver ? 'text-primary' : 'text-muted-foreground/50'
          )}
          aria-hidden="true"
        />
        <div>
          <p className="text-sm font-medium text-foreground">
            Drag &amp; drop a file here, or click to browse
          </p>
          <p className="text-xs text-muted-foreground mt-0.5">
            Supports .txt, .pdf, .docx
          </p>
        </div>

        {/* Hidden file input */}
        <input
          ref={fileInputRef}
          id="knowledge-file-input"
          type="file"
          accept={ACCEPTED_TYPES.join(',')}
          onChange={handleFileChange}
          disabled={isUploading}
          className="sr-only"
          aria-label="Choose a document file to upload"
          tabIndex={-1}
        />
      </div>

      {/* Selected file preview */}
      {selectedFile && (
        <div className="flex items-center gap-3 rounded-md border bg-muted/40 px-3 py-2">
          <FileText className="h-4 w-4 shrink-0 text-muted-foreground" aria-hidden="true" />
          <span className="flex-1 text-sm truncate" title={selectedFile.name}>
            {selectedFile.name}
          </span>
          <span className="text-xs text-muted-foreground shrink-0">
            {formatFileSize(selectedFile.size)}
          </span>
          {!isUploading && (
            <button
              onClick={handleClearFile}
              className="shrink-0 text-muted-foreground hover:text-foreground transition-colors"
              aria-label="Remove selected file"
            >
              <X className="h-4 w-4" />
            </button>
          )}
        </div>
      )}

      {/* Upload button */}
      {selectedFile && (
        <Button
          onClick={handleUpload}
          disabled={isUploading}
          className="gap-2"
          aria-label="Upload selected document"
        >
          {isUploading ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" />
              Uploading…
            </>
          ) : (
            <>
              <UploadCloud className="h-4 w-4" />
              Upload Document
            </>
          )}
        </Button>
      )}

      {/* Success feedback */}
      {uploadSucceeded && !selectedFile && (
        <div
          role="status"
          className="flex items-center gap-2 rounded-md border border-emerald-200 bg-emerald-50 px-3 py-2 text-sm text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950 dark:text-emerald-300"
        >
          <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
          Document uploaded successfully. Processing will begin shortly.
        </div>
      )}

      {/* Error feedback */}
      {uploadError && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-3 py-2 text-sm text-destructive"
        >
          <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
          {uploadError}
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Helpers
// ---------------------------------------------------------------------------

function formatFileSize(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`
}
