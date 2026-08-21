'use client'

import { useSession, signIn as nextAuthSignIn, signOut as nextAuthSignOut } from 'next-auth/react'
import { useEffect } from 'react'

export interface AuthUser {
  id: string
  email: string | null
  name: string | null
  role: string
  tenantId: string
}

export interface UseAuthReturn {
  user: AuthUser | null
  isAuthenticated: boolean
  isLoading: boolean
  /** Session has a RefreshTokenError — the user should be signed out */
  hasError: boolean
  signIn: (email: string, password: string, redirectTo?: string) => Promise<void>
  signOut: () => Promise<void>
}

export function useAuth(): UseAuthReturn {
  const { data: session, status } = useSession()

  const isLoading = status === 'loading'
  const isAuthenticated = status === 'authenticated' && !session?.error
  const hasError = status === 'authenticated' && !!session?.error

  // Keep localStorage in sync with the NextAuth session token so the axios
  // interceptor can attach it to API requests without going through the session.
  useEffect(() => {
    if (typeof window === 'undefined') return

    if (session?.accessToken) {
      localStorage.setItem('token', session.accessToken)
    }
    if (session?.refreshToken) {
      localStorage.setItem('refreshToken', session.refreshToken)
    }

    // If refresh failed, clear tokens so the axios interceptor redirects to login
    if (session?.error === 'RefreshTokenError') {
      localStorage.removeItem('token')
      localStorage.removeItem('refreshToken')
    }
  }, [session])

  const user: AuthUser | null =
    isAuthenticated && session?.user
      ? {
          id: session.user.id,
          email: session.user.email ?? null,
          name: session.user.name ?? null,
          role: session.user.role,
          tenantId: session.user.tenantId,
        }
      : null

  async function signIn(email: string, password: string, redirectTo = '/dashboard'): Promise<void> {
    const result = await nextAuthSignIn('credentials', {
      email,
      password,
      redirect: false,
    })

    if (result?.error) {
      throw new Error(result.error)
    }

    if (result?.ok) {
      // Redirect after successful sign-in
      window.location.href = redirectTo
    }
  }

  async function signOut(): Promise<void> {
    if (typeof window !== 'undefined') {
      localStorage.removeItem('token')
      localStorage.removeItem('refreshToken')
    }
    await nextAuthSignOut({ callbackUrl: '/login' })
  }

  return {
    user,
    isAuthenticated,
    isLoading,
    hasError,
    signIn,
    signOut,
  }
}
