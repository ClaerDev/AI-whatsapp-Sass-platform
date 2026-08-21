#!/usr/bin/env python
"""
Initialize database with Alembic migrations.
This script checks if the database exists, creates it if needed, and runs migrations.
"""

import asyncio
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def database_exists(engine, db_name: str) -> bool:
    """Check if database exists"""
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT 1 FROM pg_database WHERE datname = :db_name"
                ),
                {"db_name": db_name}
            )
            return result.scalar() is not None
    except Exception:
        return False


async def create_database(admin_engine, db_name: str):
    """Create database if it doesn't exist"""
    async with admin_engine.connect() as conn:
        await conn.execution_options(isolation_level="AUTOCOMMIT")
        await conn.execute(text(f'CREATE DATABASE "{db_name}"'))
        print(f"✓ Database '{db_name}' created successfully")


async def init_database():
    """Initialize database and run migrations"""
    
    # Configuration
    db_user = "postgres"
    db_password = "postgres"
    db_host = "localhost"
    db_port = "5432"
    db_name = "ai_receptionist"
    
    # Admin connection URL (connect to postgres database to create new database)
    admin_url = f"postgresql+asyncpg://{db_user}:{db_password}@{db_host}:{db_port}/postgres"
    
    # Target database URL
    db_url = f"postgresql+asyncpg://{db_user}:{db_password}@{db_host}:{db_port}/{db_name}"
    
    print("=" * 80)
    print("Database Initialization")
    print("=" * 80)
    print(f"\nTarget Database: {db_name}")
    print(f"Host: {db_host}:{db_port}")
    print(f"User: {db_user}")
    
    try:
        # Step 1: Check if database exists, create if not
        print("\n[1/4] Checking if database exists...")
        admin_engine = create_async_engine(admin_url, isolation_level="AUTOCOMMIT")
        
        exists = await database_exists(admin_engine, db_name)
        
        if exists:
            print(f"   ✓ Database '{db_name}' already exists")
        else:
            print(f"   Database '{db_name}' does not exist, creating...")
            await create_database(admin_engine, db_name)
        
        await admin_engine.dispose()
        
        # Step 2: Test connection to target database
        print("\n[2/4] Testing connection to database...")
        engine = create_async_engine(db_url)
        
        async with engine.begin() as conn:
            result = await conn.execute(text("SELECT version()"))
            version = result.scalar()
            print(f"   ✓ Connected successfully")
            print(f"   PostgreSQL version: {version[:50]}...")
        
        await engine.dispose()
        
        # Step 3: Run Alembic migrations
        print("\n[3/4] Running Alembic migrations...")
        
        # Get project paths
        project_root = Path(__file__).parent.parent
        
        # Configure Alembic
        alembic_cfg = Config(str(project_root / "alembic.ini"))
        alembic_cfg.set_main_option("script_location", str(project_root / "alembic"))
        alembic_cfg.set_main_option("sqlalchemy.url", db_url)
        
        # Run migrations
        command.upgrade(alembic_cfg, "head")
        print("   ✓ Migrations applied successfully")
        
        # Step 4: Verify schema
        print("\n[4/4] Verifying database schema...")
        engine = create_async_engine(db_url)
        
        async with engine.begin() as conn:
            # Check pgvector extension
            result = await conn.execute(
                text("SELECT * FROM pg_extension WHERE extname = 'vector'")
            )
            if result.fetchone():
                print("   ✓ pgvector extension enabled")
            else:
                print("   ✗ pgvector extension NOT enabled")
                sys.exit(1)
            
            # Check tables
            result = await conn.execute(
                text(
                    """
                    SELECT table_name 
                    FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name != 'alembic_version'
                    ORDER BY table_name
                    """
                )
            )
            tables = [row[0] for row in result.fetchall()]
            
            expected_tables = [
                "appointments",
                "businesses",
                "conversations",
                "knowledge_documents",
                "leads",
                "messages",
                "users",
                "vector_embeddings",
            ]
            
            print(f"   Tables found: {len(tables)}")
            for table in expected_tables:
                if table in tables:
                    print(f"   ✓ {table}")
                else:
                    print(f"   ✗ {table} (MISSING)")
                    sys.exit(1)
        
        await engine.dispose()
        
        print("\n" + "=" * 80)
        print("✓ DATABASE INITIALIZATION COMPLETED SUCCESSFULLY")
        print("=" * 80)
        print(f"\nYou can now start the API server:")
        print("  uvicorn app.main:app --reload")
        
    except Exception as e:
        print(f"\n✗ ERROR: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    asyncio.run(init_database())
