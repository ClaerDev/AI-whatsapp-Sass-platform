"""
Property-based tests for multi-tenancy data isolation.

**Validates: Requirements 1.1, 1.2, 20.3**

These tests use Hypothesis to generate arbitrary tenant IDs and test data,
verifying that queries filtered by tenant_id never return cross-tenant data
across all tenant-scoped models.
"""

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from hypothesis import given, strategies as st, assume, settings, HealthCheck
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.user import User
from app.models.conversation import Conversation
from app.models.message import Message
from app.models.lead import Lead
from app.models.appointment import Appointment
from app.models.knowledge_document import KnowledgeDocument
from app.models.vector_embedding import VectorEmbedding


# Custom strategies for generating test data
@st.composite
def tenant_id_strategy(draw):
    """Generate a valid UUID for tenant_id"""
    return uuid.uuid4()


@st.composite
def phone_number_strategy(draw):
    """Generate a valid phone number"""
    # Generate a 10-digit phone number
    digits = draw(st.integers(min_value=1000000000, max_value=9999999999))
    return f"+1{digits}"


@st.composite
def email_strategy(draw):
    """Generate a valid email address"""
    username = draw(st.text(alphabet=st.characters(whitelist_categories=("Ll", "Nd")), min_size=5, max_size=20))
    domain = draw(st.text(alphabet=st.characters(whitelist_categories=("Ll",)), min_size=3, max_size=10))
    return f"{username}@{domain}.com"


