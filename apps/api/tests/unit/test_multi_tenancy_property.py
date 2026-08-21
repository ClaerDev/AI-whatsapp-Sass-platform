"""Property-based tests for multi-tenancy data isolation

**Validates: Requirements 1.1, 1.2, 20.3**

These property tests use Hypothesis to generate arbitrary test data and verify
that tenant isolation is maintained across all queries and operations.
"""

import pytest

# These tests require a live PostgreSQL database (integration-level).
# Mark them as skipped when running in an environment without a DB.
pytestmark = pytest.mark.skip(reason="Requires live PostgreSQL database (integration test)")

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, strategies as st, settings, assume, HealthCheck
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Business,
    User,
    Conversation,
    Message,
    Lead,
    Appointment,
    KnowledgeDocument,
    VectorEmbedding,
)


# Custom Hypothesis strategies for generating test data
@st.composite
def business_strategy(draw):
    """Generate a Business instance with random data"""
    return Business(
        id=draw(st.uuids()),
        name=draw(st.text(min_size=1, max_size=100)),
        whatsapp_phone_number=draw(st.none() | st.from_regex(r'\+[0-9]{10,15}', fullmatch=True)),
        ai_configuration=draw(st.none() | st.dictionaries(st.text(min_size=1, max_size=20), st.text(max_size=50), max_size=5)),
        business_hours=draw(st.none() | st.dictionaries(st.text(min_size=1, max_size=10), st.text(max_size=20), max_size=7)),
        greeting_message=draw(st.none() | st.text(max_size=500)),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def user_strategy(draw, tenant_id: uuid.UUID):
    """Generate a User instance for a specific tenant"""
    return User(
        id=draw(st.uuids()),
        tenant_id=tenant_id,
        email=draw(st.emails()),
        hashed_password=draw(st.text(min_size=60, max_size=60)),
        full_name=draw(st.none() | st.text(min_size=1, max_size=100)),
        role=draw(st.sampled_from(['business_owner', 'business_staff', 'admin'])),
        is_active=draw(st.booleans()),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def conversation_strategy(draw, tenant_id: uuid.UUID):
    """Generate a Conversation instance for a specific tenant"""
    return Conversation(
        id=draw(st.uuids()),
        tenant_id=tenant_id,
        customer_phone_number=draw(st.from_regex(r'\+[0-9]{10,15}', fullmatch=True)),
        customer_name=draw(st.none() | st.text(min_size=1, max_size=100)),
        status=draw(st.sampled_from(['active', 'waiting_for_human', 'resolved', 'archived'])),
        last_message_at=draw(st.none() | st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2030, 1, 1))),
        archived_at=draw(st.none() | st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2030, 1, 1))),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def lead_strategy(draw, tenant_id: uuid.UUID, conversation_id: uuid.UUID | None = None):
    """Generate a Lead instance for a specific tenant"""
    return Lead(
        id=draw(st.uuids()),
        tenant_id=tenant_id,
        conversation_id=conversation_id,
        customer_name=draw(st.none() | st.text(min_size=1, max_size=100)),
        customer_phone=draw(st.from_regex(r'\+[0-9]{10,15}', fullmatch=True)),
        customer_email=draw(st.none() | st.emails()),
        service_interest=draw(st.none() | st.text(max_size=500)),
        qualification_status=draw(st.sampled_from(['new', 'qualified', 'contacted', 'converted', 'lost'])),
        notes=draw(st.none() | st.text(max_size=1000)),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def appointment_strategy(draw, tenant_id: uuid.UUID):
    """Generate an Appointment instance for a specific tenant"""
    start_time = draw(st.datetimes(min_value=datetime(2024, 1, 1), max_value=datetime(2025, 1, 1)))
    end_time = start_time + timedelta(hours=draw(st.integers(min_value=1, max_value=4)))
    
    return Appointment(
        id=draw(st.uuids()),
        tenant_id=tenant_id,
        customer_name=draw(st.text(min_size=1, max_size=100)),
        customer_phone=draw(st.from_regex(r'\+[0-9]{10,15}', fullmatch=True)),
        customer_email=draw(st.none() | st.emails()),
        service_type=draw(st.none() | st.text(min_size=1, max_size=100)),
        start_time=start_time,
        end_time=end_time,
        status=draw(st.sampled_from(['pending', 'confirmed', 'completed', 'canceled', 'rescheduled'])),
        calendar_event_id=draw(st.none() | st.text(min_size=10, max_size=50)),
        notes=draw(st.none() | st.text(max_size=1000)),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def knowledge_document_strategy(draw, tenant_id: uuid.UUID):
    """Generate a KnowledgeDocument instance for a specific tenant"""
    return KnowledgeDocument(
        id=draw(st.uuids()),
        tenant_id=tenant_id,
        title=draw(st.text(min_size=1, max_size=255)),
        content=draw(st.text(min_size=10, max_size=5000)),
        file_type=draw(st.none() | st.sampled_from(['pdf', 'txt', 'docx', 'md'])),
        file_size=draw(st.none() | st.integers(min_value=1, max_value=10485760)),
        chunk_count=draw(st.integers(min_value=0, max_value=100)),
        processing_status=draw(st.sampled_from(['pending', 'processing', 'completed', 'failed'])),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


# Property Tests

@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_users_t1=st.integers(min_value=1, max_value=5),
    num_users_t2=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_user_queries_never_cross_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_users_t1: int,
    num_users_t2: int,
):
    """
    **Property 1: Tenant isolation in User queries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given two different tenants with arbitrary users,
    When querying users for tenant 1,
    Then no users from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Generate and add users for tenant 1
    tenant1_users = []
    for _ in range(num_users_t1):
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            email=f"user{uuid.uuid4()}@tenant1.com",
            hashed_password="x" * 60,
            role="business_owner",
            is_active=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant1_users.append(user)
        db_session.add(user)
    
    # Generate and add users for tenant 2
    tenant2_users = []
    for _ in range(num_users_t2):
        user = User(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            email=f"user{uuid.uuid4()}@tenant2.com",
            hashed_password="x" * 60,
            role="business_owner",
            is_active=True,
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant2_users.append(user)
        db_session.add(user)
    
    await db_session.flush()
    
    # Query users for tenant 1
    stmt = select(User).where(User.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_users = result.scalars().all()
    
    # Verify all fetched users belong to tenant 1
    assert len(fetched_users) == num_users_t1, "Should fetch correct number of users for tenant 1"
    assert all(user.tenant_id == tenant1_data.id for user in fetched_users), \
        "All fetched users should belong to tenant 1"
    
    # Verify no users from tenant 2 are returned
    tenant2_ids = {user.id for user in tenant2_users}
    fetched_ids = {user.id for user in fetched_users}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Query for tenant 1 should never return tenant 2 users"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_conversations_t1=st.integers(min_value=1, max_value=5),
    num_conversations_t2=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_conversation_queries_never_cross_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_conversations_t1: int,
    num_conversations_t2: int,
):
    """
    **Property 1: Tenant isolation in Conversation queries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given two different tenants with arbitrary conversations,
    When querying conversations for tenant 1,
    Then no conversations from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Generate and add conversations for tenant 1
    tenant1_conversations = []
    for i in range(num_conversations_t1):
        conv = Conversation(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            customer_phone_number=f"+1234567{i:04d}",
            status="active",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant1_conversations.append(conv)
        db_session.add(conv)
    
    # Generate and add conversations for tenant 2
    tenant2_conversations = []
    for i in range(num_conversations_t2):
        conv = Conversation(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            customer_phone_number=f"+9876543{i:04d}",
            status="active",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant2_conversations.append(conv)
        db_session.add(conv)
    
    await db_session.flush()
    
    # Query conversations for tenant 1
    stmt = select(Conversation).where(Conversation.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_conversations = result.scalars().all()
    
    # Verify all fetched conversations belong to tenant 1
    assert len(fetched_conversations) == num_conversations_t1, \
        "Should fetch correct number of conversations for tenant 1"
    assert all(conv.tenant_id == tenant1_data.id for conv in fetched_conversations), \
        "All fetched conversations should belong to tenant 1"
    
    # Verify no conversations from tenant 2 are returned
    tenant2_ids = {conv.id for conv in tenant2_conversations}
    fetched_ids = {conv.id for conv in fetched_conversations}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Query for tenant 1 should never return tenant 2 conversations"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_leads_t1=st.integers(min_value=1, max_value=5),
    num_leads_t2=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_lead_queries_never_cross_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_leads_t1: int,
    num_leads_t2: int,
):
    """
    **Property 1: Tenant isolation in Lead queries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given two different tenants with arbitrary leads,
    When querying leads for tenant 1,
    Then no leads from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Generate and add leads for tenant 1
    tenant1_leads = []
    for i in range(num_leads_t1):
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            customer_phone=f"+1234567{i:04d}",
            qualification_status="new",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant1_leads.append(lead)
        db_session.add(lead)
    
    # Generate and add leads for tenant 2
    tenant2_leads = []
    for i in range(num_leads_t2):
        lead = Lead(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            customer_phone=f"+9876543{i:04d}",
            qualification_status="new",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant2_leads.append(lead)
        db_session.add(lead)
    
    await db_session.flush()
    
    # Query leads for tenant 1
    stmt = select(Lead).where(Lead.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_leads = result.scalars().all()
    
    # Verify all fetched leads belong to tenant 1
    assert len(fetched_leads) == num_leads_t1, "Should fetch correct number of leads for tenant 1"
    assert all(lead.tenant_id == tenant1_data.id for lead in fetched_leads), \
        "All fetched leads should belong to tenant 1"
    
    # Verify no leads from tenant 2 are returned
    tenant2_ids = {lead.id for lead in tenant2_leads}
    fetched_ids = {lead.id for lead in fetched_leads}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Query for tenant 1 should never return tenant 2 leads"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_appointments_t1=st.integers(min_value=1, max_value=5),
    num_appointments_t2=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_appointment_queries_never_cross_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_appointments_t1: int,
    num_appointments_t2: int,
):
    """
    **Property 1: Tenant isolation in Appointment queries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given two different tenants with arbitrary appointments,
    When querying appointments for tenant 1,
    Then no appointments from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Generate and add appointments for tenant 1
    tenant1_appointments = []
    for i in range(num_appointments_t1):
        appt = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            customer_name=f"Customer {i}",
            customer_phone=f"+1234567{i:04d}",
            start_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i),
            end_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i, hours=1),
            status="pending",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant1_appointments.append(appt)
        db_session.add(appt)
    
    # Generate and add appointments for tenant 2
    tenant2_appointments = []
    for i in range(num_appointments_t2):
        appt = Appointment(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            customer_name=f"Customer {i}",
            customer_phone=f"+9876543{i:04d}",
            start_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i),
            end_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i, hours=1),
            status="pending",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant2_appointments.append(appt)
        db_session.add(appt)
    
    await db_session.flush()
    
    # Query appointments for tenant 1
    stmt = select(Appointment).where(Appointment.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_appointments = result.scalars().all()
    
    # Verify all fetched appointments belong to tenant 1
    assert len(fetched_appointments) == num_appointments_t1, \
        "Should fetch correct number of appointments for tenant 1"
    assert all(appt.tenant_id == tenant1_data.id for appt in fetched_appointments), \
        "All fetched appointments should belong to tenant 1"
    
    # Verify no appointments from tenant 2 are returned
    tenant2_ids = {appt.id for appt in tenant2_appointments}
    fetched_ids = {appt.id for appt in fetched_appointments}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Query for tenant 1 should never return tenant 2 appointments"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_docs_t1=st.integers(min_value=1, max_value=5),
    num_docs_t2=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_knowledge_document_queries_never_cross_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_docs_t1: int,
    num_docs_t2: int,
):
    """
    **Property 1: Tenant isolation in KnowledgeDocument queries**
    **Validates: Requirements 1.1, 1.2, 1.3, 20.3**
    
    Given two different tenants with arbitrary knowledge documents,
    When querying documents for tenant 1,
    Then no documents from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Generate and add documents for tenant 1
    tenant1_docs = []
    for i in range(num_docs_t1):
        doc = KnowledgeDocument(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            title=f"Document {i}",
            content=f"Content for document {i}",
            processing_status="completed",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant1_docs.append(doc)
        db_session.add(doc)
    
    # Generate and add documents for tenant 2
    tenant2_docs = []
    for i in range(num_docs_t2):
        doc = KnowledgeDocument(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            title=f"Document {i}",
            content=f"Content for document {i}",
            processing_status="completed",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        tenant2_docs.append(doc)
        db_session.add(doc)
    
    await db_session.flush()
    
    # Query documents for tenant 1
    stmt = select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_docs = result.scalars().all()
    
    # Verify all fetched documents belong to tenant 1
    assert len(fetched_docs) == num_docs_t1, \
        "Should fetch correct number of documents for tenant 1"
    assert all(doc.tenant_id == tenant1_data.id for doc in fetched_docs), \
        "All fetched documents should belong to tenant 1"
    
    # Verify no documents from tenant 2 are returned
    tenant2_ids = {doc.id for doc in tenant2_docs}
    fetched_ids = {doc.id for doc in fetched_docs}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Query for tenant 1 should never return tenant 2 documents"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_cross_tenant_foreign_key_integrity(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
):
    """
    **Property 1: Foreign key relationships respect tenant boundaries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given two different tenants,
    When creating related entities (conversation -> message),
    Then all related entities should belong to the same tenant.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Create conversation for tenant 1
    conversation = Conversation(
        id=uuid.uuid4(),
        tenant_id=tenant1_data.id,
        customer_phone_number="+12345678901",
        status="active",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(conversation)
    await db_session.flush()
    
    # Create message for the conversation
    message = Message(
        id=uuid.uuid4(),
        conversation_id=conversation.id,
        sender_type="customer",
        content="Test message",
        message_type="text",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(message)
    await db_session.flush()
    
    # Query messages through conversation relationship
    stmt = select(Conversation).where(Conversation.id == conversation.id)
    result = await db_session.execute(stmt)
    fetched_conversation = result.scalar_one()
    
    # Verify conversation belongs to tenant 1
    assert fetched_conversation.tenant_id == tenant1_data.id, \
        "Conversation should belong to tenant 1"
    
    # Verify all messages belong to the conversation (and implicitly to tenant 1)
    assert len(fetched_conversation.messages) == 1, "Should have one message"
    assert fetched_conversation.messages[0].conversation_id == conversation.id, \
        "Message should be linked to the correct conversation"
    
    # Query all messages and verify none cross tenant boundaries
    all_messages_stmt = select(Message).join(Conversation).where(
        Conversation.tenant_id == tenant1_data.id
    )
    all_messages_result = await db_session.execute(all_messages_stmt)
    all_messages = all_messages_result.scalars().all()
    
    assert len(all_messages) == 1, "Should only find messages for tenant 1"
    assert all_messages[0].id == message.id, "Should find the correct message"
