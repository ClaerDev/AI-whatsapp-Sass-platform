/**
 * Tests for token management in the useAuth hook.
 *
 * Strategy:
 * - Render useAuth via renderHook with a controlled useSession mock.
 * - Assert that localStorage tokens are written/cleared in response to
 *   session state changes triggered through React's useEffect.
 */

import { renderHook, act } from '@testing-library/react'

// ─── Mock next-auth/react ────────────────────────────────────────────────────
const mockNextAuthSignIn = jest.fn()
const mockNextAuthSignOut = jest.fn()
const mockUseSession = jest.fn()

jest.mock('next-auth/react', () => ({
  useSession: () => mockUseSession(),
  signIn: (...args: unknown[]) => mockNextAuthSignIn(...args),
  signOut: (...args: unknown[]) => mockNextAuthSignOut(...args),
}))

// ─── Mock next/navigation (needed if useAuth imports anything from it) ────────
jest.mock('next/navigation', () => ({
  useRouter: () => ({ replace: jest.fn(), push: jest.fn() }),
  redirect: jest.fn(),
}))

import { useAuth } from '@/hooks/useAuth'

// ─── Helpers ─────────────────────────────────────────────────────────────────

function buildSession(overrides: Record<string, unknown> = {}) {
  return {
    user: { id: 'u1', email: 'test@example.com', name: 'Test', role: 'owner', tenantId: 't1' },
    accessToken: 'access-token-xyz',
    refreshToken: 'refresh-token-xyz',
    ...overrides,
  }
}

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('useAuth — token storage', () => {
  beforeEach(() => {
    localStorage.clear()
    jest.clearAllMocks()
    // Default: window.location.href assignments are silent
    Object.defineProperty(window, 'location', {
      writable: true,
      value: { href: '' },
    })
  })

  describe('after successful sign-in', () => {
    it('stores access token in localStorage when session has accessToken', () => {
      mockUseSession.mockReturnValue({
        data: buildSession(),
        status: 'authenticated',
      })

      renderHook(() => useAuth())

      expect(localStorage.getItem('token')).toBe('access-token-xyz')
    })

    it('stores refresh token in localStorage when session has refreshToken', () => {
      mockUseSession.mockReturnValue({
        data: buildSession(),
        status: 'authenticated',
      })

      renderHook(() => useAuth())

      expect(localStorage.getItem('refreshToken')).toBe('refresh-token-xyz')
    })

    it('stores both access and refresh tokens together', () => {
      mockUseSession.mockReturnValue({
        data: buildSession({
          accessToken: 'my-access',
          refreshToken: 'my-refresh',
        }),
        status: 'authenticated',
      })

      renderHook(() => useAuth())

      expect(localStorage.getItem('token')).toBe('my-access')
      expect(localStorage.getItem('refreshToken')).toBe('my-refresh')
    })
  })

  describe('after sign-out', () => {
    it('clears tokens from localStorage when signOut is called', async () => {
      localStorage.setItem('token', 'existing-access-token')
      localStorage.setItem('refreshToken', 'existing-refresh-token')

      mockUseSession.mockReturnValue({
        data: null,
        status: 'unauthenticated',
      })
      mockNextAuthSignOut.mockResolvedValue(undefined)

      const { result } = renderHook(() => useAuth())

      await act(async () => {
        await result.current.signOut()
      })

      expect(localStorage.getItem('token')).toBeNull()
      expect(localStorage.getItem('refreshToken')).toBeNull()
    })

    it('calls nextAuthSignOut with callbackUrl /login', async () => {
      mockUseSession.mockReturnValue({ data: null, status: 'unauthenticated' })
      mockNextAuthSignOut.mockResolvedValue(undefined)

      const { result } = renderHook(() => useAuth())

      await act(async () => {
        await result.current.signOut()
      })

      expect(mockNextAuthSignOut).toHaveBeenCalledWith({ callbackUrl: '/login' })
    })
  })

  describe('on RefreshTokenError', () => {
    it('removes tokens from localStorage when session error is RefreshTokenError', () => {
      // Seed localStorage with existing tokens
      localStorage.setItem('token', 'stale-access-token')
      localStorage.setItem('refreshToken', 'stale-refresh-token')

      mockUseSession.mockReturnValue({
        data: {
          ...buildSession(),
          error: 'RefreshTokenError',
        },
        status: 'authenticated',
      })

      renderHook(() => useAuth())

      expect(localStorage.getItem('token')).toBeNull()
      expect(localStorage.getItem('refreshToken')).toBeNull()
    })

    it('sets hasError to true when session has RefreshTokenError', () => {
      mockUseSession.mockReturnValue({
        data: {
          ...buildSession(),
          error: 'RefreshTokenError',
        },
        status: 'authenticated',
      })

      const { result } = renderHook(() => useAuth())

      expect(result.current.hasError).toBe(true)
      expect(result.current.isAuthenticated).toBe(false)
    })
  })

  describe('session state mapping', () => {
    it('returns isLoading=true while session is loading', () => {
      mockUseSession.mockReturnValue({ data: null, status: 'loading' })
      const { result } = renderHook(() => useAuth())
      expect(result.current.isLoading).toBe(true)
    })

    it('returns isAuthenticated=true for a valid authenticated session', () => {
      mockUseSession.mockReturnValue({
        data: buildSession(),
        status: 'authenticated',
      })
      const { result } = renderHook(() => useAuth())
      expect(result.current.isAuthenticated).toBe(true)
    })

    it('returns correct user fields from session', () => {
      mockUseSession.mockReturnValue({
        data: buildSession(),
        status: 'authenticated',
      })
      const { result } = renderHook(() => useAuth())

      expect(result.current.user).toEqual({
        id: 'u1',
        email: 'test@example.com',
        name: 'Test',
        role: 'owner',
        tenantId: 't1',
      })
    })

    it('returns null user when unauthenticated', () => {
      mockUseSession.mockReturnValue({ data: null, status: 'unauthenticated' })
      const { result } = renderHook(() => useAuth())
      expect(result.current.user).toBeNull()
    })
  })
})
