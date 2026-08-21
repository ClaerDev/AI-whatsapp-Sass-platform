/**
 * Tests for the Dashboard protected layout (server component).
 *
 * Strategy:
 * - DashboardLayout is an async Server Component that calls getServerSession()
 *   and redirect() from next/navigation.
 * - We test it by directly invoking the exported function and asserting on
 *   the mocked redirect() calls and rendered output.
 * - Mock next-auth, next/navigation, lib/auth, and the DashboardNav component.
 */

import React from 'react'
import { render } from '@testing-library/react'

// ─── Mock getServerSession ────────────────────────────────────────────────────
const mockGetServerSession = jest.fn()

jest.mock('next-auth', () => ({
  getServerSession: (...args: unknown[]) => mockGetServerSession(...args),
}))

// ─── Mock authOptions (avoids circular dep / env var issues) ─────────────────
jest.mock('@/lib/auth', () => ({
  authOptions: {},
}))

// ─── Mock next/navigation redirect ───────────────────────────────────────────
const mockRedirect = jest.fn()

jest.mock('next/navigation', () => ({
  redirect: (url: string) => mockRedirect(url),
  useRouter: jest.fn(),
  useSearchParams: jest.fn(),
}))

// ─── Mock DashboardNav ───────────────────────────────────────────────────────
jest.mock('@/components/dashboard/nav', () => ({
  DashboardNav: () => <nav data-testid="dashboard-nav">Nav</nav>,
}))

// ─── Import layout AFTER all mocks ───────────────────────────────────────────
import DashboardLayout from '@/app/(dashboard)/layout'

// ─── Tests ────────────────────────────────────────────────────────────────────

beforeEach(() => {
  jest.clearAllMocks()
})

describe('DashboardLayout (protected route)', () => {
  describe('unauthenticated access', () => {
    it('redirects to /login when getServerSession returns null', async () => {
      mockGetServerSession.mockResolvedValue(null)

      // We invoke the layout function directly; redirect() throws in Next.js
      // but our mock just records the call, so execution continues.
      await DashboardLayout({ children: <div>Content</div> })

      expect(mockRedirect).toHaveBeenCalledWith('/login')
    })

    it('redirects to /login when getServerSession returns undefined', async () => {
      mockGetServerSession.mockResolvedValue(undefined)

      await DashboardLayout({ children: <div>Content</div> })

      expect(mockRedirect).toHaveBeenCalledWith('/login')
    })

    it('redirects to /login when session has a RefreshTokenError', async () => {
      mockGetServerSession.mockResolvedValue({
        user: { id: 'u1', email: 'test@example.com' },
        error: 'RefreshTokenError',
      })

      await DashboardLayout({ children: <div>Content</div> })

      expect(mockRedirect).toHaveBeenCalledWith('/login')
    })
  })

  describe('authenticated access', () => {
    it('does NOT redirect when a valid session exists', async () => {
      mockGetServerSession.mockResolvedValue({
        user: { id: 'u1', email: 'test@example.com', name: 'Test', role: 'owner', tenantId: 't1' },
        accessToken: 'valid-token',
        error: undefined,
      })

      await DashboardLayout({ children: <div>Content</div> })

      expect(mockRedirect).not.toHaveBeenCalled()
    })

    it('renders children when a valid session exists', async () => {
      mockGetServerSession.mockResolvedValue({
        user: { id: 'u1', email: 'test@example.com', name: 'Test', role: 'owner', tenantId: 't1' },
        accessToken: 'valid-token',
      })

      const result = await DashboardLayout({
        children: <div data-testid="protected-content">Dashboard Content</div>,
      })

      const { getByTestId } = render(result as React.ReactElement)
      expect(getByTestId('protected-content')).toBeInTheDocument()
    })

    it('renders the DashboardNav when session is valid', async () => {
      mockGetServerSession.mockResolvedValue({
        user: { id: 'u1', email: 'test@example.com', name: 'Test', role: 'owner', tenantId: 't1' },
        accessToken: 'valid-token',
      })

      const result = await DashboardLayout({ children: <div>Content</div> })

      const { getByTestId } = render(result as React.ReactElement)
      expect(getByTestId('dashboard-nav')).toBeInTheDocument()
    })
  })
})
