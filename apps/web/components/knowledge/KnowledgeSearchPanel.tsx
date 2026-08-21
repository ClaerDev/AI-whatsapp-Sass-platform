'use client'

import { useState, type FormEvent, type KeyboardEvent } from 'react'
import { Search, X, ChevronDown, ChevronUp, AlertCircle, BookOpen, Loader2 } from 'lucide-react'
import { Button } from '@/components/ui/button'
import { Input } from '@/components/ui/input'
import { Card, CardContent } from '@/components/ui/card'
import { Badge } from '@/components/ui/badge'
import { useKnowledgeSearch } from '@/hooks/useKnowledge'
import type { SearchResultItem } from '@/types/knowledge'
import { cn } from '@/lib/utils'

// ---------------------------------------------------------------------------
// Similarity score helpers
// ---------------------------------------------------------------------------

function scorePercent(score: number): string {
  return `${Math.round(score * 100)}%`
}

type ScoreTier = 'high' | 'medium' | 'low'

function scoreTier(score: number): ScoreTier {
  if (score >= 0.8) return 'high'
  if (score >= 0.6) return 'medium'
  return 'low'
}

const SCORE_BADGE_VARIANT: Record<ScoreTier, 'success' | 'warning' | 'destructive'> = {
  high: 'success',
  medium: 'warning',
  low: 'destructive',
}

const SCORE_BAR_CLASS: Record<ScoreTier, string> = {
  high: 'bg-emerald-500',
  medium: 'bg-amber-400',
  low: 'bg-red-400',
}

// ---------------------------------------------------------------------------
// Result card
// ---------------------------------------------------------------------------

interface ResultCardProps {
  item: SearchResultItem
  index: number
}

function ResultCard({ item, index }: ResultCardProps) {
  const [expanded, setExpanded] = useState(false)
  const tier = scoreTier(item.similarity_score)
  const pct = scorePercent(item.similarity_score)
  const numericPct = Math.round(item.similarity_score * 100)

  return (
    <div className="rounded-lg border bg-card text-card-foreground p-4 space-y-3">
      {/* Header row */}
      <div className="flex items-start gap-3">
        {/* Rank pill */}
        <span
          className="shrink-0 mt-0.5 flex h-5 w-5 items-center justify-center rounded-full bg-muted text-xs font-medium text-muted-foreground"
          aria-label={`Result ${index + 1}`}
        >
          {index + 1}
        </span>

        {/* Document meta */}
        <div className="flex-1 min-w-0">
          <p className="text-sm font-medium truncate" title={item.document_title}>
            {item.document_title}
          </p>
          <p className="text-xs text-muted-foreground">Chunk #{item.chunk_index}</p>
        </div>

        {/* Score badge */}
        <Badge variant={SCORE_BADGE_VARIANT[tier]} className="shrink-0">
          {pct}
        </Badge>
      </div>

      {/* Similarity bar */}
      <div
        className="h-1.5 w-full rounded-full bg-muted overflow-hidden"
        role="progressbar"
        aria-valuenow={numericPct}
        aria-valuemin={0}
        aria-valuemax={100}
        aria-label={`Similarity score: ${pct}`}
      >
        <div
          className={cn('h-full rounded-full transition-all', SCORE_BAR_CLASS[tier])}
          style={{ width: `${numericPct}%` }}
        />
      </div>

      {/* Chunk text with expand/collapse */}
      <div>
        <p
          className={cn(
            'text-sm text-foreground/90 whitespace-pre-wrap leading-relaxed',
            !expanded && 'line-clamp-4'
          )}
        >
          {item.chunk_text}
        </p>
        {item.chunk_text.length > 300 && (
          <button
            onClick={() => setExpanded((v) => !v)}
            className="mt-1 flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
            aria-expanded={expanded}
            aria-label={expanded ? 'Collapse chunk text' : 'Expand chunk text'}
          >
            {expanded ? (
              <>
                <ChevronUp className="h-3 w-3" /> Show less
              </>
            ) : (
              <>
                <ChevronDown className="h-3 w-3" /> Show more
              </>
            )}
          </button>
        )}
      </div>
    </div>
  )
}

// ---------------------------------------------------------------------------
// Advanced settings (collapsible)
// ---------------------------------------------------------------------------

interface AdvancedSettingsProps {
  topK: number
  threshold: number
  onTopKChange: (v: number) => void
  onThresholdChange: (v: number) => void
}

function AdvancedSettings({ topK, threshold, onTopKChange, onThresholdChange }: AdvancedSettingsProps) {
  const [open, setOpen] = useState(false)

  return (
    <div>
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex items-center gap-1 text-xs text-muted-foreground hover:text-foreground transition-colors"
        aria-expanded={open}
        aria-controls="knowledge-search-advanced"
      >
        {open ? <ChevronUp className="h-3 w-3" /> : <ChevronDown className="h-3 w-3" />}
        Advanced settings
      </button>

      {open && (
        <div
          id="knowledge-search-advanced"
          className="mt-3 grid grid-cols-2 gap-4 rounded-md border bg-muted/30 p-3"
        >
          {/* top_k */}
          <div className="space-y-1">
            <label htmlFor="search-top-k" className="text-xs font-medium">
              Top K results
              <span className="ml-1 text-muted-foreground">(1–20)</span>
            </label>
            <Input
              id="search-top-k"
              type="number"
              min={1}
              max={20}
              value={topK}
              onChange={(e) => {
                const v = Math.min(20, Math.max(1, Number(e.target.value)))
                onTopKChange(v)
              }}
              className="h-8 text-sm"
            />
          </div>

          {/* threshold */}
          <div className="space-y-1">
            <label htmlFor="search-threshold" className="text-xs font-medium">
              Similarity threshold
              <span className="ml-1 text-muted-foreground">(0–1)</span>
            </label>
            <Input
              id="search-threshold"
              type="number"
              min={0}
              max={1}
              step={0.05}
              value={threshold}
              onChange={(e) => {
                const v = Math.min(1, Math.max(0, Number(e.target.value)))
                onThresholdChange(v)
              }}
              className="h-8 text-sm"
            />
          </div>
        </div>
      )}
    </div>
  )
}

