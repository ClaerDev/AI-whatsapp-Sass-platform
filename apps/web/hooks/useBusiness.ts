'use client'

import { useQuery, useMutation, useQueryClient } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type { Business, BusinessUpdate, CalendarConnectResponse } from '@/types/business'

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchBusiness(): Promise<Business> {
  const res = await apiClient.get<Business>('/businesses/me')
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/** Fetches the current tenant's business profile and configuration. */
export function useBusiness() {
  return useQuery({
    queryKey: ['business'],
    queryFn: fetchBusiness,
    staleTime: 30_000,
  })
}

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

/** Updates the current business profile and configuration. */
export function useUpdateBusiness() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (update: BusinessUpdate): Promise<Business> => {
      const res = await apiClient.put<Business>('/businesses/me', update)
      return res.data
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['business'], data)
    },
  })
}

/** Initiates the Google Calendar OAuth flow. Returns the authorization URL. */
export function useConnectCalendar() {
  return useMutation({
    mutationFn: async (): Promise<CalendarConnectResponse> => {
      const res = await apiClient.post<CalendarConnectResponse>(
        '/businesses/me/connect-calendar'
      )
      return res.data
    },
  })
}

/** Disconnects Google Calendar by clearing token fields. */
export function useDisconnectCalendar() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (): Promise<Business> => {
      const res = await apiClient.put<Business>('/businesses/me', {
        calendar_provider: null,
        calendar_access_token: null,
        calendar_token_expiry: null,
      })
      return res.data
    },
    onSuccess: (data) => {
      queryClient.setQueryData(['business'], data)
    },
  })
}
