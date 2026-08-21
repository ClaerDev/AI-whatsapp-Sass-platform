# Data Encryption Guide

This document describes the encryption strategy for the AI Receptionist Platform,
covering data in transit (TLS), sensitive fields at rest (AES), and the
PostgreSQL database at rest.

**Requirements: 16.1, 16.2**

---

## 1. Data in Transit — TLS 1.2+

### Architecture

All external traffic passes through an nginx reverse proxy that enforces TLS:

```
Internet → nginx (TLS 1.2+) → FastAPI API (plain HTTP, internal only)
```

The API container is never exposed publicly — only nginx binds ports 80/443.

### nginx Configuration

See `infra/nginx/nginx.conf` for the full configuration.  Key settings:

```nginx
# Allow only TLS 1.2 and 1.3 — disables SSLv3, TLS 1.0, TLS 1.1
ssl_protocols TLSv1.2 TLSv1.3;

# ECDHE cipher suites with forward secrecy
ssl_ciphers ECDHE-ECDSA-AES256-GCM-SHA384:ECDHE-RSA-AES256-GCM-SHA384:...;

# HSTS — tell browsers to always use HTTPS (1 year)
add_header Strict-Transport-Security "max-age=31536000; includeSubDomains" always;
```

### Application-Level Defence-in-Depth

FastAPI's `HTTPSRedirectMiddleware` (`app/middleware/https_redirect_middleware.py`)
provides a second layer: any HTTP request that somehow reaches the API without
going through nginx is redirected to HTTPS.

Activate it by setting `FORCE_HTTPS=True` in the environment (production only).

### Production Certificate Setup

**Option A — Let's Encrypt (recommended)**

```bash
# Install certbot
apt-get install certbot python3-certbot-nginx

# Obtain certificate (nginx must be running on port 80)
certbot --nginx -d yourdomain.com -d www.yourdomain.com

# Certbot auto-renews via systemd timer or cron
```

**Option B — Self-signed (development / staging only)**

```bash
cd infra/nginx
chmod +x generate-self-signed-cert.sh
./generate-self-signed-cert.sh yourdomain.com
```

**Option C — AWS Certificate Manager (ACM)**

When deploying on AWS with an Application Load Balancer (ALB):
1. Request a certificate in ACM for your domain.
2. Attach the certificate to the ALB HTTPS listener.
3. The ALB handles TLS termination — nginx is not needed at this layer.
4. Configure the ALB security policy to `ELBSecurityPolicy-TLS13-1-2-2021-06`
   or newer to enforce TLS 1.2+.

### Validating TLS Configuration

```bash
# Test TLS version and cipher support (requires testssl.sh)
./testssl.sh https://yourdomain.com

# Or use nmap
nmap --script ssl-enum-ciphers -p 443 yourdomain.com

# Expected: TLSv1.2 and TLSv1.3 shown; TLSv1.0 and TLSv1.1 must NOT appear
```

---

## 2. Sensitive Fields at Rest — AES Encryption

### What is Encrypted

The following database columns are encrypted before storage:

| Table        | Column                     | Sensitivity         |
|--------------|----------------------------|---------------------|
| businesses   | whatsapp_access_token      | WhatsApp API token  |
| businesses   | calendar_access_token      | Google OAuth token  |
| businesses   | calendar_refresh_token     | Google OAuth token  |

### Implementation

`app/core/encryption.py` — `EncryptionService`

- **Algorithm**: Fernet (AES-128-CBC + HMAC-SHA256) — authenticated encryption.
  Fernet's authenticated mode is cryptographically stronger than unauthenticated
  AES-256-CBC because it detects tampering.
- **Key derivation**: PBKDF2-HMAC-SHA256, 100 000 iterations (NIST SP 800-132
  minimum), static application salt, 32-byte output.
- **Key source**: Derived from `SECRET_KEY` environment variable.
- **IV**: Random per message (Fernet generates a new 128-bit IV for each call).
- **Storage**: Base64url-encoded ciphertext stored in TEXT columns.

### Key Rotation

To rotate the encryption key:

1. Generate a new `SECRET_KEY` value (minimum 32 random bytes, base64-encoded).
2. Run the migration script to re-encrypt all stored tokens with the new key:

```python
# scripts/rotate_encryption_key.py  (to be implemented)
# 1. Load all businesses with non-null encrypted fields
# 2. Decrypt each field with the OLD EncryptionService (old SECRET_KEY)
# 3. Re-encrypt with the NEW EncryptionService (new SECRET_KEY)
# 4. Save back to database
# 5. Swap SECRET_KEY in the environment
```

