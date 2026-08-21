# Alembic Database Migrations

This directory contains Alembic database migrations for the AI Receptionist Platform backend.

## Overview

Alembic is a database migration tool for SQLAlchemy with support for async operations. This setup manages the PostgreSQL database schema including:

- 8 core tables (businesses, users, conversations, messages, leads, appointments, knowledge_documents, vector_embeddings)
- pgvector extension for vector similarity search
- All foreign key relationships with proper CASCADE behavior
- Indexes for efficient queries
- Unique constraints for data integrity

## Directory Structure

```
alembic/
├── README.md                    # This file
├── env.py                       # Alembic environment configuration (async support)
├── script.py.mako               # Template for generating new migrations
└── versions/                    # Migration scripts
    └── 2024_01_01_1200-001_initial_schema.py  # Initial schema migration
```

## Prerequisites

1. **PostgreSQL 15+** with **pgvector** extension
2. **Python 3.11+** with dependencies installed
3. Database running and accessible

### Using Docker

Start the PostgreSQL database with pgvector:

```bash
# From project root
docker-compose up -d postgres

# Verify database is running
docker ps | grep postgres
```

### Local PostgreSQL

Ensure you have PostgreSQL 15+ with pgvector extension installed:

```bash
# Install pgvector extension (if not already installed)
# On Ubuntu/Debian:
sudo apt-get install postgresql-15-pgvector

# On macOS:
brew install pgvector
```

## Configuration

Database connection is configured in `alembic.ini`:

```ini
sqlalchemy.url = postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist
```

For production or custom environments, override this with environment variables:

```bash
export DATABASE_URL="postgresql+asyncpg://user:password@host:port/dbname"
```

## Common Commands

### Apply all pending migrations (upgrade to latest)

```bash
# From apps/api directory
alembic upgrade head
```

### Check current migration version

```bash
alembic current
```

### View migration history

```bash
alembic history --verbose
```

### Downgrade to previous version

```bash
# Downgrade one version
alembic downgrade -1

# Downgrade to specific version
alembic downgrade <revision_id>

# Downgrade all (remove all tables)
alembic downgrade base
```

### Generate a new migration (auto-detect changes)

```bash
alembic revision --autogenerate -m "description of changes"
```

### Generate a new empty migration

```bash
alembic revision -m "description of changes"
```

## Initial Schema Migration

The initial migration (`001_initial_schema.py`) includes:

### 1. pgvector Extension

Enables the pgvector extension for vector similarity search:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

### 2. Core Tables

- **businesses**: Tenant organizations using the platform
- **users**: Business owners and staff (linked to businesses)
- **conversations**: Customer message exchanges
- **messages**: Individual messages in conversations
- **leads**: Qualified customer contacts
- **appointments**: Scheduled events
- **knowledge_documents**: Business-specific documents
- **vector_embeddings**: Document chunks with embeddings (1536 dimensions)

### 3. Foreign Key Relationships

- All business-specific tables have `tenant_id` → `businesses.id` (CASCADE delete)
- Messages → Conversations (CASCADE delete)
- Conversations, Leads, Appointments → Businesses (CASCADE delete)
- Vector Embeddings → Knowledge Documents (CASCADE delete)

### 4. Indexes

**Standard B-tree indexes:**
- `tenant_id` on all tenant tables
- `status` fields for filtering
- Email and phone numbers for lookups
- Timestamps for chronological queries

**pgvector index:**
- ivfflat index on `vector_embeddings.embedding` for cosine similarity search

**Unique constraints:**
- `users.email` (unique)
- `leads(tenant_id, customer_phone)` (unique)
- `conversations(tenant_id, customer_phone_number)` WHERE `archived_at IS NULL` (partial unique)

## Testing Migrations

### Integration Tests

Run integration tests to verify migration correctness:

```bash
# From apps/api directory
pytest tests/integration/test_alembic_migration.py -v
```

These tests verify:
- pgvector extension is enabled
- All tables exist
- Foreign keys are properly configured
- Indexes are created
- Unique constraints work
- Vector embedding structure is correct

### Manual Migration Test Script

Test migration up/down operations:

```bash
# From apps/api directory
python test_migration.py
```

This script:
1. Checks initial database state
2. Applies migration (upgrade)
3. Verifies tables were created
4. Verifies pgvector extension
5. Tests downgrade (removes all tables)
6. Re-applies migration

## Multi-Tenancy Architecture

Every table that stores business-specific data includes a `tenant_id` (UUID) column:

```python
tenant_id = Column(UUID, ForeignKey("businesses.id", ondelete="CASCADE"), nullable=False)
```

This ensures:
- Complete data isolation between businesses
- Cascade deletes when a business is removed
- All queries can be filtered by tenant_id
- RAG vector searches respect tenant boundaries

## Async Support

Alembic is configured for async operations using `asyncpg`:

- `env.py` uses `async_engine_from_config`
- Migrations run in async context
- Compatible with FastAPI's async database session

## Best Practices

### When creating new migrations:

1. **Always review auto-generated migrations** before applying them
2. **Test migrations** on a copy of production data
3. **Write reversible migrations** (proper downgrade functions)
4. **Add data migrations separately** from schema migrations
5. **Document complex migrations** with comments

### Example workflow:

```bash
# 1. Make changes to SQLAlchemy models in app/models/

# 2. Generate migration
alembic revision --autogenerate -m "add user preferences table"

# 3. Review generated migration in alembic/versions/

# 4. Test migration
alembic upgrade head

# 5. Test downgrade
alembic downgrade -1

# 6. Test upgrade again
alembic upgrade head

# 7. Commit migration file to version control
git add alembic/versions/YYYY_MM_DD_HHMM-XXX_add_user_preferences_table.py
git commit -m "Add user preferences table migration"
```

## Troubleshooting

### Error: "relation already exists"

The migration may have been partially applied. Check current state:

```bash
alembic current
```

If inconsistent, manually fix database or downgrade and re-apply:

```bash
alembic downgrade base
alembic upgrade head
```

### Error: "extension 'vector' does not exist"

Install pgvector extension in PostgreSQL:

```sql
CREATE EXTENSION IF NOT EXISTS vector;
```

Or use the pgvector/pgvector Docker image which has it pre-installed.

### Error: "password authentication failed"

Check database credentials in `alembic.ini` or environment variables.

### Migration hangs or times out

Check:
1. Database is running and accessible
2. No long-running transactions blocking schema changes
3. Network connectivity to database

## Production Deployment

For production deployments:

1. **Backup database** before running migrations
2. **Run migrations during maintenance window** if schema changes are breaking
3. **Monitor migration logs** for errors
4. **Test rollback procedure** beforehand
5. **Use environment variables** for database URL (never commit credentials)

```bash
# Production migration example
export DATABASE_URL="postgresql+asyncpg://user:pass@prod-host:5432/ai_receptionist_prod"
alembic upgrade head
```

## Additional Resources

- [Alembic Documentation](https://alembic.sqlalchemy.org/)
- [SQLAlchemy Async Documentation](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html)
- [pgvector Documentation](https://github.com/pgvector/pgvector)
