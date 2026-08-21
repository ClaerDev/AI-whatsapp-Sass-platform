'use client'

import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type { Lead, LeadListResponse, LeadUpdate } from '@/types/leads'

// ---------------------------------------------------------------------------
// Query params
// ---------------------------------------------------------------------------

export interface LeadsParams {
  page?: number
  page_size?: number
  status?: string
  search?: string
  date_from?: string
  date_to?: string
}

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchLeads(params: LeadsParams): Promise<LeadListResponse> {
  const { status, ...rest } = params
  const queryParams: Record<string, unknown> = { ...rest }
  if (status && status !== 'all') {
    queryParams.status = status
  }
  const res = await apiClient.get<LeadListResponse>('/leads', { params: queryParams })
  return res.data
}

async function fetchLead(id: string): Promise<Lead> {
  const res = await apiClient.get<Lead>(`/leads/${id}`)
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/** Fetches a paginated list of leads. Polls every 15 seconds. */
export function useLeads(params: LeadsParams = {}) {
  return useQuery({
    queryKey: ['leads', params],
    queryFn: () => fetchLeads(params),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
}

/** Fetches a single lead by id. */
export function useLead(id: string) {
  return useQuery({
    queryKey: ['lead', id],
    queryFn: () => fetchLead(id),
    enabled: !!id,
  })
}

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

export interface UpdateLeadInput {
  leadId: string
  data: LeadUpdate
}

/** Updates a lead's fields. */
export function useUpdateLead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ leadId, data }: UpdateLeadInput) => {
      const res = await apiClient.put<Lead>(`/leads/${leadId}`, data)
      return res.data
    },
    onSuccess: (_data, { leadId }) => {
      queryClient.invalidateQueries({ queryKey: ['lead', leadId] })
      queryClient.invalidateQueries({ queryKey: ['leads'] })
    },
  })
}

/** Deletes a lead by id. */
export function useDeleteLead() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (leadId: string) => {
      await apiClient.delete(`/leads/${leadId}`)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['leads'] })
    },
  })
}
