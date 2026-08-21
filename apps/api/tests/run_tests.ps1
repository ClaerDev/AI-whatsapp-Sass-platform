# PowerShell script to run integration tests for development environment setup

$ErrorActionPreference = "Stop"

Write-Host "===================================" -ForegroundColor Cyan
Write-Host "AI Receptionist Platform - Integration Tests" -ForegroundColor Cyan
Write-Host "===================================" -ForegroundColor Cyan
Write-Host ""

# Check if Docker is running
try {
    docker info | Out-Null
    Write-Host "✓ Docker is running" -ForegroundColor Green
} catch {
    Write-Host "❌ Docker is not running. Please start Docker Desktop." -ForegroundColor Red
    exit 1
}

# Check if Docker Compose is available
$composeCmd = $null
try {
    docker-compose version | Out-Null
    $composeCmd = "docker-compose"
} catch {
    try {
        docker compose version | Out-Null
        $composeCmd = "docker", "compose"
    } catch {
        Write-Host "❌ Docker Compose not found. Please install Docker Compose." -ForegroundColor Red
        exit 1
    }
}

Write-Host "✓ Docker Compose is available" -ForegroundColor Green

# Navigate to project root
$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$projectRoot = Resolve-Path (Join-Path $scriptDir "..\..\..\..")
Set-Location $projectRoot

# Start PostgreSQL service if not running
Write-Host ""
Write-Host "Starting PostgreSQL service..." -ForegroundColor Yellow
if ($composeCmd -is [array]) {
    & $composeCmd[0] $composeCmd[1] up -d postgres
} else {
    & $composeCmd up -d postgres
}

# Wait for PostgreSQL to be healthy
Write-Host "Waiting for PostgreSQL to be healthy..." -ForegroundColor Yellow
$timeout = 60
$elapsed = 0
$healthy = $false

while ($elapsed -lt $timeout) {
    try {
        if ($composeCmd -is [array]) {
            $status = & $composeCmd[0] $composeCmd[1] ps postgres --format json | ConvertFrom-Json
        } else {
            $status = & $composeCmd ps postgres --format json | ConvertFrom-Json
        }
        
        if ($status.Health -eq "healthy") {
            Write-Host "✓ PostgreSQL is healthy" -ForegroundColor Green
            $healthy = $true
            break
        }
    } catch {
        # Continue waiting
    }
    
    Start-Sleep -Seconds 2
    $elapsed += 2
    Write-Host "." -NoNewline
}

Write-Host ""

if (-not $healthy) {
    Write-Host "❌ PostgreSQL failed to become healthy within $timeout seconds" -ForegroundColor Red
    Write-Host "Logs:" -ForegroundColor Yellow
    if ($composeCmd -is [array]) {
        & $composeCmd[0] $composeCmd[1] logs postgres
    } else {
        & $composeCmd logs postgres
    }
    exit 1
}

# Navigate to API directory
Set-Location (Join-Path $projectRoot "apps\api")

# Check if Poetry is installed
$usePoetry = $false
try {
    poetry --version | Out-Null
    $usePoetry = $true
    Write-Host ""
    Write-Host "Installing dependencies with Poetry..." -ForegroundColor Yellow
    poetry install
} catch {
    Write-Host ""
    Write-Host "❌ Poetry not found. Please install Poetry or use pip to install dependencies." -ForegroundColor Red
    Write-Host "Install Poetry: https://python-poetry.org/docs/#installation" -ForegroundColor Yellow
    exit 1
}

# Run tests
Write-Host ""
Write-Host "===================================" -ForegroundColor Cyan
Write-Host "Running Integration Tests" -ForegroundColor Cyan
Write-Host "===================================" -ForegroundColor Cyan
Write-Host ""

$testExitCode = 0
try {
    if ($usePoetry) {
        poetry run pytest tests\integration\test_environment.py -v --tb=short
    } else {
        pytest tests\integration\test_environment.py -v --tb=short
    }
} catch {
    $testExitCode = $LASTEXITCODE
}

# Print summary
Write-Host ""
Write-Host "===================================" -ForegroundColor Cyan
if ($testExitCode -eq 0) {
    Write-Host "✓ All tests passed!" -ForegroundColor Green
} else {
    Write-Host "❌ Some tests failed. See output above." -ForegroundColor Red
}
Write-Host "===================================" -ForegroundColor Cyan

exit $testExitCode
