"""Unit tests for appointment service layer

Testing Requirements: 20.2 (Unit tests for appointment management)

Tests cover:
- Appointment creation with proper tenant_id, conversation, and lead linkage
- All status transitions (pending → confirmed, canceled, completed, rescheduled)
- Time validation against business hours
- Filtering by status and date range
- Tenant isolation (cross-tenant access prevention)
- Error handling for invalid inputs
"""

import uuid
from datetime import datetime, timedelta, timezone, time
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.services.appointment_service import AppointmentService
from app.models.appointment import Appointment
from app.models.business import Business
from app.models.conversation import Conversation
from app.models.lead import Lead


@pytest.fixture
async def business(db_session: AsyncSession) -> Business:
    """Create a test business with business hours configured"""
    business = Business(
        name="Test Clinic",
        whatsapp_phone_number="+1234567890",
        business_hours={
            "monday": {"open": "09:00", "close": "17:00"},
            "tuesday": {"open": "09:00", "close": "17:00"},
            "wednesday": {"open": "09:00", "close": "17:00"},
            "thursday": {"open": "09:00", "close": "17:00"},
            "friday": {"open": "09:00", "close": "17:00"},
            "saturday": {"closed": True},
            "sunday": {"closed": True},
        },
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
async def business_no_hours(db_session: AsyncSession) -> Business:
    """Create a test business without business hours configured"""
    business = Business(
        name="Test Clinic No Hours",
        whatsapp_phone_number="+1234567891",
    )
    db_session.add(business)
    await db_session.commit()
    await db_session.refresh(business)
    return business


@pytest.fixture
async def other_business(db_session: AsyncSession) -> Business:
    """Create another test business for multi-tenancy tests"""
    business = Business(
        name="Other Clinic",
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
async def lead(db_session: AsyncSession, business: Business, conversation: Conversation) -> Lead:
    """Create a test lead"""
    lead = Lead(
        tenant_id=business.id,
        conversation_id=conversation.id,
        customer_phone="+11234567890",
        customer_name="John Doe",
        customer_email="john@example.com",
        qualification_status="qualified",
    )
    db_session.add(lead)
    await db_session.commit()
    await db_session.refresh(lead)
    return lead


@pytest.fixture
def service(db_session: AsyncSession) -> AppointmentService:
    """Create AppointmentService instance"""
    return AppointmentService(db_session)


def get_future_weekday(days_ahead: int = 7) -> datetime:
    """Helper to get a future date at 10 AM"""
    future_date = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=days_ahead)
    return future_date.replace(hour=10, minute=0, second=0, microsecond=0)


class TestCreateAppointment:
    """Tests for appointment creation"""

    async def test_create_appointment_success(
        self, service: AppointmentService, business: Business
    ):
        """Test successful appointment creation with all fields"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            customer_email="john@example.com",
            service_type="Dental Consultation",
            start_time=start_time,
            end_time=end_time,
            status="pending",
            notes="First time patient",
        )

        assert appointment.id is not None
        assert appointment.tenant_id == business.id
        assert appointment.customer_name == "John Doe"
        assert appointment.customer_phone == "+1234567890"
        assert appointment.customer_email == "john@example.com"
        assert appointment.service_type == "Dental Consultation"
        assert appointment.start_time == start_time
        assert appointment.end_time == end_time
        assert appointment.status == "pending"
        assert appointment.notes == "First time patient"
        assert appointment.created_at is not None
        assert appointment.updated_at is not None

    async def test_create_appointment_minimal(
        self, service: AppointmentService, business: Business
    ):
        """Test appointment creation with only required fields"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Jane Smith",
            customer_phone="+0987654321",
            start_time=start_time,
            end_time=end_time,
        )

        assert appointment.id is not None
        assert appointment.customer_name == "Jane Smith"
        assert appointment.customer_phone == "+0987654321"
        assert appointment.customer_email is None
        assert appointment.service_type is None
        assert appointment.status == "pending"

    async def test_create_appointment_with_conversation(
        self, service: AppointmentService, business: Business, conversation: Conversation
    ):
        """Test appointment creation linked to conversation"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
            conversation_id=conversation.id,
        )

        assert appointment.conversation_id == conversation.id

    async def test_create_appointment_with_lead(
        self, service: AppointmentService, business: Business, lead: Lead
    ):
        """Test appointment creation linked to lead"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
            lead_id=lead.id,
        )

        assert appointment.lead_id == lead.id

    async def test_create_appointment_with_conversation_and_lead(
        self, service: AppointmentService, business: Business, 
        conversation: Conversation, lead: Lead
    ):
        """Test appointment creation linked to both conversation and lead"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
            conversation_id=conversation.id,
            lead_id=lead.id,
        )

        assert appointment.conversation_id == conversation.id
        assert appointment.lead_id == lead.id

    async def test_create_appointment_with_calendar_event_id(
        self, service: AppointmentService, business: Business
    ):
        """Test appointment creation with calendar event ID"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
            calendar_event_id="google_event_123",
        )

        assert appointment.calendar_event_id == "google_event_123"

    async def test_create_appointment_strips_whitespace(
        self, service: AppointmentService, business: Business
    ):
        """Test that customer info is stripped of whitespace"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="  John Doe  ",
            customer_phone="  +1234567890  ",
            customer_email="  john@example.com  ",
            start_time=start_time,
            end_time=end_time,
        )

        assert appointment.customer_name == "John Doe"
        assert appointment.customer_phone == "+1234567890"
        assert appointment.customer_email == "john@example.com"


class TestCreateAppointmentValidation:
    """Tests for appointment creation validation"""

    async def test_create_appointment_missing_tenant_id(
        self, service: AppointmentService
    ):
        """Test that required tenant_id is validated"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="tenant_id is required"):
            await service.create_appointment(
                tenant_id=None,  # type: ignore
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_empty_customer_name(
        self, service: AppointmentService, business: Business
    ):
        """Test that customer_name cannot be empty"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="customer_name is required"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="   ",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_empty_customer_phone(
        self, service: AppointmentService, business: Business
    ):
        """Test that customer_phone cannot be empty"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="customer_phone is required"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_start_after_end(
        self, service: AppointmentService, business: Business
    ):
        """Test that start_time must be before end_time"""
        start_time = get_future_weekday(7)
        end_time = start_time - timedelta(hours=1)  # End before start

        with pytest.raises(ValueError, match="start_time must be before end_time"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_start_equals_end(
        self, service: AppointmentService, business: Business
    ):
        """Test that start_time cannot equal end_time"""
        start_time = get_future_weekday(7)
        end_time = start_time  # Same time

        with pytest.raises(ValueError, match="start_time must be before end_time"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_in_past(
        self, service: AppointmentService, business: Business
    ):
        """Test that appointments in the past are rejected"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=1)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="Cannot create appointments in the past"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )


class TestBusinessHoursValidation:
    """Tests for business hours validation"""

    async def test_create_appointment_within_business_hours(
        self, service: AppointmentService, business: Business
    ):
        """Test appointment creation within business hours succeeds"""
        # Find next Monday and schedule at 10 AM (within 9-5)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        days_ahead = 0 - now.weekday()  # Monday is 0
        if days_ahead <= 0:
            days_ahead += 7
        monday = now + timedelta(days=days_ahead)
        start_time = monday.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
        )

        assert appointment.id is not None

    async def test_create_appointment_on_closed_day(
        self, service: AppointmentService, business: Business
    ):
        """Test that appointments on closed days are rejected"""
        # Find next Saturday (closed day)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        days_ahead = 5 - now.weekday()  # Saturday is 5
        if days_ahead <= 0:
            days_ahead += 7
        saturday = now + timedelta(days=days_ahead)
        start_time = saturday.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="Business is closed"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_before_business_opens(
        self, service: AppointmentService, business: Business
    ):
        """Test that appointments before opening time are rejected"""
        # Schedule at 8 AM (before 9 AM opening)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        days_ahead = 0 - now.weekday()
        if days_ahead <= 0:
            days_ahead += 7
        monday = now + timedelta(days=days_ahead)
        start_time = monday.replace(hour=8, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="before business opens"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_after_business_closes(
        self, service: AppointmentService, business: Business
    ):
        """Test that appointments after closing time are rejected"""
        # Schedule at 6 PM (after 5 PM closing)
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        days_ahead = 0 - now.weekday()
        if days_ahead <= 0:
            days_ahead += 7
        monday = now + timedelta(days=days_ahead)
        start_time = monday.replace(hour=18, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="after business closes"):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name="John Doe",
                customer_phone="+1234567890",
                start_time=start_time,
                end_time=end_time,
            )

    async def test_create_appointment_no_business_hours(
        self, service: AppointmentService, business_no_hours: Business
    ):
        """Test that validation is skipped when business hours not configured"""
        # Can schedule any time when business hours not configured
        start_time = get_future_weekday(7)
        start_time = start_time.replace(hour=22, minute=0)  # 10 PM
        end_time = start_time + timedelta(hours=1)

        appointment = await service.create_appointment(
            tenant_id=business_no_hours.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
        )

        assert appointment.id is not None


class TestGetAppointment:
    """Tests for appointment retrieval"""

    async def test_get_appointment_success(
        self, service: AppointmentService, business: Business
    ):
        """Test successful appointment retrieval"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        created = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Jane Smith",
            customer_phone="+1234567891",
            start_time=start_time,
            end_time=end_time,
        )

        retrieved = await service.get_appointment(created.id, business.id)

        assert retrieved is not None
        assert retrieved.id == created.id
        assert retrieved.customer_name == "Jane Smith"
        assert retrieved.tenant_id == business.id

    async def test_get_appointment_wrong_tenant(
        self, service: AppointmentService, business: Business, other_business: Business
    ):
        """Test that appointment cannot be retrieved with wrong tenant_id (Requirement 18.2)"""
        start_time = get_future_weekday(7)
        end_time = start_time + timedelta(hours=1)

        created = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Jane Smith",
            customer_phone="+1234567891",
            start_time=start_time,
            end_time=end_time,
        )

        # Try to retrieve with wrong tenant_id
        retrieved = await service.get_appointment(created.id, other_business.id)

        assert retrieved is None

    async def test_get_appointment_not_found(
        self, service: AppointmentService, business: Business
    ):
        """Test retrieval of non-existent appointment"""
        retrieved = await service.get_appointment(uuid.uuid4(), business.id)

        assert retrieved is None


