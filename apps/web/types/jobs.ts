/**
 * Types for background job status tracking.
 *
 * Requirements: 19.5, 19.6
 */

export type JobStatusValue =
  | 'queued'
  | 'in_progress'
  | 'complete'
  | 'failed'
  | 'not_found'

export interface JobStatus {
  job_id: string
  status: JobStatusValue
  function?: string
  enqueue_time?: string
  start_time?: string
  finish_time?: string
  result?: Record<string, unknown>
  error?: string
}