3. Update `SECRET_KEY` in all deployment environments atomically with step 4.

### Secret Management in Production

Do **not** store `SECRET_KEY` in plain `.env` files in production.  Use:

- **AWS Secrets Manager** — store `SECRET_KEY` as a secret, inject via
  ECS task definition `secrets` block.
- **AWS SSM Parameter Store** — store as a `SecureString` parameter.
- **Kubernetes Secrets** — encrypted at rest when etcd encryption is enabled.

---

## 3. PostgreSQL Database at Rest

### Option A — AWS RDS (recommended for production)

When using Amazon RDS for PostgreSQL:

1. **Enable storage encryption at launch**:
   - AWS Console: _Create database_ → _Storage_ → check _Enable encryption_.
   - Terraform:
     ```hcl
     resource "aws_db_instance" "main" {
       storage_encrypted = true
       kms_key_id        = aws_kms_key.rds.arn
     }
     ```
2. **KMS key**: Use a customer-managed KMS key (CMK) for full control over
   key rotation and access policies.
3. **Automated backups**: RDS encrypts automated backups with the same KMS key.
4. **Read replicas**: Encryption is inherited from the primary instance.

Encryption covers:
- Data files
- Automated backups
- Read replicas
- Snapshots
- Transaction logs

### Option B — Self-hosted PostgreSQL with OS-level Encryption

For self-hosted deployments use full-disk encryption on the host:

**Linux (LUKS)**

```bash
# Encrypt the volume hosting PostgreSQL data directory
cryptsetup luksFormat /dev/nvme1n1
cryptsetup luksOpen /dev/nvme1n1 pg_data
mkfs.ext4 /dev/mapper/pg_data
mount /dev/mapper/pg_data /var/lib/postgresql/data
```

**Cloud provider managed volumes**

- AWS EBS: Enable _Encrypt this volume_ when creating; use CMK.
- Google Cloud: Enable CMEK on the Persistent Disk.
- Azure: Enable Azure Disk Encryption with Key Vault.

### Option C — pgcrypto Column-Level Encryption

For additional granularity, PostgreSQL's `pgcrypto` extension provides
SQL-level column encryption.  This is **in addition to** application-level
encryption already implemented in `EncryptionService`.

```sql
-- Enable pgcrypto
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Example: encrypt a column value when inserting
UPDATE businesses
SET whatsapp_access_token = pgp_sym_encrypt(plaintext_token, 'passphrase')
WHERE id = $1;

-- Decrypt
SELECT pgp_sym_decrypt(whatsapp_access_token::bytea, 'passphrase')
FROM businesses
WHERE id = $1;
```

> **Note**: The application already performs AES encryption before writing to
> the database (`EncryptionService`).  Adding pgcrypto would be defence-in-depth
> but requires careful passphrase management.

### Enabling SSL Connections to PostgreSQL

Require SSL for all client connections:

```postgresql
# postgresql.conf
ssl = on
ssl_cert_file = 'server.crt'
ssl_key_file  = 'server.key'

# pg_hba.conf — require SSL for all connections
hostssl  all  all  0.0.0.0/0  scram-sha-256
```

In the application `DATABASE_URL`, append `?ssl=require`:

```
DATABASE_URL=postgresql+asyncpg://user:pass@host:5432/db?ssl=require
```

For production on RDS, use `?ssl=verify-full` with the RDS CA bundle.

---

## 4. Summary Checklist

| Control                              | Status        | Where                              |
|--------------------------------------|---------------|------------------------------------|
| TLS 1.2+ enforced at proxy           | Configured    | `infra/nginx/nginx.conf`           |
| HTTP → HTTPS redirect                | Configured    | `infra/nginx/nginx.conf`           |
| App-layer HTTPS redirect (fallback)  | Configured    | `HTTPSRedirectMiddleware`          |
| HSTS header                          | Configured    | nginx + `HTTPSRedirectMiddleware`  |
| AES encryption for WhatsApp token    | Implemented   | `EncryptionService` + `BusinessService` |
| AES encryption for Calendar tokens   | Implemented   | `EncryptionService` + `BusinessService` |
| PostgreSQL storage encryption        | Infrastructure | AWS RDS or OS-level (see above)   |
| PostgreSQL SSL connections           | Configured    | `docker-compose.prod.yml` + `DATABASE_URL` |
| Secret key management                | Env variable  | `SECRET_KEY` + Secrets Manager    |
