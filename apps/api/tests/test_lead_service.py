"""Tests for lead service layer"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.models.lead import Lead
from app.services.lead_service import LeadService


@pytest.fixture
async def business(db_session: AsyncSession) -> Business:
    """Create a test business"""
    business = Business(
        name="Test Business",
        whatsapp_phone_number="+1234567890",
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
async def other_business(db_session: AsyncSession) -> Business:
    """Create another test business for multi-tenancy tests"""
    business = Business(
        name="Other Business",
        whatsapp_phone_number="+0987654321",
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
async def conversation(db_session: AsyncSession, business: Business) -> Conversation:
    """Create a test conversation"""
    conversation = Conversation(
        tenant_id=business.id,
        customer_phone_number="+11234567890",
        customer_name="John Doe",
        status="active",
    )
    db_session.add(conversation)
    await db_session.commit()
    await db_session.refresh(conversation)
    return conversation


@pytest.fixture
def lead_service(db_session: AsyncSession) -> LeadService:
    """Create lead service instance"""
    return LeadService(db_session)


class TestCreateLead:
    """Tests for lead creation"""

    async def test_create_lead_success(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test successful lead creation"""
        customer_phone = "+11234567890"
        customer_name = "Jane Doe"
        customer_email = "jane@example.com"

        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name=customer_name,
            customer_email=customer_email,
            service_interest="Dental cleaning",
            qualification_status="new",
        )

        assert lead.id is not None
        assert lead.tenant_id == business.id
        assert lead.customer_phone == customer_phone
        assert lead.customer_name == customer_name
        assert lead.customer_email == customer_email
        assert lead.service_interest == "Dental cleaning"
        assert lead.qualification_status == "new"
        assert lead.created_at is not None
        assert lead.updated_at is not None

    async def test_create_lead_minimal(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test lead creation with only required fields"""
        customer_phone = "+11234567890"

        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone=customer_phone,
        )

        assert lead.id is not None
        assert lead.customer_phone == customer_phone
        assert lead.customer_name is None
        assert lead.customer_email is None
        assert lead.qualification_status == "new"

    async def test_create_lead_with_conversation(
        self,
        lead_service: LeadService,
        business: Business,
        conversation: Conversation,
    ):
        """Test lead creation linked to a conversation"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
            conversation_id=conversation.id,
        )

        assert lead.conversation_id == conversation.id

    async def test_create_lead_strips_whitespace(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test that phone, name, and email are stripped of whitespace"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="  +11234567890  ",
            customer_name="  Jane Doe  ",
            customer_email="  jane@example.com  ",
        )

        assert lead.customer_phone == "+11234567890"
        assert lead.customer_name == "Jane Doe"
        assert lead.customer_email == "jane@example.com"

    async def test_create_lead_duplicate_prevention(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test that duplicate leads for same phone are prevented"""
        customer_phone = "+11234567890"

        # Create first lead
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name="Jane Doe",
            service_interest="Initial interest",
            qualification_status="new",
        )

        # Try to create second lead with same phone - should update existing
        lead2 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name="Jane Smith",  # Different name
            service_interest="Updated interest",
            qualification_status="qualified",
        )

        # Should return the same lead ID with updated data
        assert lead1.id == lead2.id
        assert lead2.customer_name == "Jane Smith"
        assert lead2.service_interest == "Updated interest"
        assert lead2.qualification_status == "qualified"

    async def test_create_lead_allows_same_phone_different_tenant(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that same phone number can be used for different tenants"""
        customer_phone = "+11234567890"

        # Create lead for business 1
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone=customer_phone,
            customer_name="Jane Doe",
        )

        # Create lead for business 2 with same phone - should succeed
        lead2 = await lead_service.create_lead(
            tenant_id=other_business.id,
            customer_phone=customer_phone,
            customer_name="Jane Smith",
        )

        assert lead1.id != lead2.id
        assert lead1.tenant_id == business.id
        assert lead2.tenant_id == other_business.id

    async def test_create_lead_invalid_tenant(
        self,
        lead_service: LeadService,
    ):
        """Test lead creation with invalid tenant_id"""
        with pytest.raises(ValueError, match="tenant_id is required"):
            await lead_service.create_lead(
                tenant_id=None,  # type: ignore
                customer_phone="+11234567890",
            )

    async def test_create_lead_empty_phone(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test lead creation with empty phone number"""
        with pytest.raises(ValueError, match="customer_phone is required"):
            await lead_service.create_lead(
                tenant_id=business.id,
                customer_phone="   ",
            )


class TestGetLead:
    """Tests for lead retrieval"""

    async def test_get_lead_success(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test successful lead retrieval"""
        # Create lead
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
        )

        # Retrieve it
        retrieved = await lead_service.get_lead(
            lead_id=lead.id,
            tenant_id=business.id,
        )

        assert retrieved is not None
        assert retrieved.id == lead.id
        assert retrieved.tenant_id == business.id
        assert retrieved.customer_name == "Jane Doe"

    async def test_get_lead_wrong_tenant(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that lead cannot be retrieved with wrong tenant_id"""
        # Create lead for business 1
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        # Try to retrieve with business 2's tenant_id
        retrieved = await lead_service.get_lead(
            lead_id=lead.id,
            tenant_id=other_business.id,
        )

        assert retrieved is None  # Should not find it

    async def test_get_lead_not_found(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test retrieval of non-existent lead"""
        retrieved = await lead_service.get_lead(
            lead_id=uuid.uuid4(),
            tenant_id=business.id,
        )

        assert retrieved is None


class TestListLeads:
    """Tests for listing leads"""

    async def test_list_leads_empty(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test listing leads when none exist"""
        leads = await lead_service.list_leads(tenant_id=business.id)

        assert leads == []

    async def test_list_leads_basic(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test listing all leads for a tenant"""
        # Create multiple leads
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
        )
        lead2 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            customer_name="John Smith",
        )

        leads = await lead_service.list_leads(tenant_id=business.id)

        assert len(leads) == 2
        lead_ids = {l.id for l in leads}
        assert lead1.id in lead_ids
        assert lead2.id in lead_ids

    async def test_list_leads_filtered_by_status(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test listing leads filtered by qualification status"""
        # Create leads with different statuses
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            qualification_status="new",
        )
        lead2 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            qualification_status="qualified",
        )
        lead3 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567892",
            qualification_status="qualified",
        )

        # List only "new" leads
        new_leads = await lead_service.list_leads(
            tenant_id=business.id,
            qualification_status="new",
        )
        assert len(new_leads) == 1
        assert new_leads[0].id == lead1.id

        # List only "qualified" leads
        qualified_leads = await lead_service.list_leads(
            tenant_id=business.id,
            qualification_status="qualified",
        )
        assert len(qualified_leads) == 2
        qualified_ids = {l.id for l in qualified_leads}
        assert lead2.id in qualified_ids
        assert lead3.id in qualified_ids

    async def test_list_leads_search_by_name(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test searching leads by customer name"""
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            customer_name="John Smith",
        )

        # Search for "jane"
        results = await lead_service.list_leads(
            tenant_id=business.id,
            search="jane",
        )
        assert len(results) == 1
        assert results[0].customer_name == "Jane Doe"

    async def test_list_leads_search_by_phone(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test searching leads by phone number"""
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            customer_name="John Smith",
        )

        # Search for phone pattern
        results = await lead_service.list_leads(
            tenant_id=business.id,
            search="7890",
        )
        assert len(results) == 1
        assert results[0].customer_phone == "+11234567890"

    async def test_list_leads_search_by_email(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test searching leads by email"""
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_email="jane@example.com",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            customer_email="john@test.com",
        )

        # Search for email pattern
        results = await lead_service.list_leads(
            tenant_id=business.id,
            search="example",
        )
        assert len(results) == 1
        assert results[0].customer_email == "jane@example.com"

    async def test_list_leads_tenant_isolation(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that list_leads only returns leads for the specified tenant"""
        # Create leads for both tenants
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        lead2 = await lead_service.create_lead(
            tenant_id=other_business.id,
            customer_phone="+11234567891",
        )

        # List for business 1
        business1_leads = await lead_service.list_leads(tenant_id=business.id)
        assert len(business1_leads) == 1
        assert business1_leads[0].id == lead1.id

        # List for business 2
        business2_leads = await lead_service.list_leads(tenant_id=other_business.id)
        assert len(business2_leads) == 1
        assert business2_leads[0].id == lead2.id

    async def test_list_leads_pagination(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test lead listing with pagination"""
        # Create 5 leads
        for i in range(5):
            await lead_service.create_lead(
                tenant_id=business.id,
                customer_phone=f"+1123456789{i}",
            )

        # First page (2 items)
        page1 = await lead_service.list_leads(
            tenant_id=business.id,
            limit=2,
            offset=0,
        )
        assert len(page1) == 2

        # Second page (2 items)
        page2 = await lead_service.list_leads(
            tenant_id=business.id,
            limit=2,
            offset=2,
        )
        assert len(page2) == 2

        # Third page (1 item)
        page3 = await lead_service.list_leads(
            tenant_id=business.id,
            limit=2,
            offset=4,
        )
        assert len(page3) == 1

        # Ensure no duplicates across pages
        all_ids = [l.id for l in page1] + [l.id for l in page2] + [l.id for l in page3]
        assert len(all_ids) == len(set(all_ids))

    async def test_list_leads_ordered_by_created_desc(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test that leads are ordered by created_at descending (newest first)"""
        # Create leads in sequence
        lead1 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        lead2 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
        )
        lead3 = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567892",
        )

        leads = await lead_service.list_leads(tenant_id=business.id)

        # Newest should be first
        assert leads[0].id == lead3.id
        assert leads[1].id == lead2.id
        assert leads[2].id == lead1.id


class TestUpdateLead:
    """Tests for lead updates"""

    async def test_update_lead_success(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test successful lead update"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
            qualification_status="new",
        )

        updated = await lead_service.update_lead(
            lead_id=lead.id,
            tenant_id=business.id,
            customer_name="Jane Smith",
            customer_email="jane@example.com",
            qualification_status="qualified",
            notes="Very interested customer",
        )

        assert updated is not None
        assert updated.customer_name == "Jane Smith"
        assert updated.customer_email == "jane@example.com"
        assert updated.qualification_status == "qualified"
        assert updated.notes == "Very interested customer"

    async def test_update_lead_partial(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test partial lead update (only some fields)"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Jane Doe",
            customer_email="jane@old.com",
            qualification_status="new",
        )

        # Update only status
        updated = await lead_service.update_lead(
            lead_id=lead.id,
            tenant_id=business.id,
            qualification_status="qualified",
        )

        assert updated.qualification_status == "qualified"
        assert updated.customer_name == "Jane Doe"  # Unchanged
        assert updated.customer_email == "jane@old.com"  # Unchanged

    async def test_update_lead_all_valid_statuses(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test updating to all valid qualification statuses"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        valid_statuses = ["new", "qualified", "contacted", "converted", "lost"]
        for status in valid_statuses:
            updated = await lead_service.update_lead(
                lead_id=lead.id,
                tenant_id=business.id,
                qualification_status=status,
            )
            assert updated.qualification_status == status

    async def test_update_lead_invalid_status(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test updating to invalid status raises error"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        with pytest.raises(ValueError, match="Invalid qualification_status"):
            await lead_service.update_lead(
                lead_id=lead.id,
                tenant_id=business.id,
                qualification_status="invalid_status",
            )

    async def test_update_lead_wrong_tenant(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that lead cannot be updated with wrong tenant_id"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        updated = await lead_service.update_lead(
            lead_id=lead.id,
            tenant_id=other_business.id,  # Wrong tenant
            customer_name="Should Not Update",
        )

        assert updated is None  # Should not find lead

    async def test_update_lead_not_found(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test updating non-existent lead"""
        updated = await lead_service.update_lead(
            lead_id=uuid.uuid4(),
            tenant_id=business.id,
            customer_name="Should Not Update",
        )

        assert updated is None


class TestDeleteLead:
    """Tests for lead deletion"""

    async def test_delete_lead_success(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test successful lead deletion"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        deleted = await lead_service.delete_lead(
            lead_id=lead.id,
            tenant_id=business.id,
        )

        assert deleted is True

        # Verify lead is deleted
        retrieved = await lead_service.get_lead(
            lead_id=lead.id,
            tenant_id=business.id,
        )
        assert retrieved is None

    async def test_delete_lead_wrong_tenant(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that lead cannot be deleted with wrong tenant_id"""
        lead = await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )

        deleted = await lead_service.delete_lead(
            lead_id=lead.id,
            tenant_id=other_business.id,  # Wrong tenant
        )

        assert deleted is False

        # Verify lead still exists
        retrieved = await lead_service.get_lead(
            lead_id=lead.id,
            tenant_id=business.id,
        )
        assert retrieved is not None

    async def test_delete_lead_not_found(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test deleting non-existent lead"""
        deleted = await lead_service.delete_lead(
            lead_id=uuid.uuid4(),
            tenant_id=business.id,
        )

        assert deleted is False


class TestCountLeads:
    """Tests for counting leads"""

    async def test_count_all_leads(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test counting all leads"""
        # Create leads
        for i in range(3):
            await lead_service.create_lead(
                tenant_id=business.id,
                customer_phone=f"+1123456789{i}",
            )

        count = await lead_service.count_leads_by_status(tenant_id=business.id)

        assert count == 3

    async def test_count_leads_by_status(
        self,
        lead_service: LeadService,
        business: Business,
    ):
        """Test counting leads filtered by status"""
        # Create leads with different statuses
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            qualification_status="new",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            qualification_status="qualified",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567892",
            qualification_status="qualified",
        )

        new_count = await lead_service.count_leads_by_status(
            tenant_id=business.id,
            qualification_status="new",
        )
        qualified_count = await lead_service.count_leads_by_status(
            tenant_id=business.id,
            qualification_status="qualified",
        )

        assert new_count == 1
        assert qualified_count == 2

    async def test_count_leads_tenant_isolation(
        self,
        lead_service: LeadService,
        business: Business,
        other_business: Business,
    ):
        """Test that count only includes leads for the specified tenant"""
        # Create leads for both tenants
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
        )
        await lead_service.create_lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
        )
        await lead_service.create_lead(
            tenant_id=other_business.id,
            customer_phone="+11234567892",
        )

        count1 = await lead_service.count_leads_by_status(tenant_id=business.id)
        count2 = await lead_service.count_leads_by_status(tenant_id=other_business.id)

        assert count1 == 2
        assert count2 == 1
