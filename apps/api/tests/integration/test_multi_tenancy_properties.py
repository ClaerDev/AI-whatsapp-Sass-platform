"""
Property-based tests for multi-tenancy data isolation.

**Validates: Requirements 1.1, 1.2, 20.3**

These tests use Hypothesis to generate arbitrary tenant IDs and verify
that queries never return cross-tenant data. This ensures complete data
isolation between businesses at the database level.
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, strategies as st, settings, assume
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.knowledge_document import KnowledgeDocument
from app.models.lead import Lead
from app.models.message import Message
from app.models.user import User
from app.models.vector_embedding import VectorEmbedding


# Hypothesis strategies for generating test data
@st.composite
def tenant_data(draw):
    """Generate arbitrary tenant IDs and test data"""
    tenant_count = draw(st.integers(min_value=2, max_value=4))
    tenants = [uuid.uuid4() for _ in range(tenant_count)]
    query_tenant = draw(st.sampled_from(tenants))
    return tenants, query_tenant


@st.composite
def phone_number(draw):
    """Generate valid phone numbers"""
    area_code = draw(st.integers(min_value=100, max_value=999))
    prefix = draw(st.integers(min_value=100, max_value=999))
    line = draw(st.integers(min_value=1000, max_value=9999))
    return f"+1{area_code}{prefix}{line}"


@st.composite
def email_address(draw):
    """Generate valid email addresses"""
    username = draw(st.text(alphabet=st.characters(min_codepoint=97, max_codepoint=122), min_size=5, max_size=10))
    domain = draw(st.sampled_from(["example.com", "test.com", "demo.org"]))
    return f"{username}@{domain}"


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_user_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Tenant isolation in user queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with users,
    When querying users filtered by tenant_id,
    Then only users belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Create businesses for each tenant
    businesses = []
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
        businesses.append(business)
    
    await db_session.commit()
    
    # Create users for each tenant
    user_count = 0
    expected_users_for_query_tenant = 0
    
    for tenant_id in tenants:
        # Create 1-3 users per tenant
        for i in range(1, 4):
            user = User(
                tenant_id=tenant_id,
                email=f"user{user_count}@test.com",
                hashed_password="hashed_password",
                full_name=f"User {user_count}",
                role="business_owner",
            )
            db_session.add(user)
            user_count += 1
            
            if tenant_id == query_tenant:
                expected_users_for_query_tenant += 1
    
    await db_session.commit()
    
    # Query users for a specific tenant
    result = await db_session.execute(
        select(User).where(User.tenant_id == query_tenant)
    )
    users = result.scalars().all()
    
    # Verify tenant isolation
    assert len(users) == expected_users_for_query_tenant
    assert all(user.tenant_id == query_tenant for user in users)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(user.tenant_id != other_tenant for user in users)


@pytest.mark.asyncio
@given(data=tenant_data(), phones=st.lists(phone_number(), min_size=2, max_size=5))
@settings(max_examples=10, deadline=5000)
async def test_conversation_tenant_isolation(db_session: AsyncSession, data, phones):
    """
    Property 1: Tenant isolation in conversation queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with conversations,
    When querying conversations filtered by tenant_id,
    Then only conversations belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Ensure unique phone numbers
    phones = list(set(phones))
    assume(len(phones) >= 2)
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create conversations for each tenant
    expected_conversations = 0
    
    for i, tenant_id in enumerate(tenants):
        # Create 1-2 conversations per tenant
        for j, phone in enumerate(phones[:2]):
            conversation = Conversation(
                tenant_id=tenant_id,
                customer_phone_number=phone + str(i) + str(j),  # Make unique per tenant
                customer_name=f"Customer {i}{j}",
                status="active",
            )
            db_session.add(conversation)
            
            if tenant_id == query_tenant:
                expected_conversations += 1
    
    await db_session.commit()
    
    # Query conversations for a specific tenant
    result = await db_session.execute(
        select(Conversation).where(Conversation.tenant_id == query_tenant)
    )
    conversations = result.scalars().all()
    
    # Verify tenant isolation
    assert len(conversations) == expected_conversations
    assert all(conv.tenant_id == query_tenant for conv in conversations)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(conv.tenant_id != other_tenant for conv in conversations)


