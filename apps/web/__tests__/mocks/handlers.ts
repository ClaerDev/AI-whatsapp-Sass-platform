import { rest } from 'msw'

const API_BASE = 'http://localhost:8000/api/v1'

// ─── Mock data ──────────────────────────────────────────────────────────────

export const VALID_USER = {
  id: 'user-123',
  email: 'test@example.com',
  full_name: 'Test User',
  role: 'owner',
  tenant_id: 'tenant-abc',
}

export const LOGIN_SUCCESS_RESPONSE = {
  access_token: 'mock-access-token',
  refresh_token: 'mock-refresh-token',
  token_type: 'bearer',
  user: VALID_USER,
}

export const MOCK_SESSION = {
  user: {
    id: VALID_USER.id,
    email: VALID_USER.email,
    name: VALID_USER.full_name,
    role: VALID_USER.role,
    tenantId: VALID_USER.tenant_id,
  },
  accessToken: 'mock-access-token',
  refreshToken: 'mock-refresh-token',
  expires: new Date(Date.now() + 24 * 60 * 60 * 1000).toISOString(),
}

// ─── Handlers ───────────────────────────────────────────────────────────────

export const handlers = [
  // POST /auth/login — valid credentials succeed, anything else 401
  rest.post(`${API_BASE}/auth/login`, async (req, res, ctx) => {
    const body = await req.json<{ email: string; password: string }>()

    if (body.email === 'test@example.com' && body.password === 'password123') {
      return res(ctx.status(200), ctx.json(LOGIN_SUCCESS_RESPONSE))
    }

    return res(ctx.status(401), ctx.json({ detail: 'Invalid credentials' }))
  }),

  // POST /auth/register — new email succeeds, duplicate returns 400
  rest.post(`${API_BASE}/auth/register`, async (req, res, ctx) => {
    const body = await req.json<{ email: string }>()

    if (body.email === 'taken@example.com') {
      return res(ctx.status(400), ctx.json({ detail: 'Email already registered' }))
    }

    return res(
      ctx.status(201),
      ctx.json({
        message: 'Registration successful',
        user: { ...VALID_USER, email: body.email },
      })
    )
  }),

  // GET /api/auth/session — returns mock authenticated session
  rest.get('/api/auth/session', (_req, res, ctx) => {
    return res(ctx.status(200), ctx.json(MOCK_SESSION))
  }),

  // POST /auth/refresh — always succeeds in tests
  rest.post(`${API_BASE}/auth/refresh`, (_req, res, ctx) => {
    return res(
      ctx.status(200),
      ctx.json({
        access_token: 'refreshed-access-token',
        refresh_token: 'refreshed-refresh-token',
      })
    )
  }),
]
