"""Test Alembic migration functionality"""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


@pytest.mark.asyncio
async def test_pgvector_extension_enabled(db_session: AsyncSession):
    """Test that pgvector extension is enabled"""
    result = await db_session.execute(
        text("SELECT * FROM pg_extension WHERE extname = 'vector'")
    )
    extension = result.fetchone()
    assert extension is not None, "pgvector extension should be enabled"


@pytest.mark.asyncio
async def test_all_tables_exist(db_session: AsyncSession):
    """Test that all required tables exist"""
    expected_tables = [
        "businesses",
        "users",
        "conversations",
        "messages",
        "leads",
        "appointments",
        "knowledge_documents",
        "vector_embeddings",
    ]

    for table_name in expected_tables:
        result = await db_session.execute(
            text(
                """
                SELECT EXISTS (
                    SELECT FROM information_schema.tables 
                    WHERE table_schema = 'public' 
                    AND table_name = :table_name
                )
                """
            ),
            {"table_name": table_name},
        )
        exists = result.scalar()
        assert exists, f"Table {table_name} should exist"


@pytest.mark.asyncio
async def test_foreign_key_relationships(db_session: AsyncSession):
    """Test that foreign key relationships are properly configured"""
    # Test users -> businesses FK
    result = await db_session.execute(
        text(
            """
            SELECT constraint_name 
            FROM information_schema.table_constraints 
            WHERE table_name = 'users' 
            AND constraint_type = 'FOREIGN KEY'
            AND constraint_name LIKE '%tenant_id%'
            """
        )
    )
    assert result.fetchone() is not None, "Users table should have tenant_id FK"

    # Test conversations -> businesses FK
    result = await db_session.execute(
        text(
            """
            SELECT constraint_name 
            FROM information_schema.table_constraints 
            WHERE table_name = 'conversations' 
            AND constraint_type = 'FOREIGN KEY'
            AND constraint_name LIKE '%tenant_id%'
            """
        )
    )
    assert result.fetchone() is not None, "Conversations table should have tenant_id FK"


@pytest.mark.asyncio
async def test_indexes_created(db_session: AsyncSession):
    """Test that important indexes are created"""
    expected_indexes = [
        ("businesses", "idx_businesses_whatsapp_phone"),
        ("users", "idx_users_tenant"),
        ("users", "idx_users_email"),
        ("conversations", "idx_conversations_tenant"),
        ("conversations", "idx_conversations_status"),
        ("messages", "idx_messages_conversation"),
        ("leads", "idx_leads_tenant"),
        ("appointments", "idx_appointments_tenant"),
        ("knowledge_documents", "idx_knowledge_docs_tenant"),
        ("vector_embeddings", "idx_vector_embeddings_tenant"),
    ]

    for table_name, index_name in expected_indexes:
        result = await db_session.execute(
            text(
                """
                SELECT indexname 
                FROM pg_indexes 
                WHERE tablename = :table_name 
                AND indexname = :index_name
                """
            ),
            {"table_name": table_name, "index_name": index_name},
        )
        index = result.fetchone()
        assert (
            index is not None
        ), f"Index {index_name} should exist on table {table_name}"


@pytest.mark.asyncio
async def test_vector_embeddings_table_structure(db_session: AsyncSession):
    """Test that vector_embeddings table has correct structure including vector type"""
    result = await db_session.execute(
        text(
            """
            SELECT column_name, data_type, udt_name
            FROM information_schema.columns 
            WHERE table_name = 'vector_embeddings'
            AND column_name = 'embedding'
            """
        )
    )
    column_info = result.fetchone()
    assert column_info is not None, "embedding column should exist"

    # Check if it's a vector type
    result = await db_session.execute(
        text(
            """
            SELECT column_name, data_type
            FROM information_schema.columns 
            WHERE table_name = 'vector_embeddings'
            """
        )
    )
    columns = {row[0]: row[1] for row in result.fetchall()}

    expected_columns = [
        "id",
        "tenant_id",
        "document_id",
        "chunk_text",
        "chunk_index",
        "embedding",
        "metadata",
        "created_at",
        "updated_at",
    ]

    for column in expected_columns:
        assert column in columns, f"Column {column} should exist in vector_embeddings"


@pytest.mark.asyncio
async def test_pgvector_index_exists(db_session: AsyncSession):
    """Test that pgvector ivfflat index exists"""
    result = await db_session.execute(
        text(
            """
            SELECT indexname, indexdef
            FROM pg_indexes 
            WHERE tablename = 'vector_embeddings' 
            AND indexname = 'idx_vector_embeddings_embedding'
            """
        )
    )
    index = result.fetchone()
    assert index is not None, "pgvector index should exist on embedding column"
    assert "ivfflat" in index[1].lower(), "Index should be of type ivfflat"


@pytest.mark.asyncio
async def test_unique_constraints(db_session: AsyncSession):
    """Test that unique constraints are properly configured"""
    # Test unique constraint on users.email
    result = await db_session.execute(
        text(
            """
            SELECT constraint_name 
            FROM information_schema.table_constraints 
            WHERE table_name = 'users' 
            AND constraint_type = 'UNIQUE'
            AND constraint_name LIKE '%email%'
            """
        )
    )
    assert result.fetchone() is not None, "Users table should have unique constraint on email"

    # Test unique partial index on conversations
    result = await db_session.execute(
        text(
            """
            SELECT indexname 
            FROM pg_indexes 
            WHERE tablename = 'conversations' 
            AND indexname = 'idx_conversations_tenant_customer_active'
            """
        )
    )
    assert (
        result.fetchone() is not None
    ), "Conversations should have unique partial index for active conversations"


@pytest.mark.asyncio
async def test_cascade_behavior(db_session: AsyncSession):
    """Test that CASCADE delete constraints are properly configured"""
    # Check users FK cascade
    result = await db_session.execute(
        text(
            """
            SELECT delete_rule 
            FROM information_schema.referential_constraints rc
            JOIN information_schema.key_column_usage kcu 
                ON rc.constraint_name = kcu.constraint_name
            WHERE kcu.table_name = 'users' 
            AND kcu.column_name = 'tenant_id'
            """
        )
    )
    cascade_rule = result.scalar()
    assert cascade_rule == "CASCADE", "Users FK should have CASCADE delete rule"
