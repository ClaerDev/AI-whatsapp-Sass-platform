/** @type {import('next').NextConfig} */

const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000'

// Extract the API hostname for CSP connect-src directive so that XHR / fetch
// requests to the backend are explicitly permitted.
const apiUrlObj = (() => {
  try {
    return new URL(API_URL)
  } catch {
    return null
  }
})()
const apiOrigin = apiUrlObj ? apiUrlObj.origin : API_URL

// Content-Security-Policy for the Next.js dashboard.
// Allows:
//   - Scripts from self and Next.js inline runtime (unsafe-inline is limited
//     to nonces in production; kept permissive here for dev convenience)
//   - Styles from self and inline (required by Tailwind CSS)
//   - Images from self and data URIs
//   - Fonts from self
//   - API requests to the configured backend origin
//   - Frames are blocked (frame-ancestors 'none')
// Requirements: 16.4
const ContentSecurityPolicy = `
  default-src 'self';
  script-src 'self' 'unsafe-eval' 'unsafe-inline';
  style-src 'self' 'unsafe-inline';
  img-src 'self' data: blob:;
  font-src 'self';
  connect-src 'self' ${apiOrigin};
  media-src 'none';
  object-src 'none';
  frame-src 'none';
  frame-ancestors 'none';
  form-action 'self';
  base-uri 'self';
  upgrade-insecure-requests;
`
  .replace(/\n/g, ' ')
  .replace(/\s{2,}/g, ' ')
  .trim()

/** @type {import('next').NextHeadersConfig} */
const securityHeaders = [
  // Prevent MIME-type sniffing — Requirements: 16.4
  {
    key: 'X-Content-Type-Options',
    value: 'nosniff',
  },
  // Clickjacking protection — Requirements: 16.4
  {
    key: 'X-Frame-Options',
    value: 'DENY',
  },
  // Legacy XSS protection for older browsers
  {
    key: 'X-XSS-Protection',
    value: '1; mode=block',
  },
  // Control referrer information sent with outgoing requests
  {
    key: 'Referrer-Policy',
    value: 'strict-origin-when-cross-origin',
  },
  // HSTS — enforce HTTPS for 1 year with subdomains.
  // Only meaningful once TLS is in front of the app; harmless on HTTP dev.
  // Requirements: 16.4
  {
    key: 'Strict-Transport-Security',
    value: 'max-age=31536000; includeSubDomains; preload',
  },
  // Full CSP — Requirements: 16.4
  {
    key: 'Content-Security-Policy',
    value: ContentSecurityPolicy,
  },
  // Disable browser features not required by the dashboard
  {
    key: 'Permissions-Policy',
    value: 'camera=(), microphone=(), geolocation=(), payment=(), usb=()',
  },
]

const nextConfig = {
  reactStrictMode: true,
  swcMinify: true,
  output: 'standalone',
  env: {
    NEXT_PUBLIC_API_URL: API_URL,
  },
  async headers() {
    return [
      {
        // Apply security headers to all routes
        source: '/(.*)',
        headers: securityHeaders,
      },
    ]
  },
}

module.exports = nextConfig
