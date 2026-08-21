'use client'

import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type { Appointment, AppointmentListResponse, AppointmentUpdate } from '@/types/appointments'

// ---------------------------------------------------------------------------
// Query params
// ---------------------------------------------------------------------------

export interface AppointmentsParams {
  page?: number
  page_size?: number
  status?: string
  date_from?: string
  date_to?: string
  view?: 'list' | 'day' | 'week' | 'month'
}

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchAppointments(params: AppointmentsParams): Promise<AppointmentListResponse> {
  const { status, view, ...rest } = params
  const queryParams: Record<string, unknown> = { ...rest }
  if (status && status !== 'all') {
    queryParams.status = status
  }
  // view is a UI-only param; not sent to API
  void view
  const res = await apiClient.get<AppointmentListResponse>('/appointments', { params: queryParams })
  return res.data
}

async function fetchAppointment(id: string): Promise<Appointment> {
  const res = await apiClient.get<Appointment>(`/appointments/${id}`)
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/** Fetches a paginated list of appointments. Polls every 15 seconds. */
export function useAppointments(params: AppointmentsParams = {}) {
  return useQuery({
    queryKey: ['appointments', params],
    queryFn: () => fetchAppointments(params),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
}

/** Fetches a single appointment by id. */
export function useAppointment(id: string) {
  return useQuery({
    queryKey: ['appointment', id],
    queryFn: () => fetchAppointment(id),
    enabled: !!id,
  })
}

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

export interface UpdateAppointmentInput {
  appointmentId: string
  data: AppointmentUpdate
}

/** Updates an appointment's fields. */
export function useUpdateAppointment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ appointmentId, data }: UpdateAppointmentInput) => {
      const res = await apiClient.put<Appointment>(`/appointments/${appointmentId}`, data)
      return res.data
    },
    onSuccess: (_data, { appointmentId }) => {
      queryClient.invalidateQueries({ queryKey: ['appointment', appointmentId] })
      queryClient.invalidateQueries({ queryKey: ['appointments'] })
    },
  })
}

/** Cancels an appointment by sending DELETE to /appointments/{id}. */
export function useCancelAppointment() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async (appointmentId: string) => {
      await apiClient.delete(`/appointments/${appointmentId}`)
    },
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['appointments'] })
    },
  })
}
