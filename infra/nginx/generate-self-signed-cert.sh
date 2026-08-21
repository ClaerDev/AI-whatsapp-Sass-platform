#!/usr/bin/env bash
# generate-self-signed-cert.sh
#
# Generates a self-signed TLS certificate for local development.
# In production replace these files with a CA-signed certificate
# (e.g. from Let's Encrypt via Certbot).
#
# Usage: ./generate-self-signed-cert.sh [domain]
#   domain  defaults to "localhost"
#
# Output: ./certs/server.crt and ./certs/server.key

set -euo pipefail

DOMAIN="${1:-localhost}"
CERT_DIR="$(dirname "$0")/certs"

mkdir -p "$CERT_DIR"

echo "Generating self-signed TLS certificate for: ${DOMAIN}"

openssl req -x509 \
    -newkey rsa:4096 \
    -keyout "${CERT_DIR}/server.key" \
    -out    "${CERT_DIR}/server.crt" \
    -days   365 \
    -nodes  \
    -subj   "/CN=${DOMAIN}/O=AI Receptionist Platform/C=US" \
    -addext "subjectAltName=DNS:${DOMAIN},DNS:localhost,IP:127.0.0.1"

# Generate DH params (takes a few minutes — used by nginx ssl_dhparam)
echo "Generating DH parameters (this may take a few minutes)..."
openssl dhparam -out "${CERT_DIR}/dhparam.pem" 2048

echo ""
echo "Done. Certificate files:"
echo "  ${CERT_DIR}/server.crt"
echo "  ${CERT_DIR}/server.key"
echo "  ${CERT_DIR}/dhparam.pem"
echo ""
echo "NOTE: This self-signed cert will trigger browser warnings."
echo "      Use a CA-signed certificate (e.g. Let's Encrypt) in production."
