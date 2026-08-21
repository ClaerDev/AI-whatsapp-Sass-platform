# API Integration Tests

This directory contains integration tests for the AI Receptionist Platform API.

## Test Structure

```
tests/
├── conftest.py              # Pytest configuration and shared fixtures
├── integration/             # Integration tests
│   ├── test_environment.py  # Development environment setup tests
│   └── ...                  # Future integration tests
└── README.md               # This file
```

## Running Tests

### Prerequisites

1. **Start Docker Compose services:**
   ```bash
   docker-compose up -d postgres
   ```

2. **Wait for services to be healthy:**
   ```bash
   docker-compose ps
   ```

### Run All Tests

```bash
# From the project root
cd apps/api
poetry install
poetry run pytest

# Or with more verbose output
poetry run pytest -v

# Run only integration tests
poetry run pytest tests/integration/
```

### Run Specific Test Classes

```bash
# Test Docker Compose services
poetry run pytest tests/integration/test_environment.py::TestDockerComposeServices -v

# Test database connectivity
poetry run pytest tests/integration/test_environment.py::TestDatabaseConnectivity -v

# Test pgvector extension
poetry run pytest tests/integration/test_environment.py::TestPgvectorExtension -v
```

## Test Coverage

### test_environment.py

**Validates: Requirement 20.2 - Integration tests for development environment**

This test file validates:

1. **Docker Compose Services** (`TestDockerComposeServices`)
   - All required services are running
   - PostgreSQL container is healthy
   - API service is accessible (if running)

2. **Database Connectivity** (`TestDatabaseConnectivity`)
   - Basic database connection works
   - PostgreSQL version is 15 or higher
   - Database accepts various query types
   - Transaction support is working

3. **pgvector Extension** (`TestPgvectorExtension`)
   - pgvector extension is installed
   - Vector data type is available
   - Vector operations work correctly
   - Cosine similarity search functions
   - Vector indexes can be created
   - Multiple vector dimensions are supported

4. **Environment Configuration** (`TestEnvironmentConfiguration`)
   - .env.example file exists
   - Required environment variables are documented

## Environment Variables

Tests use the following environment variables (with defaults):

- `DATABASE_URL`: Database connection string (default: `postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist`)

You can override these by setting them before running tests:

```bash
export DATABASE_URL="postgresql+asyncpg://user:pass@host:port/dbname"
poetry run pytest
```

## Troubleshooting

### Tests Skip or Fail

1. **"Docker Compose is not running"**
   - Start services: `docker-compose up -d postgres`

2. **Database connection errors**
   - Check PostgreSQL is running: `docker-compose ps postgres`
   - Check database logs: `docker-compose logs postgres`
   - Verify DATABASE_URL is correct

3. **"pgvector extension is not installed"**
   - Check init-db.sql ran: `docker-compose logs postgres | grep pgvector`
   - Manually install: `docker-compose exec postgres psql -U postgres -d ai_receptionist -c "CREATE EXTENSION vector;"`

4. **Import errors**
   - Install dependencies: `poetry install`
   - Activate virtual environment: `poetry shell`

## Adding New Tests

When adding new integration tests:

1. Create test files in appropriate subdirectories
2. Use async fixtures from `conftest.py` for database access
3. Add docstrings referencing specific requirements
4. Follow the naming convention: `test_*.py` for files, `test_*` for functions
5. Mark async tests with `@pytest.mark.asyncio`
6. Use descriptive assertion messages

Example:
```python
@pytest.mark.asyncio
async def test_new_feature(db_session: AsyncSession):
    \"\"\"
    Test description.
    
    Validates: Requirement X.Y - Specific requirement
    \"\"\"
    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar() == 1, "Descriptive error message"
```