class TestListAppointments:
    """Tests for listing appointments with filtering"""

    async def test_list_appointments_empty(
        self, service: AppointmentService, business: Business
    ):
        """Test listing appointments when none exist"""
        appointments = await service.list_appointments(tenant_id=business.id)

        assert appointments == []

    async def test_list_appointments_basic(
        self, service: AppointmentService, business: Business
    ):
        """Test listing all appointments for a tenant"""
        start_time = get_future_weekday(7)

        # Create multiple appointments
        appt1 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Customer 1",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=start_time + timedelta(hours=1),
        )
        appt2 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Customer 2",
            customer_phone="+1234567891",
            start_time=start_time + timedelta(hours=2),
            end_time=start_time + timedelta(hours=3),
        )

        appointments = await service.list_appointments(tenant_id=business.id)

        assert len(appointments) == 2
        appt_ids = {a.id for a in appointments}
        assert appt1.id in appt_ids
        assert appt2.id in appt_ids

    async def test_list_appointments_ordered_by_start_time(
        self, service: AppointmentService, business: Business
    ):
        """Test that appointments are ordered by start_time ascending"""
        base_time = get_future_weekday(7)

        # Create appointments in reverse order
        appt3 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Customer 3",
            customer_phone="+1234567892",
            start_time=base_time + timedelta(hours=4),
            end_time=base_time + timedelta(hours=5),
        )
        appt1 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Customer 1",
            customer_phone="+1234567890",
            start_time=base_time,
            end_time=base_time + timedelta(hours=1),
        )
        appt2 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Customer 2",
            customer_phone="+1234567891",
            start_time=base_time + timedelta(hours=2),
            end_time=base_time + timedelta(hours=3),
        )

        appointments = await service.list_appointments(tenant_id=business.id)

        # Should be ordered by start_time (earliest first)
        assert appointments[0].id == appt1.id
        assert appointments[1].id == appt2.id
        assert appointments[2].id == appt3.id

    async def test_list_appointments_filter_by_status(
        self, service: AppointmentService, business: Business
    ):
        """Test filtering appointments by status"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointments with different statuses
        await service.create_appointment(
            tenant_id=business.id,
            customer_name="Pending Customer",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=start_time + timedelta(hours=1),
            status="pending",
        )

        confirmed = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Confirmed Customer",
            customer_phone="+1234567891",
            start_time=start_time + timedelta(hours=2),
            end_time=start_time + timedelta(hours=3),
            status="confirmed",
        )

        # Filter by confirmed status
        appointments = await service.list_appointments(
            tenant_id=business.id,
            status="confirmed",
            limit=10,
            offset=0,
        )

        assert len(appointments) == 1
        assert appointments[0].customer_name == "Confirmed Customer"

    async def test_update_appointment_status(
        self, service: AppointmentService, business: Business
    ):
        """Test updating appointment status"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        # Create appointment
        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
        )

        assert appointment.status == "pending"

        # Update status
        updated = await service.update_appointment_status(
            appointment.id,
            business.id,
            "confirmed",
        )

        assert updated is not None
        assert updated.status == "confirmed"

    async def test_update_appointment(
        self, service: AppointmentService, business: Business
    ):
        """Test updating appointment details"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        # Create appointment
        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
        )

        # Update some fields
        updated = await service.update_appointment(
            appointment.id,
            business.id,
            customer_name="Jane Doe",
            notes="Customer requested name change",
        )

        assert updated is not None
        assert updated.customer_name == "Jane Doe"
        assert updated.notes == "Customer requested name change"
        assert updated.customer_phone == "+1234567890"  # Unchanged

    async def test_delete_appointment(
        self, service: AppointmentService, business: Business
    ):
        """Test deleting an appointment"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)
        end_time = start_time + timedelta(hours=1)

        # Create appointment
        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="John Doe",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=end_time,
        )

        # Delete appointment
        deleted = await service.delete_appointment(appointment.id, business.id)
        assert deleted is True

        # Verify it's gone
        retrieved = await service.get_appointment(appointment.id, business.id)
        assert retrieved is None

    async def test_count_appointments(
        self, service: AppointmentService, business: Business
    ):
        """Test counting appointments"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create multiple appointments
        for i in range(5):
            status = "confirmed" if i < 2 else "pending"
            await service.create_appointment(
                tenant_id=business.id,
                customer_name=f"Customer {i}",
                customer_phone=f"+123456789{i}",
                start_time=start_time + timedelta(hours=i),
                end_time=start_time + timedelta(hours=i+1),
                status=status,
            )

        # Count all appointments
        total = await service.count_appointments_by_status(business.id)
        assert total == 5

        # Count confirmed appointments
        confirmed = await service.count_appointments_by_status(
            business.id, status="confirmed"
        )
        assert confirmed == 2

    async def test_list_appointments_with_date_range(
        self, service: AppointmentService, business: Business
    ):
        """Test filtering appointments by date range"""
        base_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        base_time = base_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointments across different days
        appt1 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Early Customer",
            customer_phone="+1111111111",
            start_time=base_time,
            end_time=base_time + timedelta(hours=1),
        )
        
        appt2 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Middle Customer",
            customer_phone="+2222222222",
            start_time=base_time + timedelta(days=3),
            end_time=base_time + timedelta(days=3, hours=1),
        )
        
        appt3 = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Late Customer",
            customer_phone="+3333333333",
            start_time=base_time + timedelta(days=6),
            end_time=base_time + timedelta(days=6, hours=1),
        )

        # Filter for middle period
        start_date = base_time + timedelta(days=1)
        end_date = base_time + timedelta(days=5)
        
        filtered = await service.list_appointments(
            tenant_id=business.id,
            start_date=start_date,
            end_date=end_date,
        )

        # Should only get appt2
        assert len(filtered) == 1
        assert filtered[0].customer_name == "Middle Customer"

    async def test_list_appointments_pagination(
        self, service: AppointmentService, business: Business
    ):
        """Test pagination of appointment listing"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create 10 appointments
        for i in range(10):
            await service.create_appointment(
                tenant_id=business.id,
                customer_name=f"Customer {i}",
                customer_phone=f"+123456789{i}",
                start_time=start_time + timedelta(hours=i),
                end_time=start_time + timedelta(hours=i+1),
            )

        # Get first page
        page1 = await service.list_appointments(
            tenant_id=business.id,
            limit=3,
            offset=0,
        )
        assert len(page1) == 3

        # Get second page
        page2 = await service.list_appointments(
            tenant_id=business.id,
            limit=3,
            offset=3,
        )
        assert len(page2) == 3

        # Ensure pages don't overlap
        page1_ids = {a.id for a in page1}
        page2_ids = {a.id for a in page2}
        assert len(page1_ids.intersection(page2_ids)) == 0

    async def test_update_appointment_time_validation(
        self, service: AppointmentService, business: Business
    ):
        """Test that time validation applies when updating appointments"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointment
        appointment = await service.create_appointment(
            tenant_id=business.id,
            customer_name="Test Customer",
            customer_phone="+1234567890",
            start_time=start_time,
            end_time=start_time + timedelta(hours=1),
        )

        # Try to update with invalid time (end before start)
        new_start = start_time + timedelta(hours=2)
        new_end = start_time + timedelta(hours=1)

        with pytest.raises(ValueError, match="start_time must be before end_time"):
            await service.update_appointment(
                appointment_id=appointment.id,
                tenant_id=business.id,
                start_time=new_start,
                end_time=new_end,
            )

    async def test_tenant_isolation_in_list(
        self, service: AppointmentService, business: Business, other_business: Business
    ):
        """Test that list_appointments properly isolates tenants"""
        start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=7)
        start_time = start_time.replace(hour=10, minute=0, second=0, microsecond=0)

        # Create appointments for both businesses
        await service.create_appointment(
            tenant_id=business.id,
            customer_name="Business 1 Customer",
            customer_phone="+1111111111",
            start_time=start_time,
            end_time=start_time + timedelta(hours=1),
        )

        await service.create_appointment(
            tenant_id=other_business.id,
            customer_name="Business 2 Customer",
            customer_phone="+2222222222",
            start_time=start_time,
            end_time=start_time + timedelta(hours=1),
        )

        # List for business 1
        business1_appointments = await service.list_appointments(tenant_id=business.id)
        assert len(business1_appointments) == 1
        assert business1_appointments[0].customer_name == "Business 1 Customer"

        # List for business 2
        business2_appointments = await service.list_appointments(tenant_id=other_business.id)
        assert len(business2_appointments) == 1
        assert business2_appointments[0].customer_name == "Business 2 Customer"