@st.composite
def business_name_strategy(draw):
    """Generate a business name"""
    return draw(st.text(min_size=3, max_size=50, alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs"))))


@st.composite
def customer_name_strategy(draw):
    """Generate a customer name"""
    return draw(st.text(min_size=2, max_size=100, alphabet=st.characters(whitelist_categories=("L", "Zs"))))


@st.composite
def message_content_strategy(draw):
    """Generate message content"""
    return draw(st.text(min_size=1, max_size=500, alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs"))))


@st.composite
def chunk_text_strategy(draw):
    """Generate document chunk text"""
    return draw(st.text(min_size=10, max_size=1000, alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs"))))


class TestMultiTenancyDataIsolation:
    """
    Property-based tests for multi-tenancy data isolation.
    
    **Property 1: Tenant isolation in queries**
    **Validates: Requirements 1.1, 1.2, 20.3**
    
    Generate arbitrary tenant_id and verify queries never return cross-tenant data.
    """

    @pytest.mark.asyncio
    @given(
        business_name_1=business_name_strategy(),
        business_name_2=business_name_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_business_isolation_not_cross_contaminated(
        self,
        db_session: AsyncSession,
        business_name_1: str,
        business_name_2: str,
    ):
        """
        Property test: Businesses with different tenant_ids are completely isolated.
        
        For any two businesses created with different IDs, querying by one tenant_id
        should never return data from the other tenant.
        """
        # Create two distinct businesses
        business_1 = Business(name=business_name_1, ai_configuration={})
        business_2 = Business(name=business_name_2, ai_configuration={})
        
        db_session.add(business_1)
        db_session.add(business_2)
        await db_session.flush()
        
        # Ensure they have different IDs
        assume(business_1.id != business_2.id)
        
        # Query for business_1's tenant_id
        result = await db_session.execute(
            select(Business).where(Business.id == business_1.id)
        )
        retrieved_businesses = result.scalars().all()
        
        # Assert: Should only get business_1, never business_2
        assert len(retrieved_businesses) == 1
        assert retrieved_businesses[0].id == business_1.id
        assert retrieved_businesses[0].id != business_2.id
        assert retrieved_businesses[0].name == business_name_1

    @pytest.mark.asyncio
    @given(
        email_1=email_strategy(),
        email_2=email_strategy(),
        full_name_1=customer_name_strategy(),
        full_name_2=customer_name_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_user_tenant_isolation(
        self,
        db_session: AsyncSession,
        email_1: str,
        email_2: str,
        full_name_1: str,
        full_name_2: str,
    ):
        """
        Property test: Users are isolated by tenant_id.
        
        For any two users belonging to different tenants, querying by one tenant_id
        should never return users from the other tenant.
        """
        # Ensure emails are distinct
        assume(email_1 != email_2)
        
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create users for each tenant
        user_1 = User(
            email=email_1,
            hashed_password="hashed_password_1",
            full_name=full_name_1,
            tenant_id=business_1.id,
            role="business_owner",
        )
        user_2 = User(
            email=email_2,
            hashed_password="hashed_password_2",
            full_name=full_name_2,
            tenant_id=business_2.id,
            role="business_owner",
        )
        db_session.add_all([user_1, user_2])
        await db_session.flush()
        
        # Query users for tenant_1
        result = await db_session.execute(
            select(User).where(User.tenant_id == business_1.id)
        )
        tenant_1_users = result.scalars().all()
        
        # Assert: Should only get user_1, never user_2
        assert len(tenant_1_users) == 1
        assert tenant_1_users[0].id == user_1.id
        assert tenant_1_users[0].tenant_id == business_1.id
        assert all(u.tenant_id != business_2.id for u in tenant_1_users)

    @pytest.mark.asyncio
    @given(
        phone_1=phone_number_strategy(),
        phone_2=phone_number_strategy(),
        customer_name_1=customer_name_strategy(),
        customer_name_2=customer_name_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_conversation_tenant_isolation(
        self,
        db_session: AsyncSession,
        phone_1: str,
        phone_2: str,
        customer_name_1: str,
        customer_name_2: str,
    ):
        """
        Property test: Conversations are isolated by tenant_id.
        
        For any two conversations belonging to different tenants, querying by one tenant_id
        should never return conversations from the other tenant.
        """
        # Ensure phone numbers are distinct
        assume(phone_1 != phone_2)
        
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create conversations for each tenant
        conv_1 = Conversation(
            tenant_id=business_1.id,
            customer_phone_number=phone_1,
            customer_name=customer_name_1,
            status="active",
        )
        conv_2 = Conversation(
            tenant_id=business_2.id,
            customer_phone_number=phone_2,
            customer_name=customer_name_2,
            status="active",
        )
        db_session.add_all([conv_1, conv_2])
        await db_session.flush()
        
        # Query conversations for tenant_1
        result = await db_session.execute(
            select(Conversation).where(Conversation.tenant_id == business_1.id)
        )
        tenant_1_convs = result.scalars().all()
        
        # Assert: Should only get conv_1, never conv_2
        assert len(tenant_1_convs) == 1
        assert tenant_1_convs[0].id == conv_1.id
        assert tenant_1_convs[0].tenant_id == business_1.id
        assert all(c.tenant_id != business_2.id for c in tenant_1_convs)

    @pytest.mark.asyncio
    @given(
        phone_1=phone_number_strategy(),
        phone_2=phone_number_strategy(),
        content_1=message_content_strategy(),
        content_2=message_content_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_message_tenant_isolation_via_conversation(
        self,
        db_session: AsyncSession,
        phone_1: str,
        phone_2: str,
        content_1: str,
        content_2: str,
    ):
        """
        Property test: Messages are isolated by tenant_id through conversations.
        
        Messages belong to conversations which belong to tenants. Querying messages
        through conversation tenant filtering should never return messages from other tenants.
        """
        # Ensure phone numbers are distinct
        assume(phone_1 != phone_2)
        
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create conversations for each tenant
        conv_1 = Conversation(
            tenant_id=business_1.id,
            customer_phone_number=phone_1,
            status="active",
        )
        conv_2 = Conversation(
            tenant_id=business_2.id,
            customer_phone_number=phone_2,
            status="active",
        )
        db_session.add_all([conv_1, conv_2])
        await db_session.flush()
        
        # Create messages for each conversation
        message_1 = Message(
            conversation_id=conv_1.id,
            sender_type="customer",
            content=content_1,
        )
        message_2 = Message(
            conversation_id=conv_2.id,
            sender_type="customer",
            content=content_2,
        )
        db_session.add_all([message_1, message_2])
        await db_session.flush()
        
        # Query messages through conversation tenant filtering
        result = await db_session.execute(
            select(Message)
            .join(Conversation)
            .where(Conversation.tenant_id == business_1.id)
        )
        tenant_1_messages = result.scalars().all()
        
        # Assert: Should only get message_1, never message_2
        assert len(tenant_1_messages) == 1
        assert tenant_1_messages[0].id == message_1.id
        assert tenant_1_messages[0].conversation_id == conv_1.id

    @pytest.mark.asyncio
    @given(
        phone_1=phone_number_strategy(),
        phone_2=phone_number_strategy(),
        email_1=email_strategy(),
        email_2=email_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_lead_tenant_isolation(
        self,
        db_session: AsyncSession,
        phone_1: str,
        phone_2: str,
        email_1: str,
        email_2: str,
    ):
        """
        Property test: Leads are isolated by tenant_id.
        
        For any two leads belonging to different tenants, querying by one tenant_id
        should never return leads from the other tenant.
        """
        # Ensure phone numbers and emails are distinct
        assume(phone_1 != phone_2)
        assume(email_1 != email_2)
        
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create leads for each tenant
        lead_1 = Lead(
            tenant_id=business_1.id,
            customer_phone=phone_1,
            customer_email=email_1,
            qualification_status="new",
        )
        lead_2 = Lead(
            tenant_id=business_2.id,
            customer_phone=phone_2,
            customer_email=email_2,
            qualification_status="new",
        )
        db_session.add_all([lead_1, lead_2])
        await db_session.flush()
        
        # Query leads for tenant_1
        result = await db_session.execute(
            select(Lead).where(Lead.tenant_id == business_1.id)
        )
        tenant_1_leads = result.scalars().all()
        
        # Assert: Should only get lead_1, never lead_2
        assert len(tenant_1_leads) == 1
        assert tenant_1_leads[0].id == lead_1.id
        assert tenant_1_leads[0].tenant_id == business_1.id
        assert all(l.tenant_id != business_2.id for l in tenant_1_leads)

    @pytest.mark.asyncio
    @given(
        phone_1=phone_number_strategy(),
        phone_2=phone_number_strategy(),
        name_1=customer_name_strategy(),
        name_2=customer_name_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_appointment_tenant_isolation(
        self,
        db_session: AsyncSession,
        phone_1: str,
        phone_2: str,
        name_1: str,
        name_2: str,
    ):
        """
        Property test: Appointments are isolated by tenant_id.
        
        For any two appointments belonging to different tenants, querying by one tenant_id
        should never return appointments from the other tenant.
        """
        # Ensure phone numbers are distinct
        assume(phone_1 != phone_2)
        
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create appointments for each tenant
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        appt_1 = Appointment(
            tenant_id=business_1.id,
            customer_name=name_1,
            customer_phone=phone_1,
            start_time=now + timedelta(days=1),
            end_time=now + timedelta(days=1, hours=1),
            status="pending",
        )
        appt_2 = Appointment(
            tenant_id=business_2.id,
            customer_name=name_2,
            customer_phone=phone_2,
            start_time=now + timedelta(days=2),
            end_time=now + timedelta(days=2, hours=1),
            status="pending",
        )
        db_session.add_all([appt_1, appt_2])
        await db_session.flush()
        
        # Query appointments for tenant_1
        result = await db_session.execute(
            select(Appointment).where(Appointment.tenant_id == business_1.id)
        )
        tenant_1_appts = result.scalars().all()
        
        # Assert: Should only get appt_1, never appt_2
        assert len(tenant_1_appts) == 1
        assert tenant_1_appts[0].id == appt_1.id
        assert tenant_1_appts[0].tenant_id == business_1.id
        assert all(a.tenant_id != business_2.id for a in tenant_1_appts)

    @pytest.mark.asyncio
    @given(
        title_1=st.text(min_size=3, max_size=50),
        title_2=st.text(min_size=3, max_size=50),
        content_1=chunk_text_strategy(),
        content_2=chunk_text_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_knowledge_document_tenant_isolation(
        self,
        db_session: AsyncSession,
        title_1: str,
        title_2: str,
        content_1: str,
        content_2: str,
    ):
        """
        Property test: Knowledge documents are isolated by tenant_id.
        
        For any two knowledge documents belonging to different tenants, querying by one tenant_id
        should never return documents from the other tenant.
        """
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create knowledge documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title=title_1,
            content=content_1,
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title=title_2,
            content=content_2,
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Query knowledge documents for tenant_1
        result = await db_session.execute(
            select(KnowledgeDocument).where(KnowledgeDocument.tenant_id == business_1.id)
        )
        tenant_1_docs = result.scalars().all()
        
        # Assert: Should only get doc_1, never doc_2
        assert len(tenant_1_docs) == 1
        assert tenant_1_docs[0].id == doc_1.id
        assert tenant_1_docs[0].tenant_id == business_1.id
        assert all(d.tenant_id != business_2.id for d in tenant_1_docs)

    @pytest.mark.asyncio
    @given(
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=20)
    async def test_vector_embedding_tenant_isolation(
        self,
        db_session: AsyncSession,
        chunk_1: str,
        chunk_2: str,
    ):
        """
        Property test: Vector embeddings are isolated by tenant_id.
        
        For any two vector embeddings belonging to different tenants, querying by one tenant_id
        should never return embeddings from the other tenant.
        """
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create knowledge documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Doc 1",
            content="Content 1",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Doc 2",
            content="Content 2",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create vector embeddings for each tenant
        # Using dummy embeddings (1536 dimensions, all zeros)
        dummy_embedding = [0.0] * 1536
        
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=dummy_embedding,
        )
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=dummy_embedding,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.flush()
        
        # Query vector embeddings for tenant_1
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_1.id)
        )
        tenant_1_embs = result.scalars().all()
        
        # Assert: Should only get emb_1, never emb_2
        assert len(tenant_1_embs) == 1
        assert tenant_1_embs[0].id == emb_1.id
        assert tenant_1_embs[0].tenant_id == business_1.id
        assert all(e.tenant_id != business_2.id for e in tenant_1_embs)

    @pytest.mark.asyncio
    @given(
        phone_1=phone_number_strategy(),
        phone_2=phone_number_strategy(),
        phone_3=phone_number_strategy(),
    )
    @settings(suppress_health_check=[HealthCheck.function_scoped_fixture], deadline=None, max_examples=15)
    async def test_multi_tenant_complete_isolation(
        self,
        db_session: AsyncSession,
        phone_1: str,
        phone_2: str,
        phone_3: str,
    ):
        """
        Property test: Complete multi-tenant isolation across multiple tenants.
        
        For any N tenants with their respective data, querying by one tenant_id
        should never return data from any other tenant.
        """
        # Ensure all phone numbers are distinct
        assume(phone_1 != phone_2)
        assume(phone_1 != phone_3)
        assume(phone_2 != phone_3)
        
        # Create three businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        business_3 = Business(name="Business 3", ai_configuration={})
        db_session.add_all([business_1, business_2, business_3])
        await db_session.flush()
        
        # Create conversations for each tenant
        conv_1 = Conversation(tenant_id=business_1.id, customer_phone_number=phone_1, status="active")
        conv_2 = Conversation(tenant_id=business_2.id, customer_phone_number=phone_2, status="active")
        conv_3 = Conversation(tenant_id=business_3.id, customer_phone_number=phone_3, status="active")
        db_session.add_all([conv_1, conv_2, conv_3])
        await db_session.flush()
        
        # Create leads for each tenant
        lead_1 = Lead(tenant_id=business_1.id, customer_phone=phone_1, qualification_status="new")
        lead_2 = Lead(tenant_id=business_2.id, customer_phone=phone_2, qualification_status="new")
        lead_3 = Lead(tenant_id=business_3.id, customer_phone=phone_3, qualification_status="new")
        db_session.add_all([lead_1, lead_2, lead_3])
        await db_session.flush()
        
        # Query all data for tenant_1
        conv_result = await db_session.execute(
            select(Conversation).where(Conversation.tenant_id == business_1.id)
        )
        tenant_1_convs = conv_result.scalars().all()
        
        lead_result = await db_session.execute(
            select(Lead).where(Lead.tenant_id == business_1.id)
        )
        tenant_1_leads = lead_result.scalars().all()
        
        # Assert: Should only get data for tenant_1
        assert len(tenant_1_convs) == 1
        assert tenant_1_convs[0].tenant_id == business_1.id
        assert tenant_1_convs[0].customer_phone_number == phone_1
        
        assert len(tenant_1_leads) == 1
        assert tenant_1_leads[0].tenant_id == business_1.id
        assert tenant_1_leads[0].customer_phone == phone_1
        
        # Verify no data from other tenants
        assert all(c.tenant_id not in [business_2.id, business_3.id] for c in tenant_1_convs)
        assert all(l.tenant_id not in [business_2.id, business_3.id] for l in tenant_1_leads)
