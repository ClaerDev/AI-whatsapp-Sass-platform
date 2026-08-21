const nextJest = require('next/jest')

const createJestConfig = nextJest({
  // Path to your Next.js app — loads next.config.js and .env files
  dir: './',
})

/** @type {import('jest').Config} */
const config = {
  testEnvironment: 'jest-environment-jsdom',
  setupFilesAfterEnv: ['<rootDir>/jest.setup.ts'],
  moduleNameMapper: {
    // Handle CSS Modules
    '^.+\\.module\\.(css|sass|scss)$': 'identity-obj-proxy',
    // Handle @/* path alias (must match tsconfig paths)
    '^@/(.*)$': '<rootDir>/$1',
  },
  testMatch: ['<rootDir>/__tests__/**/*.test.[jt]s?(x)'],
  transform: {
    '^.+\\.(js|jsx|ts|tsx)$': ['babel-jest', { presets: ['next/babel'] }],
  },
  transformIgnorePatterns: ['/node_modules/'],
}

module.exports = createJestConfig(config)
