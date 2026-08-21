#!/usr/bin/env python
"""
Script to test Alembic migration up and down operations.
This validates that migrations can be applied and reverted successfully.
"""

import asyncio
import sys
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine


async def test_migration_operations():
    """Test migration upgrade and downgrade operations"""

    # Get project root
    project_root = Path(__file__).parent

    # Configure Alembic
    alembic_cfg = Config(str(project_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(project_root / "alembic"))

    # Database URL
    database_url = "postgresql+asyncpg://postgres:postgres@localhost:5432/ai_receptionist_test"

    print("=" * 80)
    print("Testing Alembic Migration Operations")
    print("=" * 80)
    print(f"\nDatabase URL: {database_url}")

    # Create async engine for verification
    engine = create_async_engine(database_url, echo=False)

    try:
        # Step 1: Check current database state
        print("\n[1/5] Checking initial database state...")
        async with engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT COUNT(*) 
                    FROM information_schema.tables 
                    WHERE table_schema = 'public'
                    """
                )
            )
            initial_table_count = result.scalar()
            print(f"   Initial table count: {initial_table_count}")

        # Step 2: Apply migration (upgrade)
        print("\n[2/5] Applying migration (alembic upgrade head)...")
        command.upgrade(alembic_cfg, "head")
        print("   ✓ Migration applied successfully")

        # Step 3: Verify tables were created
        print("\n[3/5] Verifying tables were created...")
        async with engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT table_name 
                    FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    ORDER BY table_name
                    """
                )
            )
            tables = [row[0] for row in result.fetchall()]

            expected_tables = [
                "alembic_version",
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
            for table in tables:
                if table in expected_tables:
                    print(f"   ✓ {table}")
                else:
                    print(f"   ? {table} (unexpected)")

            missing_tables = set(expected_tables) - set(tables)
            if missing_tables:
                print(f"\n   ✗ Missing tables: {missing_tables}")
                sys.exit(1)

        # Step 4: Verify pgvector extension
        print("\n[4/5] Verifying pgvector extension...")
        async with engine.begin() as conn:
            result = await conn.execute(
                text("SELECT * FROM pg_extension WHERE extname = 'vector'")
            )
            extension = result.fetchone()
            if extension:
                print("   ✓ pgvector extension is enabled")
            else:
                print("   ✗ pgvector extension is NOT enabled")
                sys.exit(1)

        # Step 5: Test downgrade
        print("\n[5/5] Testing migration downgrade (alembic downgrade base)...")
        command.downgrade(alembic_cfg, "base")
        print("   ✓ Migration downgraded successfully")

        # Verify tables were removed
        async with engine.begin() as conn:
            result = await conn.execute(
                text(
                    """
                    SELECT COUNT(*) 
                    FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name != 'alembic_version'
                    """
                )
            )
            final_table_count = result.scalar()
            print(f"   Tables remaining (excluding alembic_version): {final_table_count}")

            if final_table_count == 0:
                print("   ✓ All tables removed successfully")
            else:
                result = await conn.execute(
                    text(
                        """
                        SELECT table_name 
                        FROM information_schema.tables 
                        WHERE table_schema = 'public' 
                        AND table_name != 'alembic_version'
                        """
                    )
                )
                remaining = [row[0] for row in result.fetchall()]
                print(f"   ✗ Tables still exist: {remaining}")
                sys.exit(1)

        # Reapply migration for future tests
        print("\n[Final] Re-applying migration for future tests...")
        command.upgrade(alembic_cfg, "head")
        print("   ✓ Migration re-applied")

        print("\n" + "=" * 80)
        print("✓ ALL MIGRATION TESTS PASSED")
        print("=" * 80)

    except Exception as e:
        print(f"\n✗ ERROR: {e}")
        import traceback

        traceback.print_exc()
        sys.exit(1)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(test_migration_operations())
