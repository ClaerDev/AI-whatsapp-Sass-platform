'use client'

import { useQuery, useMutation, useQueryClient, keepPreviousData } from '@tanstack/react-query'
import { apiClient } from '@/lib/api-client'
import type {
  Conversation,
  ConversationListResponse,
  ConversationStatus,
  Message,
  MessageListResponse,
} from '@/types/conversations'

// ---------------------------------------------------------------------------
// Query params
// ---------------------------------------------------------------------------

export interface ConversationsParams {
  page?: number
  page_size?: number
  status?: ConversationStatus | 'all'
  search?: string
}

// ---------------------------------------------------------------------------
// Fetchers
// ---------------------------------------------------------------------------

async function fetchConversations(params: ConversationsParams): Promise<ConversationListResponse> {
  const { status, ...rest } = params
  const queryParams: Record<string, unknown> = { ...rest }
  if (status && status !== 'all') {
    queryParams.status = status
  }
  const res = await apiClient.get<ConversationListResponse>('/conversations', {
    params: queryParams,
  })
  return res.data
}

async function fetchConversation(id: string): Promise<Conversation> {
  const res = await apiClient.get<Conversation>(`/conversations/${id}`)
  return res.data
}

async function fetchConversationMessages(id: string): Promise<MessageListResponse> {
  const res = await apiClient.get<MessageListResponse>(`/conversations/${id}/messages`)
  return res.data
}

// ---------------------------------------------------------------------------
// Hooks
// ---------------------------------------------------------------------------

/** Fetches a paginated list of conversations. Polls every 15 seconds. */
export function useConversations(params: ConversationsParams = {}) {
  return useQuery({
    queryKey: ['conversations', params],
    queryFn: () => fetchConversations(params),
    placeholderData: keepPreviousData,
    refetchInterval: 15_000,
  })
}

/** Fetches a single conversation by id. */
export function useConversation(id: string) {
  return useQuery({
    queryKey: ['conversation', id],
    queryFn: () => fetchConversation(id),
    enabled: !!id,
  })
}

/** Fetches all messages for a conversation. Polls every 5 seconds for near real-time updates. */
export function useConversationMessages(id: string) {
  return useQuery({
    queryKey: ['conversation-messages', id],
    queryFn: () => fetchConversationMessages(id),
    enabled: !!id,
    refetchInterval: 5_000,
  })
}

// ---------------------------------------------------------------------------
// Mutations
// ---------------------------------------------------------------------------

export interface SendMessageInput {
  conversationId: string
  content: string
}

/** Sends a human message to a conversation with optimistic update. */
export function useSendMessage() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ conversationId, content }: SendMessageInput) => {
      const res = await apiClient.post<Message>(`/conversations/${conversationId}/messages`, {
        content,
      })
      return res.data
    },
    onMutate: async ({ conversationId, content }: SendMessageInput) => {
      // Cancel any outgoing refetches to avoid race conditions
      await queryClient.cancelQueries({ queryKey: ['conversation-messages', conversationId] })

      const previousMessages = queryClient.getQueryData<MessageListResponse>([
        'conversation-messages',
        conversationId,
      ])

      // Optimistically add the message
      const optimisticMessage: Message = {
        id: `optimistic-${Date.now()}`,
        conversation_id: conversationId,
        sender_type: 'human',
        content,
        message_type: 'text',
        created_at: new Date().toISOString(),
      }

      queryClient.setQueryData<MessageListResponse>(
        ['conversation-messages', conversationId],
        (old) => {
          if (!old) return { items: [optimisticMessage], total: 1 }
          return {
            ...old,
            items: [...old.items, optimisticMessage],
            total: old.total + 1,
          }
        }
      )

      return { previousMessages }
    },
    onError: (_err, { conversationId }, context) => {
      // Roll back to previous state on error
      if (context?.previousMessages) {
        queryClient.setQueryData(
          ['conversation-messages', conversationId],
          context.previousMessages
        )
      }
    },
    onSettled: (_data, _err, { conversationId }) => {
      // Always refetch after mutation settles to sync with server
      queryClient.invalidateQueries({ queryKey: ['conversation-messages', conversationId] })
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
    },
  })
}

export interface UpdateStatusInput {
  conversationId: string
  status: ConversationStatus
}

/** Updates the status of a conversation. */
export function useUpdateConversationStatus() {
  const queryClient = useQueryClient()

  return useMutation({
    mutationFn: async ({ conversationId, status }: UpdateStatusInput) => {
      const res = await apiClient.put<Conversation>(`/conversations/${conversationId}/status`, {
        status,
      })
      return res.data
    },
    onSuccess: (_data, { conversationId }) => {
      queryClient.invalidateQueries({ queryKey: ['conversation', conversationId] })
      queryClient.invalidateQueries({ queryKey: ['conversations'] })
    },
  })
}