// ---------------------------------------------------------------------------
// Main component
// ---------------------------------------------------------------------------

export function KnowledgeSearchPanel() {
  const [query, setQuery] = useState('')
  const [topK, setTopK] = useState(5)
  const [threshold, setThreshold] = useState(0.7)

  const { mutate: search, data, isPending, isError, reset } = useKnowledgeSearch()

  function handleSubmit(e?: FormEvent) {
    e?.preventDefault()
    const trimmed = query.trim()
    if (!trimmed) return
    search({ query: trimmed, top_k: topK, similarity_threshold: threshold })
  }

  function handleKeyDown(e: KeyboardEvent<HTMLInputElement>) {
    if (e.key === 'Enter') handleSubmit()
  }

  function handleClear() {
    setQuery('')
    reset()
  }

  const results: SearchResultItem[] = data?.results ?? []
  const hasResults = results.length > 0
  const hasSearched = data !== undefined || isError

  return (
    <div className="space-y-4">
      {/* Search form */}
      <form
        onSubmit={handleSubmit}
        role="search"
        aria-label="Knowledge base search"
        className="space-y-3"
      >
        <div className="flex gap-2">
          <div className="relative flex-1">
            <Search
              className="pointer-events-none absolute left-2.5 top-1/2 -translate-y-1/2 h-4 w-4 text-muted-foreground"
              aria-hidden="true"
            />
            <Input
              id="knowledge-search-input"
              type="search"
              placeholder="Ask a question or enter a topic…"
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isPending}
              className="pl-8 pr-8"
              aria-label="Search query"
              autoComplete="off"
            />
            {query && (
              <button
                type="button"
                onClick={handleClear}
                className="absolute right-2.5 top-1/2 -translate-y-1/2 text-muted-foreground hover:text-foreground transition-colors"
                aria-label="Clear search"
              >
                <X className="h-4 w-4" />
              </button>
            )}
          </div>
          <Button
            type="submit"
            disabled={!query.trim() || isPending}
            aria-label="Run search"
            className="gap-2 shrink-0"
          >
            {isPending ? (
              <>
                <Loader2 className="h-4 w-4 animate-spin" />
                Searching…
              </>
            ) : (
              <>
                <Search className="h-4 w-4" />
                Search
              </>
            )}
          </Button>
        </div>

        <AdvancedSettings
          topK={topK}
          threshold={threshold}
          onTopKChange={setTopK}
          onThresholdChange={setThreshold}
        />
      </form>

      {/* Results area */}
      <div aria-live="polite" aria-atomic="false">
        {/* Loading skeleton */}
        {isPending && (
          <div className="space-y-3">
            {Array.from({ length: 3 }).map((_, i) => (
              <div key={i} className="rounded-lg border p-4 space-y-2 animate-pulse">
                <div className="flex items-center gap-3">
                  <div className="h-5 w-5 rounded-full bg-muted" />
                  <div className="h-4 w-48 rounded bg-muted" />
                  <div className="ml-auto h-5 w-12 rounded-full bg-muted" />
                </div>
                <div className="h-1.5 w-full rounded-full bg-muted" />
                <div className="space-y-1.5">
                  <div className="h-3 w-full rounded bg-muted" />
                  <div className="h-3 w-5/6 rounded bg-muted" />
                  <div className="h-3 w-4/6 rounded bg-muted" />
                </div>
              </div>
            ))}
          </div>
        )}

        {/* Error state */}
        {!isPending && isError && (
          <div
            role="alert"
            className="flex items-center gap-2 rounded-md border border-destructive/30 bg-destructive/5 px-4 py-3 text-sm text-destructive"
          >
            <AlertCircle className="h-4 w-4 shrink-0" aria-hidden="true" />
            Search failed. Please check your query and try again.
          </div>
        )}

        {/* Empty state — only after a real search */}
        {!isPending && !isError && hasSearched && !hasResults && (
          <Card>
            <CardContent className="flex flex-col items-center justify-center py-12 text-muted-foreground gap-2">
              <BookOpen className="h-8 w-8 opacity-40" aria-hidden="true" />
              <p className="text-sm font-medium">No matching chunks found</p>
              <p className="text-xs text-center max-w-xs">
                Try rephrasing your query or lowering the similarity threshold in Advanced settings.
              </p>
            </CardContent>
          </Card>
        )}

        {/* Results list */}
        {!isPending && !isError && hasResults && (
          <div className="space-y-3">
            <p className="text-xs text-muted-foreground">
              {data!.total_results} chunk{data!.total_results !== 1 ? 's' : ''} matched for &ldquo;{data!.query}&rdquo;
            </p>
            {results.map((item, i) => (
              <ResultCard key={`${item.document_id}-${item.chunk_index}`} item={item} index={i} />
            ))}
          </div>
        )}
      </div>
    </div>
  )
}
