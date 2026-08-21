"""Integration tests for database setup and migrations"""

import uuid
from datetime import datetime

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Business, Conversation, Lead, Message, User


@pytest.mark.asyncio
async def test_database_connection(db_session: AsyncSession):
    """Test that database connection works"""
    result = await db_session.execute(text("SELECT 1"))
    assert result.scalar() == 1


@pytest.mark.asyncio
async def test_pgvector_extension_enabled(db_session: AsyncSession):
    """Test that pgvector extension is enabled"""
    result = await db_session.execute(
        text("SELECT * FROM pg_extension WHERE extname = 'vector'")
    )
    extension = result.fetchone()
    assert extension is not None, "pgvector extension should be enabled"


@pytest.mark.asyncio
async def test_create_business(db_session: AsyncSession):
    """Test creating a business record"""
    business = Business(
        name="Test Business",
        whatsapp_phone_number="+1234567890",
        greeting_message="Welcome to our business!",
    )
    
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    # Verify business was created
    assert business.id is not None
    assert business.created_at is not None
    assert business.updated_at is not None
    assert business.name == "Test Business"


@pytest.mark.asyncio
async def test_create_user_with_tenant(db_session: AsyncSession):
    """Test creating a user linked to a business (tenant)"""
    # Create business first
    business = Business(name="Test Business")
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    # Create user linked to business
    user = User(
        tenant_id=business.id,
        email="test@example.com",
        hashed_password="hashedpassword123",
        full_name="Test User",
        role="business_owner",
    )
    
    db_session.add(user)
    await db_session.commit()
    await db_session.refresh(user)
    
    # Verify user was created with correct tenant_id
    assert user.id is not None
    assert user.tenant_id == business.id
    assert user.email == "test@example.com"


@pytest.mark.asyncio
async def test_conversation_with_messages(db_session: AsyncSession):
    """Test creating conversation with messages"""
    # Create business
    business = Business(name="Test Business")
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    # Create conversation
    conversation = Conversation(
        tenant_id=business.id,
        customer_phone_number="+1234567890",
        customer_name="Test Customer",
        status="active",
    )
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)
    
    # Create messages in conversation
    message1 = Message(
        conversation_id=conversation.id,
        sender_type="customer",
        content="Hello, I need help",
        message_type="text",
    )
    message2 = Message(
        conversation_id=conversation.id,
        sender_type="ai",
        content="Hello! How can I help you today?",
        message_type="text",
    )
    
    db_session.add_all([message1, message2])
    await db_session.commit()
    
    # Verify messages were created
    result = await db_session.execute(
        select(Message).where(Message.conversation_id == conversation.id).order_by(Message.created_at)
    )
    messages = result.scalars().all()
    
    assert len(messages) == 2
    assert messages[0].sender_type == "customer"
    assert messages[1].sender_type == "ai"


@pytest.mark.asyncio
async def test_unique_constraint_active_conversation(db_session: AsyncSession):
    """Test that only one active conversation per customer-tenant pair is allowed"""
    # Create business
    business = Business(name="Test Business")
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    # Create first active conversation
    conversation1 = Conversation(
        tenant_id=business.id,
        customer_phone_number="+1234567890",
        status="active",
    )
    db_session.add(conversation1)
    await db_session.commit()
    
    # Try to create second active conversation for same customer-tenant pair
    conversation2 = Conversation(
        tenant_id=business.id,
        customer_phone_number="+1234567890",
        status="active",
    )
    db_session.add(conversation2)
    
    # This should raise an error due to unique constraint
    with pytest.raises(Exception):  # SQLAlchemy will raise IntegrityError
        await db_session.commit()


@pytest.mark.asyncio
async def test_cascade_delete_business(db_session: AsyncSession):
    """Test that deleting a business cascades to related records"""
    # Create business with user and conversation
    business = Business(name="Test Business")
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    user = User(
        tenant_id=business.id,
        email="test@example.com",
        hashed_password="hashed",
    )
    conversation = Conversation(
        tenant_id=business.id,
        customer_phone_number="+1234567890",
    )
    
    db_session.add_all([user, conversation])
    await db_session.commit()
    
    business_id = business.id
    
    # Delete business
    await db_session.delete(business)
    await db_session.commit()
    
    # Verify related records were also deleted
    user_result = await db_session.execute(
        select(User).where(User.tenant_id == business_id)
    )
    assert user_result.scalar() is None
    
    conversation_result = await db_session.execute(
        select(Conversation).where(Conversation.tenant_id == business_id)
    )
    assert conversation_result.scalar() is None


@pytest.mark.asyncio
async def test_lead_unique_per_tenant_phone(db_session: AsyncSession):
    """Test that lead is unique per tenant-phone combination"""
    # Create business
    business = Business(name="Test Business")
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    
    # Create first lead
    lead1 = Lead(
        tenant_id=business.id,
        customer_phone="+1234567890",
        customer_name="Test Customer",
        qualification_status="new",
    )
    db_session.add(lead1)
    await db_session.commit()
    
    # Try to create duplicate lead for same tenant-phone
    lead2 = Lead(
        tenant_id=business.id,
        customer_phone="+1234567890",
        customer_name="Test Customer 2",
        qualification_status="qualified",
    )
    db_session.add(lead2)
    
    # This should raise an error due to unique constraint
    with pytest.raises(Exception):  # SQLAlchemy will raise IntegrityError
        await db_session.commit()


@pytest.mark.asyncio
async def test_all_tables_exist(db_session: AsyncSession):
    """Test that all expected tables exist in database"""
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
            text(f"SELECT to_regclass('public.{table_name}')")
        )
        table_exists = result.scalar() is not None
        assert table_exists, f"Table {table_name} should exist"


@pytest.mark.asyncio
async def test_indexes_exist(db_session: AsyncSession):
    """Test that important indexes exist"""
    # Check for tenant_id indexes (critical for multi-tenancy performance)
    result = await db_session.execute(
        text("""
            SELECT tablename, indexname 
            FROM pg_indexes 
            WHERE indexname LIKE '%tenant%'
        """)
    )
    indexes = result.fetchall()
    
    # Should have multiple tenant indexes across different tables
    assert len(indexes) > 0, "Should have tenant_id indexes for multi-tenancy"
    
    # Check that vector index exists
    result = await db_session.execute(
        text("""
            SELECT indexname 
            FROM pg_indexes 
            WHERE tablename = 'vector_embeddings' 
            AND indexname LIKE '%embedding%'
        """)
    )
    vector_index = result.fetchone()
    assert vector_index is not None, "Should have pgvector index on embeddings"