@pytest.mark.asyncio
@given(data=tenant_data(), phones=st.lists(phone_number(), min_size=2, max_size=5, unique=True))
@settings(max_examples=10, deadline=5000)
async def test_lead_tenant_isolation(db_session: AsyncSession, data, phones):
    """
    Property 1: Tenant isolation in lead queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with leads,
    When querying leads filtered by tenant_id,
    Then only leads belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create leads for each tenant
    expected_leads = 0
    
    for i, tenant_id in enumerate(tenants):
        # Create 1-2 leads per tenant with unique phone numbers
        for j in range(min(2, len(phones))):
            phone = phones[i * 2 + j] if (i * 2 + j) < len(phones) else phones[j]
            lead = Lead(
                tenant_id=tenant_id,
                customer_phone=phone,
                customer_name=f"Customer {i}{j}",
                qualification_status="new",
            )
            db_session.add(lead)
            
            if tenant_id == query_tenant:
                expected_leads += 1
    
    await db_session.commit()
    
    # Query leads for a specific tenant
    result = await db_session.execute(
        select(Lead).where(Lead.tenant_id == query_tenant)
    )
    leads = result.scalars().all()
    
    # Verify tenant isolation
    assert len(leads) == expected_leads
    assert all(lead.tenant_id == query_tenant for lead in leads)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(lead.tenant_id != other_tenant for lead in leads)


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_appointment_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Tenant isolation in appointment queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with appointments,
    When querying appointments filtered by tenant_id,
    Then only appointments belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create appointments for each tenant
    expected_appointments = 0
    base_time = datetime.now(timezone.utc).replace(tzinfo=None)
    
    for i, tenant_id in enumerate(tenants):
        # Create 1-2 appointments per tenant
        for j in range(2):
            appointment = Appointment(
                tenant_id=tenant_id,
                customer_name=f"Customer {i}{j}",
                customer_phone=f"+1555{i:03d}{j:04d}",
                start_time=base_time + timedelta(hours=i * 2 + j),
                end_time=base_time + timedelta(hours=i * 2 + j + 1),
                status="pending",
            )
            db_session.add(appointment)
            
            if tenant_id == query_tenant:
                expected_appointments += 1
    
    await db_session.commit()
    
    # Query appointments for a specific tenant
    result = await db_session.execute(
        select(Appointment).where(Appointment.tenant_id == query_tenant)
    )
    appointments = result.scalars().all()
    
    # Verify tenant isolation
    assert len(appointments) == expected_appointments
    assert all(appt.tenant_id == query_tenant for appt in appointments)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(appt.tenant_id != other_tenant for appt in appointments)


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_knowledge_document_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Tenant isolation in knowledge document queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with knowledge documents,
    When querying documents filtered by tenant_id,
    Then only documents belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create knowledge documents for each tenant
    expected_documents = 0
    
    for i, tenant_id in enumerate(tenants):
        # Create 1-3 documents per tenant
        for j in range(1, 4):
            doc = KnowledgeDocument(
                tenant_id=tenant_id,
                title=f"Document {i}{j}",
                content=f"Content for tenant {tenant_id}",
                processing_status="completed",
            )
            db_session.add(doc)
            
            if tenant_id == query_tenant:
                expected_documents += 1
    
    await db_session.commit()
    
    # Query documents for a specific tenant
    result = await db_session.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == query_tenant)
    )
    documents = result.scalars().all()
    
    # Verify tenant isolation
    assert len(documents) == expected_documents
    assert all(doc.tenant_id == query_tenant for doc in documents)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(doc.tenant_id != other_tenant for doc in documents)


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=8, deadline=10000)
async def test_vector_embedding_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Tenant isolation in vector embedding queries
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with vector embeddings,
    When querying embeddings filtered by tenant_id,
    Then only embeddings belonging to that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create knowledge documents and embeddings for each tenant
    expected_embeddings = 0
    
    for i, tenant_id in enumerate(tenants):
        # Create a document for this tenant
        doc = KnowledgeDocument(
            tenant_id=tenant_id,
            title=f"Document {i}",
            content=f"Content for tenant {tenant_id}",
            processing_status="completed",
        )
        db_session.add(doc)
        await db_session.flush()
        
        # Create 2 embeddings per document
        for j in range(2):
            # Create a dummy embedding vector (1536 dimensions)
            # Using a simple pattern for testing: alternating 0.1 and 0.2
            embedding_vector = [0.1 if k % 2 == 0 else 0.2 for k in range(1536)]
            
            embedding = VectorEmbedding(
                tenant_id=tenant_id,
                document_id=doc.id,
                chunk_text=f"Chunk {j} for tenant {tenant_id}",
                chunk_index=j,
                embedding=embedding_vector,
            )
            db_session.add(embedding)
            
            if tenant_id == query_tenant:
                expected_embeddings += 1
    
    await db_session.commit()
    
    # Query embeddings for a specific tenant
    result = await db_session.execute(
        select(VectorEmbedding).where(VectorEmbedding.tenant_id == query_tenant)
    )
    embeddings = result.scalars().all()
    
    # Verify tenant isolation
    assert len(embeddings) == expected_embeddings
    assert all(emb.tenant_id == query_tenant for emb in embeddings)
    
    # Verify no cross-tenant data leakage
    other_tenants = [t for t in tenants if t != query_tenant]
    for other_tenant in other_tenants:
        assert all(emb.tenant_id != other_tenant for emb in embeddings)


@pytest.mark.asyncio
@given(data=tenant_data(), phones=st.lists(phone_number(), min_size=2, max_size=5))
@settings(max_examples=10, deadline=5000)
async def test_message_tenant_isolation_via_conversation(db_session: AsyncSession, data, phones):
    """
    Property 1: Tenant isolation in message queries via conversation relationship
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants exist with conversations and messages,
    When querying messages through conversations filtered by tenant_id,
    Then only messages belonging to conversations of that tenant are returned.
    """
    tenants, query_tenant = data
    
    # Ensure unique phone numbers
    phones = list(set(phones))
    assume(len(phones) >= 2)
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create conversations and messages for each tenant
    expected_messages = 0
    conversation_ids_for_query_tenant = []
    
    for i, tenant_id in enumerate(tenants):
        # Create 1-2 conversations per tenant
        for j in range(2):
            phone = phones[i % len(phones)] + str(i) + str(j)
            conversation = Conversation(
                tenant_id=tenant_id,
                customer_phone_number=phone,
                customer_name=f"Customer {i}{j}",
                status="active",
            )
            db_session.add(conversation)
            await db_session.flush()
            
            # Create 2-3 messages per conversation
            for k in range(2, 4):
                message = Message(
                    conversation_id=conversation.id,
                    sender_type="customer" if k % 2 == 0 else "ai",
                    content=f"Message {k} in conversation {conversation.id}",
                    message_type="text",
                )
                db_session.add(message)
                
                if tenant_id == query_tenant:
                    expected_messages += 1
            
            if tenant_id == query_tenant:
                conversation_ids_for_query_tenant.append(conversation.id)
    
    await db_session.commit()
    
    # Query messages for conversations belonging to a specific tenant
    result = await db_session.execute(
        select(Message)
        .join(Conversation)
        .where(Conversation.tenant_id == query_tenant)
    )
    messages = result.scalars().all()
    
    # Verify tenant isolation
    assert len(messages) == expected_messages
    assert all(msg.conversation_id in conversation_ids_for_query_tenant for msg in messages)
    
    # Verify each message's conversation belongs to the correct tenant
    for message in messages:
        result = await db_session.execute(
            select(Conversation).where(Conversation.id == message.conversation_id)
        )
        conversation = result.scalar_one()
        assert conversation.tenant_id == query_tenant


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_cross_model_tenant_consistency(db_session: AsyncSession, data):
    """
    Property 1: Cross-model tenant isolation consistency
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given related entities across multiple models,
    When querying any model filtered by tenant_id,
    Then all related entities also belong to the same tenant.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # For query_tenant, create a full relationship chain:
    # User -> Conversation -> Lead -> Appointment
    user = User(
        tenant_id=query_tenant,
        email=f"user@tenant{query_tenant}.com",
        hashed_password="hashed",
        full_name="Test User",
    )
    db_session.add(user)
    
    conversation = Conversation(
        tenant_id=query_tenant,
        customer_phone_number="+15551234567",
        customer_name="Test Customer",
        status="active",
    )
    db_session.add(conversation)
    await db_session.flush()
    
    lead = Lead(
        tenant_id=query_tenant,
        conversation_id=conversation.id,
        customer_phone="+15551234567",
        customer_name="Test Customer",
        qualification_status="qualified",
    )
    db_session.add(lead)
    await db_session.flush()
    
    appointment = Appointment(
        tenant_id=query_tenant,
        conversation_id=conversation.id,
        lead_id=lead.id,
        customer_name="Test Customer",
        customer_phone="+15551234567",
        start_time=datetime.now(timezone.utc).replace(tzinfo=None),
        end_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=1),
        status="confirmed",
    )
    db_session.add(appointment)
    await db_session.commit()
    
    # Verify all entities have the same tenant_id
    await db_session.refresh(user)
    await db_session.refresh(conversation)
    await db_session.refresh(lead)
    await db_session.refresh(appointment)
    
    assert user.tenant_id == query_tenant
    assert conversation.tenant_id == query_tenant
    assert lead.tenant_id == query_tenant
    assert appointment.tenant_id == query_tenant
    
    # Verify queries return consistent tenant data
    users = (await db_session.execute(
        select(User).where(User.tenant_id == query_tenant)
    )).scalars().all()
    
    conversations = (await db_session.execute(
        select(Conversation).where(Conversation.tenant_id == query_tenant)
    )).scalars().all()
    
    leads = (await db_session.execute(
        select(Lead).where(Lead.tenant_id == query_tenant)
    )).scalars().all()
    
    appointments = (await db_session.execute(
        select(Appointment).where(Appointment.tenant_id == query_tenant)
    )).scalars().all()
    
    # All queries should return data only for query_tenant
    assert all(u.tenant_id == query_tenant for u in users)
    assert all(c.tenant_id == query_tenant for c in conversations)
    assert all(l.tenant_id == query_tenant for l in leads)
    assert all(a.tenant_id == query_tenant for a in appointments)


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=10000)
async def test_complex_join_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Tenant isolation in complex multi-table joins
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants with interconnected data across tables,
    When executing complex joins filtered by tenant_id,
    Then results never include cross-tenant data.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create full data chain for each tenant
    for i, tenant_id in enumerate(tenants):
        # Create conversation
        conversation = Conversation(
            tenant_id=tenant_id,
            customer_phone_number=f"+1555{i:03d}0000",
            customer_name=f"Customer {i}",
            status="active",
        )
        db_session.add(conversation)
        await db_session.flush()
        
        # Create messages in conversation
        for j in range(2):
            message = Message(
                conversation_id=conversation.id,
                sender_type="customer" if j % 2 == 0 else "ai",
                content=f"Message {j} from tenant {tenant_id}",
                message_type="text",
            )
            db_session.add(message)
        
        # Create lead linked to conversation
        lead = Lead(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            customer_phone=f"+1555{i:03d}0000",
            customer_name=f"Customer {i}",
            qualification_status="qualified",
        )
        db_session.add(lead)
        await db_session.flush()
        
        # Create appointment linked to both conversation and lead
        appointment = Appointment(
            tenant_id=tenant_id,
            conversation_id=conversation.id,
            lead_id=lead.id,
            customer_name=f"Customer {i}",
            customer_phone=f"+1555{i:03d}0000",
            start_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i),
            end_time=datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=i, hours=1),
            status="confirmed",
        )
        db_session.add(appointment)
    
    await db_session.commit()
    
    # Complex join query: Appointments with their related Leads, Conversations, and Messages
    result = await db_session.execute(
        select(Appointment, Lead, Conversation, Message)
        .join(Lead, Appointment.lead_id == Lead.id)
        .join(Conversation, Appointment.conversation_id == Conversation.id)
        .join(Message, Message.conversation_id == Conversation.id)
        .where(Appointment.tenant_id == query_tenant)
    )
    rows = result.all()
    
    # Verify all entities in the join belong to the same tenant
    for appointment, lead, conversation, message in rows:
        assert appointment.tenant_id == query_tenant
        assert lead.tenant_id == query_tenant
        assert conversation.tenant_id == query_tenant
        # Messages don't have direct tenant_id, verify through conversation
        assert message.conversation_id == conversation.id
        assert conversation.tenant_id == query_tenant


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_business_table_isolation(db_session: AsyncSession, data):
    """
    Property 1: Business records themselves are isolated by ID
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple businesses exist,
    When querying a specific business by ID,
    Then only that business record is returned.
    """
    tenants, query_tenant = data
    
    # Create businesses with distinct configurations
    for i, tenant_id in enumerate(tenants):
        business = Business(
            id=tenant_id,
            name=f"Business {i}",
            whatsapp_phone_number=f"+1555{i:03d}9999",
            greeting_message=f"Welcome to Business {i}",
            ai_configuration={"tenant_id": str(tenant_id), "index": i},
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Query specific business
    result = await db_session.execute(
        select(Business).where(Business.id == query_tenant)
    )
    business = result.scalar_one()
    
    # Verify only the correct business is returned
    assert business.id == query_tenant
    assert business.ai_configuration.get("tenant_id") == str(query_tenant)
    
    # Query all businesses and verify each has unique ID
    result = await db_session.execute(select(Business))
    all_businesses = result.scalars().all()
    
    business_ids = [b.id for b in all_businesses]
    assert len(business_ids) == len(set(business_ids))  # All IDs unique
    assert query_tenant in business_ids


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=8, deadline=10000)
async def test_vector_embeddings_with_documents_tenant_isolation(db_session: AsyncSession, data):
    """
    Property 1: Vector embeddings and their documents maintain tenant isolation
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants with knowledge documents and embeddings,
    When querying embeddings with their parent documents by tenant_id,
    Then all results belong to the same tenant.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Business {tenant_id}",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create documents and embeddings for each tenant
    for i, tenant_id in enumerate(tenants):
        doc = KnowledgeDocument(
            tenant_id=tenant_id,
            title=f"Document {i} for tenant {tenant_id}",
            content=f"Secret content for tenant {tenant_id}",
            processing_status="completed",
        )
        db_session.add(doc)
        await db_session.flush()
        
        # Create embeddings for this document
        for j in range(2):
            embedding_vector = [(i + j) * 0.1] * 1536  # Unique pattern per tenant
            embedding = VectorEmbedding(
                tenant_id=tenant_id,
                document_id=doc.id,
                chunk_text=f"Chunk {j} from tenant {tenant_id}",
                chunk_index=j,
                embedding=embedding_vector,
            )
            db_session.add(embedding)
    
    await db_session.commit()
    
    # Query embeddings with their documents for a specific tenant
    result = await db_session.execute(
        select(VectorEmbedding, KnowledgeDocument)
        .join(KnowledgeDocument, VectorEmbedding.document_id == KnowledgeDocument.id)
        .where(VectorEmbedding.tenant_id == query_tenant)
    )
    rows = result.all()
    
    # Verify tenant isolation in joined query
    assert len(rows) > 0  # Should have at least some embeddings
    for embedding, document in rows:
        assert embedding.tenant_id == query_tenant
        assert document.tenant_id == query_tenant
        assert embedding.document_id == document.id
        # Verify the chunk text references the correct tenant
        assert str(query_tenant) in embedding.chunk_text


@pytest.mark.asyncio
@given(data=tenant_data())
@settings(max_examples=10, deadline=5000)
async def test_no_accidental_cross_tenant_updates(db_session: AsyncSession, data):
    """
    Property 1: Updates to one tenant's data never affect other tenants
    
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Given multiple tenants with data,
    When updating data for one tenant,
    Then other tenants' data remains unchanged.
    """
    tenants, query_tenant = data
    
    # Create businesses
    for tenant_id in tenants:
        business = Business(
            id=tenant_id,
            name=f"Original Business {tenant_id}",
            greeting_message="Original greeting",
        )
        db_session.add(business)
    
    await db_session.commit()
    
    # Create conversations for each tenant with specific statuses
    original_conversations = {}
    for tenant_id in tenants:
        for i in range(2):
            conversation = Conversation(
                tenant_id=tenant_id,
                customer_phone_number=f"+1{tenant_id}{i}",
                customer_name=f"Customer {i}",
                status="active",
            )
            db_session.add(conversation)
            await db_session.flush()
            original_conversations[conversation.id] = {
                "tenant_id": tenant_id,
                "status": "active",
            }
    
    await db_session.commit()
    
    # Update conversations for query_tenant only
    result = await db_session.execute(
        select(Conversation).where(Conversation.tenant_id == query_tenant)
    )
    conversations_to_update = result.scalars().all()
    
    for conv in conversations_to_update:
        conv.status = "resolved"
        original_conversations[conv.id]["status"] = "resolved"
    
    await db_session.commit()
    
    # Verify updates only affected query_tenant's conversations
    result = await db_session.execute(select(Conversation))
    all_conversations = result.scalars().all()
    
    for conv in all_conversations:
        expected_status = original_conversations[conv.id]["status"]
        assert conv.status == expected_status
        
        if conv.tenant_id == query_tenant:
            assert conv.status == "resolved"
        else:
            assert conv.status == "active"

