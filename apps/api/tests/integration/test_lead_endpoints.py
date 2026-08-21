"""Integration tests for lead management API endpoints

Tests the GET, POST, PUT, and DELETE /api/v1/leads endpoints to ensure proper
authentication, tenant isolation, lead creation, updates, filtering, and duplicate prevention.

Requirements tested: 20.1 (Unit tests for lead management)
- Test lead creation with tenant_id
- Test lead updates
- Test duplicate prevention (same phone number for same tenant)
- Test filtering by qualification status
- Test tenant isolation verification
"""

import uuid
from typing import Optional

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.conversation import Conversation
from app.models.lead import Lead


# ==================== FIXTURES ====================


@pytest.fixture
async def business_with_leads(db: AsyncSession, test_user_and_business):
    """Create a business with several test leads"""
    user, business, password = test_user_and_business
    
    # Create test leads with various statuses
    leads = [
        Lead(
            tenant_id=business.id,
            customer_phone="+11234567890",
            customer_name="Alice Johnson",
            customer_email="alice@example.com",
            service_interest="Dental cleaning",
            qualification_status="new",
            notes="First contact",
        ),
        Lead(
            tenant_id=business.id,
            customer_phone="+11234567891",
            customer_name="Bob Smith",
            customer_email="bob@example.com",
            service_interest="Root canal",
            qualification_status="qualified",
            notes="Very interested",
        ),
        Lead(
            tenant_id=business.id,
            customer_phone="+11234567892",
            customer_name="Carol White",
            service_interest="Teeth whitening",
            qualification_status="contacted",
        ),
        Lead(
            tenant_id=business.id,
            customer_phone="+11234567893",
            customer_name="Dave Brown",
            qualification_status="converted",
        ),
        Lead(
            tenant_id=business.id,
            customer_phone="+11234567894",
            customer_name="Eve Green",
            qualification_status="lost",
        ),
    ]
    
    for lead in leads:
        db.add(lead)
    
    await db.commit()
    
    # Refresh all leads to get IDs
    for lead in leads:
        await db.refresh(lead)
    
    return business, leads


@pytest.fixture
async def other_business_with_leads(db: AsyncSession):
    """Create another business with leads for tenant isolation tests"""
    business = Business(
        name="Other Test Business",
        whatsapp_phone_number="+19876543210",
    )
    db.add(business)
    await db.flush()
    
    leads = [
        Lead(
            tenant_id=business.id,
            customer_phone="+15551234567",
            customer_name="Frank Miller",
            qualification_status="new",
        ),
        Lead(
            tenant_id=business.id,
            customer_phone="+15551234568",
            customer_name="Grace Lee",
            qualification_status="qualified",
        ),
    ]
    
    for lead in leads:
        db.add(lead)
    
    await db.commit()
    
    for lead in leads:
        await db.refresh(lead)
    
    await db.refresh(business)
    return business, leads


# ==================== CREATE LEAD TESTS ====================


