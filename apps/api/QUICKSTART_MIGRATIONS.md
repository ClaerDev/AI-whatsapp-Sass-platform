# Quick Start: Database Migrations

This guide will help you quickly set up the database and run migrations.

## Prerequisites

- Docker installed (for PostgreSQL with pgvector)
- OR PostgreSQL 15+ with pgvector extension installed locally

## Option 1: Using Docker (Recommended)

### 1. Start PostgreSQL

From project root:

```bash
docker-compose up -d postgres
```

Wait for database to be ready (about 10 seconds):

```bash
docker-compose logs postgres
# Look for: "database system is ready to accept connections"
```

### 2. Run Migrations

```bash
cd apps/api
alembic upgrade head
```

You should see:
```
INFO  [alembic.runtime.migration] Context impl PostgresqlImpl.
INFO  [alembic.runtime.migration] Will assume transactional DDL.
INFO  [alembic.runtime.migration] Running upgrade  -> 001, Initial schema with all core tables
```

### 3. Verify Migration

```bash
alembic current
```

Expected output:
```
001 (head)
```

## Option 2: Using Automated Script

```bash
cd apps/api
python scripts/init_db.py
```

This script will:
- Check if database exists (create if not)
- Run all migrations
- Verify schema is correct
- Check pgvector extension

## Option 3: Local PostgreSQL

If you have PostgreSQL installed locally:

### 1. Create Database

```bash
createdb ai_receptionist
```

### 2. Enable pgvector Extension

```bash
psql ai_receptionist -c "CREATE EXTENSION IF NOT EXISTS vector"
```

### 3. Update Database URL

Edit `alembic.ini` or set environment variable:

```bash
export DATABASE_URL="postgresql+asyncpg://your_user:your_pass@localhost:5432/ai_receptionist"
```

### 4. Run Migrations

```bash
cd apps/api
alembic upgrade head
```

## Verify Database Schema

### Using psql

```bash
# Connect to database
docker exec -it ai-receptionist-postgres psql -U postgres -d ai_receptionist

# List tables
\dt

# Expected output:
#  public | alembic_version      | table | postgres
#  public | appointments         | table | postgres
#  public | businesses           | table | postgres
#  public | conversations        | table | postgres
#  public | knowledge_documents  | table | postgres
#  public | leads                | table | postgres
#  public | messages             | table | postgres
#  public | users                | table | postgres
#  public | vector_embeddings    | table | postgres

# Check pgvector extension
\dx

# Expected: vector extension listed

# Exit
\q
```

### Using Integration Tests

```bash
cd apps/api
pytest tests/integration/test_alembic_migration.py -v
```

All tests should pass:
```
✓ test_pgvector_extension_enabled
✓ test_all_tables_exist
✓ test_foreign_key_relationships
✓ test_indexes_created
✓ test_vector_embeddings_table_structure
✓ test_pgvector_index_exists
✓ test_unique_constraints
✓ test_cascade_behavior
```

## Common Commands

### Check Current Migration Version

```bash
alembic current
```

### View Migration History

```bash
alembic history
```

### Upgrade to Specific Version

```bash
alembic upgrade <revision_id>
```

### Downgrade One Version

```bash
alembic downgrade -1
```

### Downgrade All (Clean Database)

```bash
alembic downgrade base
```

### Create New Migration

```bash
alembic revision --autogenerate -m "description"
```

## Troubleshooting

### Error: "relation already exists"

The migration was partially applied. Clean and retry:

```bash
alembic downgrade base
alembic upgrade head
```

### Error: "could not connect to server"

Check if database is running:

```bash
docker-compose ps postgres
# OR
pg_isready -h localhost -p 5432
```

Restart database:

```bash
docker-compose restart postgres
```

### Error: "extension 'vector' does not exist"

Use the pgvector Docker image:

```bash
docker-compose down
docker-compose up -d postgres
```

Or install pgvector manually in your local PostgreSQL.

### Error: "password authentication failed"

Check credentials in `alembic.ini`:

```ini
sqlalchemy.url = postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist
#                                    ^^^^^^  ^^^^^^^^
#                                    user    password
```

## Next Steps

After successful migration:

1. **Start API Server:**
   ```bash
   cd apps/api
   uvicorn app.main:app --reload
   ```

2. **Verify API is working:**
   ```bash
   curl http://localhost:8000/docs
   ```

3. **Create your first business user** (via API or admin script)

4. **Start building features!**

## Additional Resources

- **Detailed Documentation:** See `alembic/README.md`
- **Task Summary:** See `TASK_2.3_MIGRATION_SUMMARY.md`
- **Validation Checklist:** See `TASK_2.3_VALIDATION_CHECKLIST.md`
- **Alembic Official Docs:** https://alembic.sqlalchemy.org/

## Support

If you encounter issues:

1. Check Docker logs: `docker-compose logs postgres`
2. Run test script: `python test_migration.py`
3. Run integration tests: `pytest tests/integration/test_alembic_migration.py -v`
4. Review `alembic/README.md` for detailed troubleshooting

---

**Quick Start Complete!** Your database is ready for development. 🚀
