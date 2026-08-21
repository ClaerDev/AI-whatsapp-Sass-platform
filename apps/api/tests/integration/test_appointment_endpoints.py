"""Integration tests for appointment API endpoints

Testing Requirements: 20.2 (Integration tests for API endpoints)
Requirements: 18.6, 18.7
"""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.user import User
from app.core.security import get_password_hash


@pytest.mark.asyncio
class TestAppointmentEndpoints:
    """Test suite for appointment API endpoints"""

    @pytest.fixture
    async def test_business(self, db_session: AsyncSession) -> Business:
        """Create a test business"""
        business = Business(
            name="Test Clinic",
            business_hours={
                "monday": {"open": "09:00", "close": "17:00"},
                "tuesday": {"open": "09:00", "close": "17:00"},
                "wednesday": {"open": "09:00", "close": "17:00"},
                "thursday": {"open": "09:00", "close": "17:00"},
                "friday": {"open": "09:00", "close": "17:00"},
            },
        )
        db_session.add(business)
        await db_session.commit()
        await db_session.refresh(business)
        return business

    @pytest.fixture
    async def test_user(
        self, db_session: AsyncSession, test_business: Business
    ) -> User:
        """Create a test user"""
        user = User(
            tenant_id=test_business.id,
            email="owner@testclinic.com",
            hashed_password=get_password_hash("testpass123"),
            full_name="Test Owner",
            role="business_owner",
        )
        db_session.add(user)
        await db_session.commit()
        await db_session.refresh(user)
        return user

    @pytest.fixture
    async def auth_headers(self, client: AsyncClient, test_user: User) -> dict:
        """Get authentication headers with JWT token"""
        response = await client.post(
            "/api/v1/auth/login",
            json={"email": test_user.email, "password": "testpass123"},
        )
        assert response.status_code == 200
        token = response.json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    async def test_create_appointment_success(
        self,
        client: AsyncClient,
        auth_headers: dict,
        test_business: Business,
    ):
        """Test successful appointment creation via API"""
        # Use next Monday at 10 AM
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "customer_email": "john@example.com",
                "service_type": "Consultation",
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
                "status": "pending",
            },
        )

        assert response.status_code == 201
        data = response.json()
        assert data["customer_name"] == "John Doe"
        assert data["customer_phone"] == "+1234567890"
        assert data["status"] == "pending"
        assert data["tenant_id"] == str(test_business.id)

    async def test_create_appointment_validation_error(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test appointment creation with invalid data"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
        end_time = start_time - timedelta(hours=1)  # End before start

        response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            },
        )

        assert response.status_code == 422  # Validation error

    async def test_list_appointments(
        self,
        client: AsyncClient,
        auth_headers: dict,
        test_business: Business,
    ):
        """Test listing appointments via API"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create a few appointments
        for i in range(3):
            await client.post(
                "/api/v1/appointments",
                headers=auth_headers,
                json={
                    "customer_name": f"Customer {i}",
                    "customer_phone": f"+123456789{i}",
                    "start_time": (start_time + timedelta(hours=i)).isoformat(),
                    "end_time": (start_time + timedelta(hours=i + 1)).isoformat(),
                },
            )

        # List appointments
        response = await client.get("/api/v1/appointments", headers=auth_headers)

        assert response.status_code == 200
        data = response.json()
        assert data["total"] >= 3
        assert len(data["appointments"]) >= 3

    async def test_list_appointments_with_status_filter(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test listing appointments with status filter"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointments with different statuses
        await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Pending Customer",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
                "status": "pending",
            },
        )

        await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Confirmed Customer",
                "customer_phone": "+1234567891",
                "start_time": (start_time + timedelta(hours=2)).isoformat(),
                "end_time": (start_time + timedelta(hours=3)).isoformat(),
                "status": "confirmed",
            },
        )

        # Filter by confirmed status
        response = await client.get(
            "/api/v1/appointments?status=confirmed", headers=auth_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert all(appt["status"] == "confirmed" for appt in data["appointments"])

    async def test_get_appointment(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test getting a specific appointment"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointment
        create_response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Jane Smith",
                "customer_phone": "+1234567891",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )

        appointment_id = create_response.json()["id"]

        # Get appointment
        response = await client.get(
            f"/api/v1/appointments/{appointment_id}", headers=auth_headers
        )

        assert response.status_code == 200
        data = response.json()
        assert data["customer_name"] == "Jane Smith"

    async def test_get_appointment_not_found(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test getting non-existent appointment"""
        fake_id = str(uuid.uuid4())
        response = await client.get(
            f"/api/v1/appointments/{fake_id}", headers=auth_headers
        )

        assert response.status_code == 404

    async def test_update_appointment(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test updating an appointment"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointment
        create_response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )

        appointment_id = create_response.json()["id"]

        # Update appointment
        response = await client.put(
            f"/api/v1/appointments/{appointment_id}",
            headers=auth_headers,
            json={
                "status": "confirmed",
                "notes": "Confirmed with patient",
            },
        )

        assert response.status_code == 200
        data = response.json()
        assert data["status"] == "confirmed"
        assert data["notes"] == "Confirmed with patient"

    async def test_delete_appointment(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test deleting (canceling) an appointment"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointment
        create_response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "John Doe",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )

        appointment_id = create_response.json()["id"]

        # Delete appointment
        response = await client.delete(
            f"/api/v1/appointments/{appointment_id}", headers=auth_headers
        )

        assert response.status_code == 204

        # Verify it's gone
        get_response = await client.get(
            f"/api/v1/appointments/{appointment_id}", headers=auth_headers
        )
        assert get_response.status_code == 404

    async def test_appointment_endpoints_require_authentication(
        self,
        client: AsyncClient,
    ):
        """Test that appointment endpoints require authentication"""
        # Try to list appointments without auth
        response = await client.get("/api/v1/appointments")
        assert response.status_code == 401

        # Try to get appointment without auth
        fake_id = str(uuid.uuid4())
        response = await client.get(f"/api/v1/appointments/{fake_id}")
        assert response.status_code == 401

    async def test_tenant_isolation(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ):
        """Test that appointments are isolated by tenant"""
        # Create two businesses
        business1 = Business(name="Clinic 1")
        business2 = Business(name="Clinic 2")
        db_session.add_all([business1, business2])
        await db_session.commit()
        await db_session.refresh(business1)
        await db_session.refresh(business2)

        # Create users for each business
        user1 = User(
            tenant_id=business1.id,
            email="owner1@clinic1.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 1",
            role="business_owner",
        )
        user2 = User(
            tenant_id=business2.id,
            email="owner2@clinic2.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 2",
            role="business_owner",
        )
        db_session.add_all([user1, user2])
        await db_session.commit()

        # Get auth tokens for both users
        response1 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner1@clinic1.com", "password": "pass123"},
        )
        token1 = response1.json()["access_token"]
        headers1 = {"Authorization": f"Bearer {token1}"}

        response2 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner2@clinic2.com", "password": "pass123"},
        )
        token2 = response2.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # Create appointment for business1
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        create_response = await client.post(
            "/api/v1/appointments",
            headers=headers1,
            json={
                "customer_name": "Customer 1",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )
        appointment_id = create_response.json()["id"]

        # User from business2 should NOT see business1's appointment
        response = await client.get(
            f"/api/v1/appointments/{appointment_id}", headers=headers2
        )
        assert response.status_code == 404

        # User from business1 SHOULD see their own appointment
        response = await client.get(
            f"/api/v1/appointments/{appointment_id}", headers=headers1
        )
        assert response.status_code == 200

    async def test_list_appointments_with_date_range_filter(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test filtering appointments by date range"""
        base_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        base_time = base_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointments on different days
        await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Early Customer",
                "customer_phone": "+1111111111",
                "start_time": base_time.isoformat(),
                "end_time": (base_time + timedelta(hours=1)).isoformat(),
            },
        )

        middle_time = base_time + timedelta(days=3)
        await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Middle Customer",
                "customer_phone": "+2222222222",
                "start_time": middle_time.isoformat(),
                "end_time": (middle_time + timedelta(hours=1)).isoformat(),
            },
        )

        late_time = base_time + timedelta(days=6)
        await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Late Customer",
                "customer_phone": "+3333333333",
                "start_time": late_time.isoformat(),
                "end_time": (late_time + timedelta(hours=1)).isoformat(),
            },
        )

        # Filter to get only middle appointment
        start_date = base_time + timedelta(days=1)
        end_date = base_time + timedelta(days=5)

        response = await client.get(
            f"/api/v1/appointments?start_date={start_date.isoformat()}&end_date={end_date.isoformat()}",
            headers=auth_headers,
        )

        assert response.status_code == 200
        data = response.json()
        assert len(data["appointments"]) == 1
        assert data["appointments"][0]["customer_name"] == "Middle Customer"

    async def test_create_appointment_outside_business_hours(
        self,
        client: AsyncClient,
        auth_headers: dict,
        test_business: Business,
    ):
        """Test that appointments outside business hours are rejected"""
        # Try to book on Saturday (closed day)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        days_ahead = 5 - now.weekday()  # Saturday is 5
        if days_ahead <= 0:
            days_ahead += 7
        saturday = now + timedelta(days=days_ahead)
        start_time = saturday.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Weekend Customer",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": end_time.isoformat(),
            },
        )

        assert response.status_code == 400
        assert "closed" in response.json()["detail"].lower()

    async def test_update_appointment_tenant_isolation(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ):
        """Test that users cannot update appointments from other tenants"""
        # Create two businesses
        business1 = Business(name="Clinic 1")
        business2 = Business(name="Clinic 2")
        db_session.add_all([business1, business2])
        await db_session.commit()
        await db_session.refresh(business1)
        await db_session.refresh(business2)

        # Create users for each business
        user1 = User(
            tenant_id=business1.id,
            email="owner1@clinic1.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 1",
            role="business_owner",
        )
        user2 = User(
            tenant_id=business2.id,
            email="owner2@clinic2.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 2",
            role="business_owner",
        )
        db_session.add_all([user1, user2])
        await db_session.commit()

        # Get auth tokens
        response1 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner1@clinic1.com", "password": "pass123"},
        )
        token1 = response1.json()["access_token"]
        headers1 = {"Authorization": f"Bearer {token1}"}

        response2 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner2@clinic2.com", "password": "pass123"},
        )
        token2 = response2.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # Create appointment for business1
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        create_response = await client.post(
            "/api/v1/appointments",
            headers=headers1,
            json={
                "customer_name": "Customer 1",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )
        appointment_id = create_response.json()["id"]

        # User from business2 should NOT be able to update business1's appointment
        response = await client.put(
            f"/api/v1/appointments/{appointment_id}",
            headers=headers2,
            json={"status": "confirmed"},
        )
        assert response.status_code == 404

    async def test_delete_appointment_tenant_isolation(
        self,
        client: AsyncClient,
        db_session: AsyncSession,
    ):
        """Test that users cannot delete appointments from other tenants"""
        # Create two businesses
        business1 = Business(name="Clinic 1")
        business2 = Business(name="Clinic 2")
        db_session.add_all([business1, business2])
        await db_session.commit()
        await db_session.refresh(business1)
        await db_session.refresh(business2)

        # Create users for each business
        user1 = User(
            tenant_id=business1.id,
            email="owner1@clinic1.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 1",
            role="business_owner",
        )
        user2 = User(
            tenant_id=business2.id,
            email="owner2@clinic2.com",
            hashed_password=get_password_hash("pass123"),
            full_name="Owner 2",
            role="business_owner",
        )
        db_session.add_all([user1, user2])
        await db_session.commit()

        # Get auth tokens
        response1 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner1@clinic1.com", "password": "pass123"},
        )
        token1 = response1.json()["access_token"]
        headers1 = {"Authorization": f"Bearer {token1}"}

        response2 = await client.post(
            "/api/v1/auth/login",
            json={"email": "owner2@clinic2.com", "password": "pass123"},
        )
        token2 = response2.json()["access_token"]
        headers2 = {"Authorization": f"Bearer {token2}"}

        # Create appointment for business1
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        create_response = await client.post(
            "/api/v1/appointments",
            headers=headers1,
            json={
                "customer_name": "Customer 1",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
            },
        )
        appointment_id = create_response.json()["id"]

        # User from business2 should NOT be able to delete business1's appointment
        response = await client.delete(
            f"/api/v1/appointments/{appointment_id}", headers=headers2
        )
        assert response.status_code == 404

        # Verify appointment still exists for business1
        get_response = await client.get(
            f"/api/v1/appointments/{appointment_id}", headers=headers1
        )
        assert get_response.status_code == 200

    async def test_list_appointments_pagination(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test pagination in appointment listing"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create 10 appointments
        for i in range(10):
            await client.post(
                "/api/v1/appointments",
                headers=auth_headers,
                json={
                    "customer_name": f"Customer {i}",
                    "customer_phone": f"+123456789{i}",
                    "start_time": (start_time + timedelta(hours=i)).isoformat(),
                    "end_time": (start_time + timedelta(hours=i + 1)).isoformat(),
                },
            )

        # Get first page (limit 3, offset 0)
        response = await client.get(
            "/api/v1/appointments?limit=3&offset=0", headers=auth_headers
        )
        assert response.status_code == 200
        page1 = response.json()
        assert len(page1["appointments"]) == 3
        assert page1["total"] >= 10

        # Get second page (limit 3, offset 3)
        response = await client.get(
            "/api/v1/appointments?limit=3&offset=3", headers=auth_headers
        )
        assert response.status_code == 200
        page2 = response.json()
        assert len(page2["appointments"]) == 3

        # Verify pages don't overlap
        page1_ids = {a["id"] for a in page1["appointments"]}
        page2_ids = {a["id"] for a in page2["appointments"]}
        assert len(page1_ids.intersection(page2_ids)) == 0

    async def test_invalid_status_filter(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test that invalid status filters return 400 error"""
        response = await client.get(
            "/api/v1/appointments?status=invalid_status", headers=auth_headers
        )

        assert response.status_code == 400
        assert "Invalid status" in response.json()["detail"]

    async def test_appointment_status_transitions(
        self,
        client: AsyncClient,
        auth_headers: dict,
    ):
        """Test all valid status transitions"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointment
        create_response = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Test Customer",
                "customer_phone": "+1234567890",
                "start_time": start_time.isoformat(),
                "end_time": (start_time + timedelta(hours=1)).isoformat(),
                "status": "pending",
            },
        )
        appointment_id = create_response.json()["id"]

        # Test transition: pending -> confirmed
        response = await client.put(
            f"/api/v1/appointments/{appointment_id}",
            headers=auth_headers,
            json={"status": "confirmed"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "confirmed"

        # Test transition: confirmed -> completed
        response = await client.put(
            f"/api/v1/appointments/{appointment_id}",
            headers=auth_headers,
            json={"status": "completed"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        # Create another appointment for canceled status
        create_response2 = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Test Customer 2",
                "customer_phone": "+1234567891",
                "start_time": (start_time + timedelta(hours=2)).isoformat(),
                "end_time": (start_time + timedelta(hours=3)).isoformat(),
            },
        )
        appointment_id2 = create_response2.json()["id"]

        # Test transition: pending -> canceled
        response = await client.put(
            f"/api/v1/appointments/{appointment_id2}",
            headers=auth_headers,
            json={"status": "canceled"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "canceled"

        # Create another appointment for rescheduled status
        create_response3 = await client.post(
            "/api/v1/appointments",
            headers=auth_headers,
            json={
                "customer_name": "Test Customer 3",
                "customer_phone": "+1234567892",
                "start_time": (start_time + timedelta(hours=4)).isoformat(),
                "end_time": (start_time + timedelta(hours=5)).isoformat(),
            },
        )
        appointment_id3 = create_response3.json()["id"]

        # Test transition: pending -> rescheduled
        response = await client.put(
            f"/api/v1/appointments/{appointment_id3}",
            headers=auth_headers,
            json={"status": "rescheduled"},
        )
        assert response.status_code == 200
        assert response.json()["status"] == "rescheduled"