@pytest.mark.asyncio
class TestCreateLeadEndpoint:
    """Test POST /api/v1/leads endpoint"""
    
    async def test_create_lead_success(self, authenticated_client: AsyncClient):
        """Test successful lead creation with all fields"""
        lead_data = {
            "customer_phone": "+11234567895",
            "customer_name": "Test Customer",
            "customer_email": "test@example.com",
            "service_interest": "Dental checkup",
            "qualification_status": "new",
            "notes": "Interested in appointment next week",
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 201
        data = response.json()
        
        # Verify lead was created with correct data
        assert data["customer_phone"] == "+11234567895"
        assert data["customer_name"] == "Test Customer"
        assert data["customer_email"] == "test@example.com"
        assert data["service_interest"] == "Dental checkup"
        assert data["qualification_status"] == "new"
        assert data["notes"] == "Interested in appointment next week"
        assert "id" in data
        assert "tenant_id" in data
        assert "created_at" in data
        assert "updated_at" in data
    
    async def test_create_lead_minimal_fields(self, authenticated_client: AsyncClient):
        """Test lead creation with only required fields"""
        lead_data = {
            "customer_phone": "+11234567896",
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 201
        data = response.json()
        
        assert data["customer_phone"] == "+11234567896"
        assert data["qualification_status"] == "new"  # Default value
        assert data["customer_name"] is None
        assert data["customer_email"] is None
    
    async def test_create_lead_with_conversation_id(
        self, authenticated_client: AsyncClient, db: AsyncSession, test_user_and_business
    ):
        """Test lead creation linked to a conversation"""
        user, business, _ = test_user_and_business
        
        # Create a conversation
        conversation = Conversation(
            tenant_id=business.id,
            customer_phone_number="+11234567897",
            customer_name="Linked Customer",
            status="active",
        )
        db.add(conversation)
        await db.commit()
        await db.refresh(conversation)
        
        lead_data = {
            "customer_phone": "+11234567897",
            "customer_name": "Linked Customer",
            "conversation_id": str(conversation.id),
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 201
        data = response.json()
        assert data["conversation_id"] == str(conversation.id)
    
    async def test_create_lead_duplicate_prevention(self, authenticated_client: AsyncClient):
        """Test that duplicate leads with same phone are prevented (updates existing)"""
        phone = "+11234567898"
        
        # Create first lead
        lead_data_1 = {
            "customer_phone": phone,
            "customer_name": "Original Name",
            "service_interest": "Original interest",
            "qualification_status": "new",
        }
        response1 = await authenticated_client.post("/api/v1/leads", json=lead_data_1)
        assert response1.status_code == 201
        lead1_id = response1.json()["id"]
        
        # Try to create second lead with same phone - should update existing
        lead_data_2 = {
            "customer_phone": phone,
            "customer_name": "Updated Name",
            "service_interest": "Updated interest",
            "qualification_status": "qualified",
        }
        response2 = await authenticated_client.post("/api/v1/leads", json=lead_data_2)
        assert response2.status_code == 201
        lead2_data = response2.json()
        
        # Should return same lead ID with updated data
        assert lead2_data["id"] == lead1_id
        assert lead2_data["customer_name"] == "Updated Name"
        assert lead2_data["service_interest"] == "Updated interest"
        assert lead2_data["qualification_status"] == "qualified"
    
    async def test_create_lead_invalid_phone_empty(self, authenticated_client: AsyncClient):
        """Test that empty phone number is rejected"""
        lead_data = {
            "customer_phone": "   ",  # Empty/whitespace
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 422  # Validation error
    
    async def test_create_lead_invalid_email_format(self, authenticated_client: AsyncClient):
        """Test that invalid email format is rejected"""
        lead_data = {
            "customer_phone": "+11234567899",
            "customer_email": "not-an-email",
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 422  # Validation error
    
    async def test_create_lead_invalid_qualification_status(self, authenticated_client: AsyncClient):
        """Test that invalid qualification status is rejected"""
        lead_data = {
            "customer_phone": "+11234567899",
            "qualification_status": "invalid_status",
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 422  # Validation error
    
    async def test_create_lead_all_valid_statuses(self, authenticated_client: AsyncClient):
        """Test creating leads with all valid qualification statuses"""
        valid_statuses = ["new", "qualified", "contacted", "converted", "lost"]
        
        for i, status in enumerate(valid_statuses):
            lead_data = {
                "customer_phone": f"+1123456780{i}",
                "qualification_status": status,
            }
            
            response = await authenticated_client.post("/api/v1/leads", json=lead_data)
            
            assert response.status_code == 201
            assert response.json()["qualification_status"] == status
    
    async def test_create_lead_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        lead_data = {
            "customer_phone": "+11234567899",
        }
        
        response = await client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 401
    
    async def test_create_lead_phone_too_short(self, authenticated_client: AsyncClient):
        """Test that phone number too short is rejected"""
        lead_data = {
            "customer_phone": "+12345",  # Too short
        }
        
        response = await authenticated_client.post("/api/v1/leads", json=lead_data)
        
        assert response.status_code == 422


# ==================== LIST LEADS TESTS ====================


@pytest.mark.asyncio
class TestListLeadsEndpoint:
    """Test GET /api/v1/leads endpoint"""
    
    async def test_list_leads_success(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test successful listing of all leads"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get("/api/v1/leads")
        
        assert response.status_code == 200
        data = response.json()
        
        assert "leads" in data
        assert "total" in data
        assert "limit" in data
        assert "offset" in data
        
        # Should return all 5 test leads
        assert data["total"] == 5
        assert len(data["leads"]) == 5
        
        # Verify leads are ordered by created_at descending (newest first)
        # The last created lead should be first in the list
        assert data["leads"][0]["customer_name"] == "Eve Green"
    
    async def test_list_leads_empty(self, authenticated_client: AsyncClient):
        """Test listing leads when none exist"""
        response = await authenticated_client.get("/api/v1/leads")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["leads"] == []
        assert data["total"] == 0
    
    async def test_list_leads_filtered_by_status_new(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test filtering leads by qualification status 'new'"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=new"
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert len(data["leads"]) == 1
        assert data["leads"][0]["qualification_status"] == "new"
        assert data["leads"][0]["customer_name"] == "Alice Johnson"
    
    async def test_list_leads_filtered_by_status_qualified(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test filtering leads by qualification status 'qualified'"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=qualified"
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert len(data["leads"]) == 1
        assert data["leads"][0]["qualification_status"] == "qualified"
        assert data["leads"][0]["customer_name"] == "Bob Smith"
    
    async def test_list_leads_filtered_by_status_contacted(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test filtering leads by qualification status 'contacted'"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=contacted"
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["qualification_status"] == "contacted"
    
    async def test_list_leads_filtered_by_status_converted(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test filtering leads by qualification status 'converted'"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=converted"
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["qualification_status"] == "converted"
    
    async def test_list_leads_filtered_by_status_lost(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test filtering leads by qualification status 'lost'"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=lost"
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["qualification_status"] == "lost"
    
    async def test_list_leads_search_by_name(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test searching leads by customer name"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get("/api/v1/leads?search=Alice")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["customer_name"] == "Alice Johnson"
    
    async def test_list_leads_search_by_phone(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test searching leads by phone number"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get("/api/v1/leads?search=7890")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["customer_phone"] == "+11234567890"
    
    async def test_list_leads_search_by_email(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test searching leads by email"""
        business, leads = business_with_leads
        
        response = await authenticated_client.get("/api/v1/leads?search=bob@example")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["total"] == 1
        assert data["leads"][0]["customer_email"] == "bob@example.com"
    
    async def test_list_leads_search_case_insensitive(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test that search is case-insensitive"""
        business, leads = business_with_leads
        
        # Search with different cases
        response1 = await authenticated_client.get("/api/v1/leads?search=ALICE")
        response2 = await authenticated_client.get("/api/v1/leads?search=alice")
        response3 = await authenticated_client.get("/api/v1/leads?search=AlIcE")
        
        assert response1.status_code == 200
        assert response2.status_code == 200
        assert response3.status_code == 200
        
        # All should return the same result
        assert response1.json()["total"] == 1
        assert response2.json()["total"] == 1
        assert response3.json()["total"] == 1
    
    async def test_list_leads_pagination(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test lead listing pagination"""
        business, leads = business_with_leads
        
        # Get first page (limit 2)
        response1 = await authenticated_client.get("/api/v1/leads?limit=2&offset=0")
        assert response1.status_code == 200
        page1 = response1.json()
        assert len(page1["leads"]) == 2
        assert page1["total"] == 5
        assert page1["limit"] == 2
        assert page1["offset"] == 0
        
        # Get second page
        response2 = await authenticated_client.get("/api/v1/leads?limit=2&offset=2")
        assert response2.status_code == 200
        page2 = response2.json()
        assert len(page2["leads"]) == 2
        assert page2["total"] == 5
        
        # Get third page (remaining 1)
        response3 = await authenticated_client.get("/api/v1/leads?limit=2&offset=4")
        assert response3.status_code == 200
        page3 = response3.json()
        assert len(page3["leads"]) == 1
        assert page3["total"] == 5
        
        # Verify no duplicates across pages
        all_ids = (
            [l["id"] for l in page1["leads"]]
            + [l["id"] for l in page2["leads"]]
            + [l["id"] for l in page3["leads"]]
        )
        assert len(all_ids) == len(set(all_ids))
    
    async def test_list_leads_pagination_max_limit(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test that pagination limit cannot exceed 100"""
        response = await authenticated_client.get("/api/v1/leads?limit=150")
        
        # Should be rejected with validation error
        assert response.status_code == 422
    
    async def test_list_leads_pagination_negative_offset(
        self, authenticated_client: AsyncClient
    ):
        """Test that negative offset is rejected"""
        response = await authenticated_client.get("/api/v1/leads?offset=-1")
        
        assert response.status_code == 422
    
    async def test_list_leads_invalid_status_filter(
        self, authenticated_client: AsyncClient
    ):
        """Test that invalid qualification status filter is rejected"""
        response = await authenticated_client.get(
            "/api/v1/leads?qualification_status=invalid"
        )
        
        assert response.status_code == 400
        assert "Invalid qualification_status" in response.json()["detail"]
    
    async def test_list_leads_tenant_isolation(
        self,
        authenticated_client: AsyncClient,
        client: AsyncClient,
        business_with_leads,
        other_business_with_leads,
        db: AsyncSession,
    ):
        """Test that users only see leads for their own business"""
        business1, leads1 = business_with_leads
        business2, leads2 = other_business_with_leads
        
        # authenticated_client is for business1
        response1 = await authenticated_client.get("/api/v1/leads")
        assert response1.status_code == 200
        data1 = response1.json()
        
        # Should only see business1's 5 leads
        assert data1["total"] == 5
        lead_ids1 = {l["id"] for l in data1["leads"]}
        
        # Verify all returned leads belong to business1
        for lead_data in data1["leads"]:
            assert lead_data["tenant_id"] == str(business1.id)
        
        # Create a user for business2 and authenticate
        from app.models.user import User
        from app.core.security import get_password_hash
        
        user2 = User(
            email="business2owner@test.com",
            hashed_password=get_password_hash("TestPassword123"),
            full_name="Business 2 Owner",
            role="business_owner",
            is_active=True,
            tenant_id=business2.id,
        )
        db.add(user2)
        await db.commit()
        
        # Login as business2 user
        login_data = {"email": "business2owner@test.com", "password": "TestPassword123"}
        login_response = await client.post("/api/v1/auth/login", json=login_data)
        token2 = login_response.json()["access_token"]
        
        headers2 = {"Authorization": f"Bearer {token2}"}
        response2 = await client.get("/api/v1/leads", headers=headers2)
        assert response2.status_code == 200
        data2 = response2.json()
        
        # Should only see business2's 2 leads
        assert data2["total"] == 2
        
        # Verify all returned leads belong to business2
        for lead_data in data2["leads"]:
            assert lead_data["tenant_id"] == str(business2.id)
        
        # Verify no overlap in lead IDs
        lead_ids2 = {l["id"] for l in data2["leads"]}
        assert lead_ids1.isdisjoint(lead_ids2)
    
    async def test_list_leads_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        response = await client.get("/api/v1/leads")
        
        assert response.status_code == 401


# ==================== GET SINGLE LEAD TESTS ====================


@pytest.mark.asyncio
class TestGetLeadEndpoint:
    """Test GET /api/v1/leads/{lead_id} endpoint"""
    
    async def test_get_lead_success(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test successful retrieval of a single lead"""
        business, leads = business_with_leads
        lead = leads[0]  # Alice Johnson
        
        response = await authenticated_client.get(f"/api/v1/leads/{lead.id}")
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["id"] == str(lead.id)
        assert data["customer_name"] == "Alice Johnson"
        assert data["customer_phone"] == "+11234567890"
        assert data["customer_email"] == "alice@example.com"
        assert data["service_interest"] == "Dental cleaning"
        assert data["qualification_status"] == "new"
        assert data["notes"] == "First contact"
    
    async def test_get_lead_not_found(self, authenticated_client: AsyncClient):
        """Test retrieval of non-existent lead"""
        fake_id = uuid.uuid4()
        response = await authenticated_client.get(f"/api/v1/leads/{fake_id}")
        
        assert response.status_code == 404
        assert "Lead not found" in response.json()["detail"]
    
    async def test_get_lead_invalid_uuid(self, authenticated_client: AsyncClient):
        """Test retrieval with invalid UUID format"""
        response = await authenticated_client.get("/api/v1/leads/not-a-uuid")
        
        assert response.status_code == 422
    
    async def test_get_lead_tenant_isolation(
        self,
        authenticated_client: AsyncClient,
        client: AsyncClient,
        business_with_leads,
        other_business_with_leads,
        db: AsyncSession,
    ):
        """Test that users cannot access leads from other businesses"""
        business1, leads1 = business_with_leads
        business2, leads2 = other_business_with_leads
        
        # Try to access business2's lead with business1's credentials
        business2_lead_id = leads2[0].id
        response = await authenticated_client.get(f"/api/v1/leads/{business2_lead_id}")
        
        # Should return 404 (not found) due to tenant filtering
        assert response.status_code == 404
    
    async def test_get_lead_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        fake_id = uuid.uuid4()
        response = await client.get(f"/api/v1/leads/{fake_id}")
        
        assert response.status_code == 401


# ==================== UPDATE LEAD TESTS ====================


@pytest.mark.asyncio
class TestUpdateLeadEndpoint:
    """Test PUT /api/v1/leads/{lead_id} endpoint"""
    
    async def test_update_lead_success(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test successful lead update"""
        business, leads = business_with_leads
        lead = leads[0]  # Alice Johnson - status "new"
        
        update_data = {
            "customer_name": "Alice Johnson-Smith",
            "customer_email": "alice.smith@example.com",
            "qualification_status": "qualified",
            "notes": "Called back, very interested",
        }
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{lead.id}", json=update_data
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["id"] == str(lead.id)
        assert data["customer_name"] == "Alice Johnson-Smith"
        assert data["customer_email"] == "alice.smith@example.com"
        assert data["qualification_status"] == "qualified"
        assert data["notes"] == "Called back, very interested"
        # Phone should remain unchanged
        assert data["customer_phone"] == "+11234567890"
    
    async def test_update_lead_partial(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test partial lead update (only some fields)"""
        business, leads = business_with_leads
        lead = leads[0]
        
        # Update only qualification_status
        update_data = {"qualification_status": "contacted"}
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{lead.id}", json=update_data
        )
        
        assert response.status_code == 200
        data = response.json()
        
        assert data["qualification_status"] == "contacted"
        # Other fields should remain unchanged
        assert data["customer_name"] == "Alice Johnson"
        assert data["customer_email"] == "alice@example.com"
    
    async def test_update_lead_all_valid_statuses(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test updating lead to all valid qualification statuses"""
        business, leads = business_with_leads
        lead = leads[0]
        
        valid_statuses = ["new", "qualified", "contacted", "converted", "lost"]
        
        for status in valid_statuses:
            update_data = {"qualification_status": status}
            response = await authenticated_client.put(
                f"/api/v1/leads/{lead.id}", json=update_data
            )
            
            assert response.status_code == 200
            assert response.json()["qualification_status"] == status
    
    async def test_update_lead_invalid_status(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test that invalid qualification status is rejected"""
        business, leads = business_with_leads
        lead = leads[0]
        
        update_data = {"qualification_status": "invalid_status"}
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{lead.id}", json=update_data
        )
        
        assert response.status_code == 422
    
    async def test_update_lead_invalid_email_format(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test that invalid email format is rejected"""
        business, leads = business_with_leads
        lead = leads[0]
        
        update_data = {"customer_email": "not-an-email"}
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{lead.id}", json=update_data
        )
        
        assert response.status_code == 422
    
    async def test_update_lead_not_found(self, authenticated_client: AsyncClient):
        """Test updating non-existent lead"""
        fake_id = uuid.uuid4()
        update_data = {"qualification_status": "qualified"}
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{fake_id}", json=update_data
        )
        
        assert response.status_code == 404
    
    async def test_update_lead_tenant_isolation(
        self,
        authenticated_client: AsyncClient,
        business_with_leads,
        other_business_with_leads,
    ):
        """Test that users cannot update leads from other businesses"""
        business1, leads1 = business_with_leads
        business2, leads2 = other_business_with_leads
        
        # Try to update business2's lead with business1's credentials
        business2_lead_id = leads2[0].id
        update_data = {"qualification_status": "qualified"}
        
        response = await authenticated_client.put(
            f"/api/v1/leads/{business2_lead_id}", json=update_data
        )
        
        # Should return 404 due to tenant filtering
        assert response.status_code == 404
    
    async def test_update_lead_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        fake_id = uuid.uuid4()
        update_data = {"qualification_status": "qualified"}
        
        response = await client.put(f"/api/v1/leads/{fake_id}", json=update_data)
        
        assert response.status_code == 401
    
    async def test_update_lead_empty_payload(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test updating with empty payload returns current state"""
        business, leads = business_with_leads
        lead = leads[0]
        
        # Get current state
        response1 = await authenticated_client.get(f"/api/v1/leads/{lead.id}")
        original_data = response1.json()
        
        # Update with empty payload
        update_data = {}
        response2 = await authenticated_client.put(
            f"/api/v1/leads/{lead.id}", json=update_data
        )
        
        assert response2.status_code == 200
        updated_data = response2.json()
        
        # All fields should remain unchanged
        assert updated_data["customer_name"] == original_data["customer_name"]
        assert updated_data["qualification_status"] == original_data["qualification_status"]


# ==================== DELETE LEAD TESTS ====================


@pytest.mark.asyncio
class TestDeleteLeadEndpoint:
    """Test DELETE /api/v1/leads/{lead_id} endpoint"""
    
    async def test_delete_lead_success(
        self, authenticated_client: AsyncClient, business_with_leads
    ):
        """Test successful lead deletion"""
        business, leads = business_with_leads
        lead = leads[0]
        
        response = await authenticated_client.delete(f"/api/v1/leads/{lead.id}")
        
        assert response.status_code == 204
        
        # Verify lead is deleted
        get_response = await authenticated_client.get(f"/api/v1/leads/{lead.id}")
        assert get_response.status_code == 404
    
    async def test_delete_lead_not_found(self, authenticated_client: AsyncClient):
        """Test deleting non-existent lead"""
        fake_id = uuid.uuid4()
        
        response = await authenticated_client.delete(f"/api/v1/leads/{fake_id}")
        
        assert response.status_code == 404
    
    async def test_delete_lead_tenant_isolation(
        self,
        authenticated_client: AsyncClient,
        business_with_leads,
        other_business_with_leads,
    ):
        """Test that users cannot delete leads from other businesses"""
        business1, leads1 = business_with_leads
        business2, leads2 = other_business_with_leads
        
        # Try to delete business2's lead with business1's credentials
        business2_lead_id = leads2[0].id
        
        response = await authenticated_client.delete(f"/api/v1/leads/{business2_lead_id}")
        
        # Should return 404 due to tenant filtering
        assert response.status_code == 404
    
    async def test_delete_lead_unauthorized(self, client: AsyncClient):
        """Test that unauthenticated requests are rejected"""
        fake_id = uuid.uuid4()
        
        response = await client.delete(f"/api/v1/leads/{fake_id}")
        
        assert response.status_code == 401
    
    async def test_delete_lead_invalid_uuid(self, authenticated_client: AsyncClient):
        """Test deletion with invalid UUID format"""
        response = await authenticated_client.delete("/api/v1/leads/not-a-uuid")
        
        assert response.status_code == 422


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
