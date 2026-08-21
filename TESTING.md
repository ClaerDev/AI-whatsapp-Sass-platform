# Testing Guide

This document describes how to run tests for the AI Receptionist Platform.

## Overview

The platform includes comprehensive test suites to ensure reliability and correctness:

- **Integration Tests**: Validate environment setup, database connectivity, and external service integration
- **Unit Tests**: Test individual components and business logic (coming in future tasks)
- **Property-Based Tests**: Verify invariants like multi-tenancy isolation (coming in future tasks)

## Quick Start

### Prerequisites

1. **Docker Desktop** must be installed and running
2. **Python 3.11+** must be installed
3. **Poetry** (recommended) or pip for dependency management

### Running Environment Setup Tests

These tests validate that your development environment is correctly configured:

```bash
# On Windows (PowerShell)
cd apps/api/tests
.\run_tests.ps1

# On Linux/Mac
cd apps/api/tests
./run_tests.sh
```

Or manually:

```bash
# Start Docker services
docker-compose up -d postgres

# Install dependencies (from apps/api directory)
cd apps/api
poetry install

# Run tests
poetry run pytest tests/integration/test_environment.py -v
```

## Test Categories

### 1. Integration Tests (Task 1.1)

**Location**: `apps/api/tests/integration/test_environment.py`

**Purpose**: Validate development environment setup

**What's Tested**:
- ✅ Docker Compose brings up all required services
- ✅ PostgreSQL 15+ is running and healthy
- ✅ Database accepts connections and queries
- ✅ pgvector extension is installed and functional
- ✅ Vector operations work (create, insert, similarity search)
- ✅ Vector indexing is supported
- ✅ Environment configuration is documented

**Requirements Validated**: 20.2, 3.1, 3.3, 5.3, 15.5

**Running**:
```bash
poetry run pytest tests/integration/test_environment.py -v
```

**Individual test classes**:
```bash
# Docker Compose services
poetry run pytest tests/integration/test_environment.py::TestDockerComposeServices -v

# Database connectivity
poetry run pytest tests/integration/test_environment.py::TestDatabaseConnectivity -v

# pgvector extension
poetry run pytest tests/integration/test_environment.py::TestPgvectorExtension -v

# Environment configuration
poetry run pytest tests/integration/test_environment.py::TestEnvironmentConfiguration -v
```

### 2. Unit Tests (Future Tasks)

Unit tests for service layer, business logic, and utilities will be added in subsequent tasks.

### 3. Property-Based Tests (Future Tasks)

Property-based tests will validate critical invariants:
- Multi-tenancy data isolation (Task 2.4)
- RAG tenant filtering (Task 8.3)
- Vector embedding consistency (Task 8.4)

## Test Structure

```
apps/api/tests/
├── conftest.py                    # Shared fixtures and configuration
├── integration/                   # Integration tests
│   ├── test_environment.py        # Environment setup tests (Task 1.1)
│   └── ...                        # Future integration tests
├── unit/                          # Unit tests (future)
├── property/                      # Property-based tests (future)
├── README.md                      # Detailed test documentation
├── run_tests.sh                   # Bash test runner script
└── run_tests.ps1                  # PowerShell test runner script
```

## Writing New Tests

### Test Naming Conventions

- Test files: `test_*.py`
- Test functions: `test_*`
- Test classes: `Test*`

### Using Fixtures

Common fixtures are available from `conftest.py`:

```python
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

@pytest.mark.asyncio
async def test_something(db_session: AsyncSession):
    """Test description."""
    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar() == 1
```

### Documenting Requirements

Always reference the requirement being validated:

```python
async def test_feature(db_session: AsyncSession):
    """
    Test that feature works correctly.
    
    Validates: Requirement X.Y - Specific requirement description
    """
    # Test implementation
```

### Async Tests

Mark async tests with `@pytest.mark.asyncio`:

```python
@pytest.mark.asyncio
async def test_async_feature(db_session: AsyncSession):
    """Test async functionality."""
    result = await some_async_function()
    assert result is not None
```

## Test Configuration

### Environment Variables

Tests use the following environment variables (with defaults):

- `DATABASE_URL`: Database connection string
  - Default: `postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist`

Override by setting before running tests:

```bash
# Linux/Mac
export DATABASE_URL="postgresql+asyncpg://user:pass@host:port/dbname"

# Windows PowerShell
$env:DATABASE_URL="postgresql+asyncpg://user:pass@host:port/dbname"
```

### pytest Configuration

Configuration is in `pyproject.toml`:

```toml
[tool.pytest.ini_options]
asyncio_mode = "auto"
testpaths = ["tests"]
python_files = ["test_*.py"]
python_classes = ["Test*"]
python_functions = ["test_*"]
```

## Troubleshooting

### Common Issues

#### "Docker is not running"
**Solution**: Start Docker Desktop

#### "Docker Compose not found"
**Solution**: Install Docker Compose or use Docker Desktop (includes Compose V2)

#### "PostgreSQL not healthy"
**Solution**: 
```bash
# Check logs
docker-compose logs postgres

# Restart service
docker-compose restart postgres

# Or full restart
docker-compose down
docker-compose up -d postgres
```

#### "pgvector extension not installed"
**Solution**:
```bash
# Check if init-db.sql ran
docker-compose logs postgres | grep pgvector

# Manually install if needed
docker-compose exec postgres psql -U postgres -d ai_receptionist -c "CREATE EXTENSION vector;"
```

#### "Import errors" / "Module not found"
**Solution**:
```bash
# Install dependencies
cd apps/api
poetry install

# Or activate poetry shell
poetry shell
pytest tests/integration/
```

#### Tests skip with "Docker Compose is not running"
This is expected if Docker services aren't started. The tests gracefully skip instead of failing.

**Solution**: Start services before running tests:
```bash
docker-compose up -d postgres
```

### Getting Help

- Check test output for detailed error messages
- Review test documentation: `apps/api/tests/README.md`
- Check Docker logs: `docker-compose logs`
- Verify environment variables in `.env.example`

## CI/CD Integration

These tests are designed to run in CI/CD pipelines:

```yaml
# Example GitHub Actions workflow
name: Tests

on: [push, pull_request]

jobs:
  test:
    runs-on: ubuntu-latest
    
    services:
      postgres:
        image: pgvector/pgvector:pg15
        env:
          POSTGRES_PASSWORD: postgres
          POSTGRES_DB: ai_receptionist
        options: >-
          --health-cmd pg_isready
          --health-interval 10s
          --health-timeout 5s
          --health-retries 5
    
    steps:
      - uses: actions/checkout@v3
      
      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.11'
      
      - name: Install Poetry
        run: curl -sSL https://install.python-poetry.org | python3 -
      
      - name: Install dependencies
        working-directory: apps/api
        run: poetry install
      
      - name: Run tests
        working-directory: apps/api
        env:
          DATABASE_URL: postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist
        run: poetry run pytest tests/integration/ -v
```

## Test Coverage

Test coverage will be tracked as more tests are added. Current coverage:

- ✅ **Task 1.1**: Environment setup integration tests (100%)
- ⏳ **Task 2.4**: Multi-tenancy property tests (pending)
- ⏳ **Task 8.3**: RAG tenant filtering property tests (pending)
- ⏳ **Task 8.4**: Vector embedding property tests (pending)

Target: 80% code coverage for service layer and business logic (Requirement 20.1)
