import { setupServer } from 'msw/node'
import { handlers } from './handlers'

// Start MSW server with default handlers. Tests can override handlers via
// server.use(...) and reset via server.resetHandlers() in afterEach.
export const server = setupServer(...handlers)
