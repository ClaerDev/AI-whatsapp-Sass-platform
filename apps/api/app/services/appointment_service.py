"""Appointment service layer for managing scheduled events"""

import uuid
from datetime import datetime, timezone, time
from typing import Optional

from sqlalchemy import and_, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.appointment import Appointment
from app.models.business import Business
from app.services.calendar import GoogleCalendarClient, GoogleCalendarAPIError


class AppointmentService:
    """
    Service layer for appointment management.
    
    Handles appointment creation, retrieval, updates, and ensures multi-tenancy
    isolation by filtering all queries by tenant_id.
    
    Implements business logic for:
    - Creating appointments with tenant_id, conversation, and lead references
    - Managing appointment status transitions
    - Retrieving appointments with filtering by status and date range
    - Validating appointment times against business hours
    - Updating and canceling appointments
    
    Requirements: 18.1, 18.2, 18.3, 18.5
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_appointment(
        self,
        tenant_id: uuid.UUID,
        customer_name: str,
        customer_phone: str,
        start_time: datetime,
        end_time: datetime,
        customer_email: Optional[str] = None,
        service_type: Optional[str] = None,
        status: str = "pending",
        conversation_id: Optional[uuid.UUID] = None,
        lead_id: Optional[uuid.UUID] = None,
        calendar_event_id: Optional[str] = None,
        notes: Optional[str] = None,
        create_calendar_event: bool = True,
    ) -> Appointment:
        """
        Create a new appointment.
        
        Validates that:
        - Required fields are present
        - Start time is before end time
        - Appointment time is within business hours (if configured)
        
        If create_calendar_event is True and calendar is connected, automatically
        creates a corresponding Google Calendar event.
        
        Args:
            tenant_id: UUID of the business (tenant)
            customer_name: Customer's name (required)
            customer_phone: Customer's phone number (required)
            start_time: Appointment start date and time
            end_time: Appointment end date and time
            customer_email: Optional customer email
            service_type: Type of service being booked
            status: Appointment status (default: "pending")
            conversation_id: Optional reference to source conversation
            lead_id: Optional reference to associated lead
            calendar_event_id: Optional external calendar event ID
            notes: Optional notes about the appointment
            create_calendar_event: Whether to create Google Calendar event (default: True)
        
        Returns:
            Appointment model instance
        
        Raises:
            ValueError: If validation fails
        
        Requirements: 18.1, 18.4, 18.5
        """
        # Validate required fields
        if not tenant_id:
            raise ValueError("tenant_id is required")
        
        if not customer_name or not customer_name.strip():
            raise ValueError("customer_name is required and cannot be empty")
        
        if not customer_phone or not customer_phone.strip():
            raise ValueError("customer_phone is required and cannot be empty")
        
        if not start_time or not end_time:
            raise ValueError("start_time and end_time are required")
        
        # Validate time logic
        if start_time >= end_time:
            raise ValueError("start_time must be before end_time")
        
        # Validate appointment is in the future (optional, but good practice)
        if start_time < datetime.now(timezone.utc).replace(tzinfo=None):
            raise ValueError("Cannot create appointments in the past")
        
        # Validate against business hours
        await self._validate_business_hours(tenant_id, start_time, end_time)
        
        # Get business for calendar integration
        business_result = await self.db.execute(
            select(Business).where(Business.id == tenant_id)
        )
        business = business_result.scalar_one_or_none()
        
        # Create calendar event if business has calendar connected
        created_calendar_event_id = calendar_event_id
        if create_calendar_event and business and business.calendar_provider == "google":
            if business.calendar_access_token:
                try:
                    async with GoogleCalendarClient(self.db) as calendar_client:
                        # Build event summary
                        summary = f"Appointment: {service_type or 'Service'} - {customer_name}"
                        description = notes or f"Appointment with {customer_name}\nPhone: {customer_phone}"
                        
                        # Create calendar event
                        created_calendar_event_id = await calendar_client.create_event(
                            business=business,
                            summary=summary,
                            start_time=start_time,
                            end_time=end_time,
                            description=description,
                            attendee_email=customer_email,
                        )
                except GoogleCalendarAPIError as e:
                    # Log error but don't fail appointment creation
                    # In production, you might want to log this properly
                    print(f"Failed to create calendar event: {e}")
        
        # Create appointment
        appointment = Appointment(
            tenant_id=tenant_id,
            customer_name=customer_name.strip(),
            customer_phone=customer_phone.strip(),
            customer_email=customer_email.strip() if customer_email else None,
            service_type=service_type,
            start_time=start_time,
            end_time=end_time,
            status=status,
            conversation_id=conversation_id,
            lead_id=lead_id,
            calendar_event_id=created_calendar_event_id,
            notes=notes,
        )
        
        self.db.add(appointment)
        await self.db.commit()
        await self.db.refresh(appointment)
        
        return appointment

    async def _validate_business_hours(
        self, tenant_id: uuid.UUID, start_time: datetime, end_time: datetime
    ) -> None:
        """
        Validate appointment times against business hours.
        
        Business hours are stored as JSONB in the format:
        {
            "monday": {"open": "09:00", "close": "17:00"},
            "tuesday": {"open": "09:00", "close": "17:00"},
            ...
        }
        
        If business hours are not configured, validation is skipped.
        
        Args:
            tenant_id: UUID of the business
            start_time: Appointment start time
            end_time: Appointment end time
        
        Raises:
            ValueError: If appointment is outside business hours
        
        Requirements: 18.5
        """
        # Fetch business hours configuration
        result = await self.db.execute(
            select(Business.business_hours).where(Business.id == tenant_id)
        )
        business_hours = result.scalar_one_or_none()
        
        # If business hours not configured, skip validation
        if not business_hours:
            return
        
        # Get day of week (lowercase)
        day_name = start_time.strftime("%A").lower()
        
        # Check if business operates on this day
        if day_name not in business_hours:
            raise ValueError(f"Business is closed on {day_name.capitalize()}")
        
        day_hours = business_hours[day_name]
        
        # Check if day is marked as closed
        if day_hours is None or day_hours.get("closed", False):
            raise ValueError(f"Business is closed on {day_name.capitalize()}")
        
        # Parse business open and close times
        try:
            open_time_str = day_hours.get("open", "00:00")
            close_time_str = day_hours.get("close", "23:59")
            
            # Parse time strings (format: "HH:MM")
            open_time = datetime.strptime(open_time_str, "%H:%M").time()
            close_time = datetime.strptime(close_time_str, "%H:%M").time()
        except (ValueError, KeyError) as e:
            # If business hours are malformed, skip validation
            return
        
        # Check if appointment times fall within business hours
        appointment_start_time = start_time.time()
        appointment_end_time = end_time.time()
        
        if appointment_start_time < open_time:
            raise ValueError(
                f"Appointment start time {appointment_start_time.strftime('%H:%M')} "
                f"is before business opens at {open_time.strftime('%H:%M')}"
            )
        
        if appointment_end_time > close_time:
            raise ValueError(
                f"Appointment end time {appointment_end_time.strftime('%H:%M')} "
                f"is after business closes at {close_time.strftime('%H:%M')}"
            )

    async def get_appointment(
        self, appointment_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Appointment]:
        """
        Retrieve an appointment by ID with tenant filtering.
        
        Args:
            appointment_id: UUID of the appointment
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Appointment model instance or None if not found
        
        Requirements: 18.2
        """
        result = await self.db.execute(
            select(Appointment).where(
                and_(
                    Appointment.id == appointment_id,
                    Appointment.tenant_id == tenant_id,
                )
            )
        )
        return result.scalar_one_or_none()

    async def list_appointments(
        self,
        tenant_id: uuid.UUID,
        status: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Appointment]:
        """
        List appointments for a tenant with optional filtering.
        
        Args:
            tenant_id: UUID of the business (tenant)
            status: Optional status filter (pending, confirmed, completed, canceled, rescheduled)
            start_date: Optional filter for appointments starting after this date
            end_date: Optional filter for appointments starting before this date
            limit: Maximum number of appointments to return (default: 50)
            offset: Number of appointments to skip for pagination (default: 0)
        
        Returns:
            List of Appointment model instances ordered by start_time ascending
        
        Requirements: 18.3
        """
        query = select(Appointment).where(Appointment.tenant_id == tenant_id)
        
        # Apply status filter if provided
        if status:
            query = query.where(Appointment.status == status)
        
        # Apply date range filters if provided
        if start_date:
            query = query.where(Appointment.start_time >= start_date)
        
        if end_date:
            query = query.where(Appointment.start_time <= end_date)
        
        # Order by start time (upcoming appointments first)
        query = query.order_by(Appointment.start_time.asc())
        
        # Apply pagination
        query = query.limit(limit).offset(offset)
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_appointment_status(
        self,
        appointment_id: uuid.UUID,
        tenant_id: uuid.UUID,
        status: str,
    ) -> Optional[Appointment]:
        """
        Update appointment status.
        
        Validates status transitions and updates the appointment.
        
        Args:
            appointment_id: UUID of the appointment
            tenant_id: UUID of the business (tenant)
            status: New status value
        
        Returns:
            Updated Appointment model instance or None if not found
        
        Raises:
            ValueError: If status is invalid
        
        Requirements: 18.2
        """
        # Validate status
        valid_statuses = {"pending", "confirmed", "completed", "canceled", "rescheduled"}
        if status not in valid_statuses:
            raise ValueError(
                f"Invalid status '{status}'. "
                f"Must be one of: {', '.join(valid_statuses)}"
            )
        
        # Retrieve appointment with tenant filtering
        appointment = await self.get_appointment(appointment_id, tenant_id)
        
        if not appointment:
            return None
        
        # Update status
        appointment.status = status
        
        await self.db.commit()
        await self.db.refresh(appointment)
        
        return appointment

    async def update_appointment(
        self,
        appointment_id: uuid.UUID,
        tenant_id: uuid.UUID,
        customer_name: Optional[str] = None,
        customer_phone: Optional[str] = None,
        customer_email: Optional[str] = None,
        service_type: Optional[str] = None,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        status: Optional[str] = None,
        calendar_event_id: Optional[str] = None,
        notes: Optional[str] = None,
        update_calendar_event: bool = True,
    ) -> Optional[Appointment]:
        """
        Update appointment information with tenant filtering.
        
        Only updates fields that are provided (not None).
        If start_time or end_time are updated, validates against business hours
        and updates the Google Calendar event if calendar is connected.
        
        Args:
            appointment_id: UUID of the appointment
            tenant_id: UUID of the business (tenant)
            customer_name: New customer name (if provided)
            customer_phone: New customer phone (if provided)
            customer_email: New customer email (if provided)
            service_type: New service type (if provided)
            start_time: New start time (if provided)
            end_time: New end time (if provided)
            status: New status (if provided)
            calendar_event_id: New calendar event ID (if provided)
            notes: New notes (if provided)
            update_calendar_event: Whether to update Google Calendar event (default: True)
        
        Returns:
            Updated Appointment model instance or None if not found
        
        Raises:
            ValueError: If validation fails
        
        Requirements: 18.2, 18.4, 18.5
        """
        # Retrieve appointment with tenant filtering
        appointment = await self.get_appointment(appointment_id, tenant_id)
        
        if not appointment:
            return None
        
        # Validate status if provided
        if status is not None:
            valid_statuses = {"pending", "confirmed", "completed", "canceled", "rescheduled"}
            if status not in valid_statuses:
                raise ValueError(
                    f"Invalid status '{status}'. "
                    f"Must be one of: {', '.join(valid_statuses)}"
                )
        
        # Determine new start and end times for validation
        new_start_time = start_time if start_time is not None else appointment.start_time
        new_end_time = end_time if end_time is not None else appointment.end_time
        
        # Track if times are being updated for calendar sync
        times_updated = (start_time is not None or end_time is not None)
        
        # Validate time logic if either time is being updated
        if times_updated:
            if new_start_time >= new_end_time:
                raise ValueError("start_time must be before end_time")
            
            # Validate against business hours
            await self._validate_business_hours(tenant_id, new_start_time, new_end_time)
        
        # Update calendar event if times changed or service/notes updated
        if update_calendar_event and appointment.calendar_event_id:
            business_result = await self.db.execute(
                select(Business).where(Business.id == tenant_id)
            )
            business = business_result.scalar_one_or_none()
            
            if business and business.calendar_provider == "google" and business.calendar_access_token:
                try:
                    async with GoogleCalendarClient(self.db) as calendar_client:
                        # Build updated summary and description
                        updated_service_type = service_type if service_type is not None else appointment.service_type
                        updated_customer_name = (customer_name if customer_name is not None 
                                                else appointment.customer_name)
                        updated_notes = notes if notes is not None else appointment.notes
                        
                        summary = f"Appointment: {updated_service_type or 'Service'} - {updated_customer_name}"
                        description = updated_notes or f"Appointment with {updated_customer_name}"
                        
                        # Update calendar event (only update fields that changed)
                        await calendar_client.update_event(
                            business=business,
                            event_id=appointment.calendar_event_id,
                            summary=summary if (service_type is not None or customer_name is not None) else None,
                            start_time=new_start_time if times_updated else None,
                            end_time=new_end_time if times_updated else None,
                            description=description if notes is not None else None,
                        )
                except GoogleCalendarAPIError as e:
                    # Log error but don't fail appointment update
                    print(f"Failed to update calendar event: {e}")
        
        # Update fields
        if customer_name is not None:
            appointment.customer_name = customer_name.strip() if customer_name else appointment.customer_name
        
        if customer_phone is not None:
            appointment.customer_phone = customer_phone.strip() if customer_phone else appointment.customer_phone
        
        if customer_email is not None:
            appointment.customer_email = customer_email.strip() if customer_email else None
        
        if service_type is not None:
            appointment.service_type = service_type
        
        if start_time is not None:
            appointment.start_time = start_time
        
        if end_time is not None:
            appointment.end_time = end_time
        
        if status is not None:
            appointment.status = status
        
        if calendar_event_id is not None:
            appointment.calendar_event_id = calendar_event_id
        
        if notes is not None:
            appointment.notes = notes
        
        await self.db.commit()
        await self.db.refresh(appointment)
        
        return appointment

    async def delete_appointment(
        self, appointment_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> bool:
        """
        Cancel (delete) an appointment with tenant filtering.
        
        If the appointment has a calendar_event_id and the business has calendar
        connected, also cancels the event in Google Calendar.
        
        Note: In a production system, you might want to mark as "canceled"
        instead of deleting, but the requirement asks for DELETE endpoint.
        
        Args:
            appointment_id: UUID of the appointment
            tenant_id: UUID of the business (tenant)
        
        Returns:
            True if appointment was deleted, False if not found
        
        Requirements: 18.2, 18.4
        """
        appointment = await self.get_appointment(appointment_id, tenant_id)
        
        if not appointment:
            return False
        
        # Cancel calendar event if exists
        if appointment.calendar_event_id:
            business_result = await self.db.execute(
                select(Business).where(Business.id == tenant_id)
            )
            business = business_result.scalar_one_or_none()
            
            if business and business.calendar_provider == "google" and business.calendar_access_token:
                try:
                    async with GoogleCalendarClient(self.db) as calendar_client:
                        await calendar_client.cancel_event(
                            business=business,
                            event_id=appointment.calendar_event_id,
                        )
                except GoogleCalendarAPIError as e:
                    # Log error but don't fail deletion
                    print(f"Failed to cancel calendar event: {e}")
        
        # Alternative: Mark as canceled instead of deleting
        # appointment.status = "canceled"
        # await self.db.commit()
        
        await self.db.delete(appointment)
        await self.db.commit()
        
        return True
    
    async def check_calendar_availability(
        self,
        tenant_id: uuid.UUID,
        start_time: datetime,
        end_time: datetime,
    ) -> bool:
        """
        Check if a time slot is available in the business's Google Calendar.
        
        If calendar is not connected, returns True (assumes available).
        
        Args:
            tenant_id: UUID of the business (tenant)
            start_time: Start of time slot to check
            end_time: End of time slot to check
        
        Returns:
            True if time slot is available, False if busy
        
        Raises:
            GoogleCalendarAPIError: If API call fails
        
        Requirements: 7.2, 18.4
        """
        # Get business
        business_result = await self.db.execute(
            select(Business).where(Business.id == tenant_id)
        )
        business = business_result.scalar_one_or_none()
        
        if not business:
            raise ValueError(f"Business {tenant_id} not found")
        
        # If no calendar connected, assume available
        if not business.calendar_provider or not business.calendar_access_token:
            return True
        
        # Check availability via Google Calendar
        async with GoogleCalendarClient(self.db) as calendar_client:
            return await calendar_client.check_availability(
                business=business,
                start_time=start_time,
                end_time=end_time,
            )

    async def count_appointments_by_status(
        self,
        tenant_id: uuid.UUID,
        status: Optional[str] = None,
        start_date: Optional[datetime] = None,
        end_date: Optional[datetime] = None,
    ) -> int:
        """
        Count appointments for a tenant, optionally filtered by status and date range.
        
        Args:
            tenant_id: UUID of the business (tenant)
            status: Optional status filter
            start_date: Optional start date filter
            end_date: Optional end date filter
        
        Returns:
            Count of appointments matching criteria
        
        Requirements: 18.3
        """
        query = select(func.count(Appointment.id)).where(
            Appointment.tenant_id == tenant_id
        )
        
        if status:
            query = query.where(Appointment.status == status)
        
        if start_date:
            query = query.where(Appointment.start_time >= start_date)
        
        if end_date:
            query = query.where(Appointment.start_time <= end_date)
        
        result = await self.db.execute(query)
        return result.scalar_one()

