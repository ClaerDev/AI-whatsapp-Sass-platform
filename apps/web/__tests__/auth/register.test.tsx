/**
 * Integration tests for the Registration page.
 *
 * Strategy:
 * - Mock next-auth/react (useSession) to control auth state.
 * - Mock next/navigation (useRouter) to capture redirects.
 * - Use MSW to intercept the real axios call to POST /api/v1/auth/register.
 *   The MSW server is set up in beforeAll/afterAll/afterEach.
 */

import React from 'react'
import { render, screen, waitFor } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { server } from '../mocks/server'
import { rest } from 'msw'

// ─── Mock next-auth/react ────────────────────────────────────────────────────
const mockUseSession = jest.fn()

jest.mock('next-auth/react', () => ({
  useSession: () => mockUseSession(),
  signIn: jest.fn(),
  signOut: jest.fn(),
  SessionProvider: ({ children }: { children: React.ReactNode }) => <>{children}</>,
}))

// ─── Mock next/navigation ────────────────────────────────────────────────────
const mockRouterPush = jest.fn()
const mockRouterReplace = jest.fn()

jest.mock('next/navigation', () => ({
  useRouter: () => ({ push: mockRouterPush, replace: mockRouterReplace }),
  useSearchParams: () => ({ get: jest.fn().mockReturnValue(null) }),
  redirect: jest.fn(),
}))

jest.mock('next/link', () => {
  return function MockLink({
    children,
    href,
  }: {
    children: React.ReactNode
    href: string
  }) {
    return <a href={href}>{children}</a>
  }
})

// ─── Import page AFTER mocks ─────────────────────────────────────────────────
import RegisterPage from '@/app/(auth)/register/page'

// ─── MSW server lifecycle ─────────────────────────────────────────────────────
beforeAll(() => server.listen({ onUnhandledRequest: 'error' }))
afterEach(() => server.resetHandlers())
afterAll(() => server.close())

// ─── Helpers ─────────────────────────────────────────────────────────────────

function setUnauthenticatedSession() {
  mockUseSession.mockReturnValue({ data: null, status: 'unauthenticated' })
}

function setAuthenticatedSession() {
  mockUseSession.mockReturnValue({
    data: {
      user: { id: 'u1', email: 'e@e.com', name: 'User', role: 'owner', tenantId: 't1' },
      accessToken: 'at',
    },
    status: 'authenticated',
  })
}

async function fillAndSubmitForm({
  businessName = 'Acme Corp',
  fullName = 'Jane Smith',
  email = 'new@example.com',
  password = 'password123',
  confirmPassword = 'password123',
}: Partial<{
  businessName: string
  fullName: string
  email: string
  password: string
  confirmPassword: string
}> = {}) {
  if (businessName) await userEvent.type(screen.getByLabelText(/business name/i), businessName)
  if (fullName) await userEvent.type(screen.getByLabelText(/your full name/i), fullName)
  if (email) await userEvent.type(screen.getByLabelText(/^email$/i), email)
  if (password) await userEvent.type(screen.getByLabelText(/^password$/i), password)
  if (confirmPassword) await userEvent.type(screen.getByLabelText(/confirm password/i), confirmPassword)
  await userEvent.click(screen.getByRole('button', { name: /create account/i }))
}

beforeEach(() => {
  jest.clearAllMocks()
})

// ─── Tests ────────────────────────────────────────────────────────────────────

describe('RegisterPage', () => {
  describe('rendering', () => {
    it('renders all required fields', () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      expect(screen.getByLabelText(/business name/i)).toBeInTheDocument()
      expect(screen.getByLabelText(/your full name/i)).toBeInTheDocument()
      expect(screen.getByLabelText(/^email$/i)).toBeInTheDocument()
      expect(screen.getByLabelText(/^password$/i)).toBeInTheDocument()
      expect(screen.getByLabelText(/confirm password/i)).toBeInTheDocument()
      expect(screen.getByRole('button', { name: /create account/i })).toBeInTheDocument()
    })
  })

  describe('client-side validation', () => {
    it('shows error for password shorter than 8 characters', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ password: 'short', confirmPassword: 'short' })

      expect(await screen.findByRole('alert')).toHaveTextContent(/at least 8 characters/i)
    })

    it('shows error for mismatched passwords', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ password: 'password123', confirmPassword: 'different123' })

      expect(await screen.findByRole('alert')).toHaveTextContent(/passwords do not match/i)
    })

    it('shows error for invalid email format', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ email: 'not-an-email' })

      expect(await screen.findByRole('alert')).toHaveTextContent(/valid email address/i)
    })

    it('shows error when business name is missing', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      // Override to skip business name
      await userEvent.type(screen.getByLabelText(/your full name/i), 'Jane')
      await userEvent.type(screen.getByLabelText(/^email$/i), 'j@j.com')
      await userEvent.type(screen.getByLabelText(/^password$/i), 'password123')
      await userEvent.type(screen.getByLabelText(/confirm password/i), 'password123')
      await userEvent.click(screen.getByRole('button', { name: /create account/i }))

      expect(await screen.findByRole('alert')).toHaveTextContent(/business name is required/i)
    })
  })

  describe('successful registration', () => {
    it('calls the register API and redirects to /login?registered=1 on success', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ email: 'new@example.com' })

      await waitFor(() => {
        expect(mockRouterPush).toHaveBeenCalledWith('/login?registered=1')
      })
    })

    it('disables the submit button while request is in flight', async () => {
      setUnauthenticatedSession()
      // Delay the response so we can assert the in-flight state
      server.use(
        rest.post('http://localhost:8000/api/v1/auth/register', (_req, res, ctx) => {
          return res(ctx.delay(300), ctx.status(201), ctx.json({ message: 'ok' }))
        })
      )
      render(<RegisterPage />)

      // Start filling form — don't await the submit
      await userEvent.type(screen.getByLabelText(/business name/i), 'Acme')
      await userEvent.type(screen.getByLabelText(/your full name/i), 'Jane')
      await userEvent.type(screen.getByLabelText(/^email$/i), 'new@example.com')
      await userEvent.type(screen.getByLabelText(/^password$/i), 'password123')
      await userEvent.type(screen.getByLabelText(/confirm password/i), 'password123')
      await userEvent.click(screen.getByRole('button', { name: /create account/i }))

      // Button should be disabled showing loading state
      await waitFor(() => {
        expect(screen.getByRole('button', { name: /creating account/i })).toBeDisabled()
      })
    })
  })

  describe('API error handling', () => {
    it('displays the API error message for duplicate email', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ email: 'taken@example.com' })

      expect(await screen.findByRole('alert')).toHaveTextContent(/email already registered/i)
    })

    it('re-enables the submit button after a failed API call', async () => {
      setUnauthenticatedSession()
      render(<RegisterPage />)

      await fillAndSubmitForm({ email: 'taken@example.com' })

      await waitFor(() => {
        expect(screen.getByRole('button', { name: /create account/i })).not.toBeDisabled()
      })
    })
  })

  describe('authenticated redirect', () => {
    it('redirects already-authenticated users away from register page', async () => {
      setAuthenticatedSession()
      render(<RegisterPage />)

      await waitFor(() => {
        expect(mockRouterReplace).toHaveBeenCalledWith('/dashboard')
      })
    })
  })
})
