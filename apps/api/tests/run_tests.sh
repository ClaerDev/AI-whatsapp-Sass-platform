#!/bin/bash
# Script to run integration tests for development environment setup

set -e

echo "==================================="
echo "AI Receptionist Platform - Integration Tests"
echo "==================================="
echo ""

# Check if Docker is running
if ! docker info > /dev/null 2>&1; then
    echo "❌ Docker is not running. Please start Docker Desktop."
    exit 1
fi

echo "✓ Docker is running"

# Check if Docker Compose is available
if command -v docker-compose &> /dev/null; then
    COMPOSE_CMD="docker-compose"
elif docker compose version &> /dev/null; then
    COMPOSE_CMD="docker compose"
else
    echo "❌ Docker Compose not found. Please install Docker Compose."
    exit 1
fi

echo "✓ Docker Compose is available"

# Navigate to project root
cd "$(dirname "$0")/../../.."

# Start PostgreSQL service if not running
echo ""
echo "Starting PostgreSQL service..."
$COMPOSE_CMD up -d postgres

# Wait for PostgreSQL to be healthy
echo "Waiting for PostgreSQL to be healthy..."
timeout=60
elapsed=0
while [ $elapsed -lt $timeout ]; do
    if $COMPOSE_CMD ps postgres | grep -q "healthy"; then
        echo "✓ PostgreSQL is healthy"
        break
    fi
    sleep 2
    elapsed=$((elapsed + 2))
    echo -n "."
done

if [ $elapsed -ge $timeout ]; then
    echo ""
    echo "❌ PostgreSQL failed to become healthy within $timeout seconds"
    echo "Logs:"
    $COMPOSE_CMD logs postgres
    exit 1
fi

# Navigate to API directory
cd apps/api

# Check if Poetry is installed
if ! command -v poetry &> /dev/null; then
    echo ""
    echo "❌ Poetry not found. Installing dependencies with pip..."
    pip install -r requirements.txt 2>/dev/null || pip install pytest pytest-asyncio sqlalchemy asyncpg httpx
else
    echo ""
    echo "Installing dependencies with Poetry..."
    poetry install --only main,dev
fi

# Run tests
echo ""
echo "==================================="
echo "Running Integration Tests"
echo "==================================="
echo ""

if command -v poetry &> /dev/null; then
    poetry run pytest tests/integration/test_environment.py -v --tb=short
else
    pytest tests/integration/test_environment.py -v --tb=short
fi

TEST_EXIT_CODE=$?

# Print summary
echo ""
echo "==================================="
if [ $TEST_EXIT_CODE -eq 0 ]; then
    echo "✓ All tests passed!"
else
    echo "❌ Some tests failed. See output above."
fi
echo "==================================="

exit $TEST_EXIT_CODE
