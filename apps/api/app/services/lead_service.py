"""Lead service layer for managing qualified customer contacts"""

import uuid
from datetime import datetime
from typing import Optional

from sqlalchemy import and_, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.lead import Lead


class LeadService:
    """
    Service layer for lead management.
    
    Handles lead creation, retrieval, updates, and ensures multi-tenancy
    isolation by filtering all queries by tenant_id.
    
    Implements business logic for:
    - Creating new leads with duplicate phone number prevention
    - Retrieving leads with tenant filtering
    - Listing leads with status filtering
    - Updating lead information
    - Deleting leads
    
    Requirements: 13.1, 13.2, 13.3, 13.4, 13.5
    """

    def __init__(self, db: AsyncSession):
        self.db = db

    async def create_lead(
        self,
        tenant_id: uuid.UUID,
        customer_phone: str,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        service_interest: Optional[str] = None,
        qualification_status: str = "new",
        conversation_id: Optional[uuid.UUID] = None,
        notes: Optional[str] = None,
    ) -> Lead:
        """
        Create a new lead for a customer.
        
        Prevents duplicate leads for the same customer phone number and tenant.
        If a lead already exists, updates it instead of creating a new one.
        
        Args:
            tenant_id: UUID of the business (tenant)
            customer_phone: Customer's phone number (E.164 format recommended)
            customer_name: Optional customer name
            customer_email: Optional customer email
            service_interest: Description of services customer is interested in
            qualification_status: Lead status (default: "new")
            conversation_id: Optional reference to source conversation
            notes: Optional notes about the lead
        
        Returns:
            Lead model instance (new or updated)
        
        Raises:
            ValueError: If tenant_id or customer_phone is invalid
        
        Requirements: 13.1, 13.4
        """
        if not tenant_id:
            raise ValueError("tenant_id is required")
        
        if not customer_phone or not customer_phone.strip():
            raise ValueError("customer_phone is required and cannot be empty")
        
        # Check for existing lead with same phone number and tenant
        existing = await self._get_lead_by_phone(tenant_id, customer_phone)
        if existing:
            # Update existing lead instead of creating duplicate
            return await self._update_existing_lead(
                existing,
                customer_name=customer_name,
                customer_email=customer_email,
                service_interest=service_interest,
                qualification_status=qualification_status,
                conversation_id=conversation_id,
                notes=notes,
            )
        
        # Create new lead
        lead = Lead(
            tenant_id=tenant_id,
            customer_phone=customer_phone.strip(),
            customer_name=customer_name.strip() if customer_name else None,
            customer_email=customer_email.strip() if customer_email else None,
            service_interest=service_interest,
            qualification_status=qualification_status,
            conversation_id=conversation_id,
            notes=notes,
        )
        
        try:
            self.db.add(lead)
            await self.db.commit()
            await self.db.refresh(lead)
            return lead
        except IntegrityError:
            # Handle race condition where another request created the lead
            await self.db.rollback()
            existing = await self._get_lead_by_phone(tenant_id, customer_phone)
            if existing:
                return await self._update_existing_lead(
                    existing,
                    customer_name=customer_name,
                    customer_email=customer_email,
                    service_interest=service_interest,
                    qualification_status=qualification_status,
                    conversation_id=conversation_id,
                    notes=notes,
                )
            # If still not found, re-raise the error
            raise

    async def _get_lead_by_phone(
        self, tenant_id: uuid.UUID, customer_phone: str
    ) -> Optional[Lead]:
        """
        Internal method to find lead by phone number for a tenant.
        
        Args:
            tenant_id: UUID of the business (tenant)
            customer_phone: Customer's phone number
        
        Returns:
            Lead or None
        
        Requirements: 13.4
        """
        result = await self.db.execute(
            select(Lead).where(
                and_(
                    Lead.tenant_id == tenant_id,
                    Lead.customer_phone == customer_phone.strip(),
                )
            )
        )
        return result.scalar_one_or_none()

    async def _update_existing_lead(
        self,
        lead: Lead,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        service_interest: Optional[str] = None,
        qualification_status: Optional[str] = None,
        conversation_id: Optional[uuid.UUID] = None,
        notes: Optional[str] = None,
    ) -> Lead:
        """
        Internal method to update an existing lead with new information.
        
        Only updates fields that are provided (not None).
        
        Args:
            lead: Existing Lead model instance
            customer_name: New customer name (if provided)
            customer_email: New customer email (if provided)
            service_interest: New service interest (if provided)
            qualification_status: New qualification status (if provided)
            conversation_id: New conversation reference (if provided)
            notes: New notes (if provided)
        
        Returns:
            Updated Lead model instance
        
        Requirements: 13.5
        """
        if customer_name is not None:
            lead.customer_name = customer_name.strip() if customer_name else None
        
        if customer_email is not None:
            lead.customer_email = customer_email.strip() if customer_email else None
        
        if service_interest is not None:
            lead.service_interest = service_interest
        
        if qualification_status is not None:
            lead.qualification_status = qualification_status
        
        if conversation_id is not None:
            lead.conversation_id = conversation_id
        
        if notes is not None:
            lead.notes = notes
        
        # Update timestamp is handled by BaseModel
        await self.db.commit()
        await self.db.refresh(lead)
        
        return lead

    async def get_lead(
        self, lead_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> Optional[Lead]:
        """
        Retrieve a lead by ID with tenant filtering.
        
        Args:
            lead_id: UUID of the lead
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            Lead model instance or None if not found
        
        Requirements: 13.2
        """
        result = await self.db.execute(
            select(Lead).where(
                and_(
                    Lead.id == lead_id,
                    Lead.tenant_id == tenant_id,
                )
            )
        )
        return result.scalar_one_or_none()

    async def list_leads(
        self,
        tenant_id: uuid.UUID,
        qualification_status: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[Lead]:
        """
        List leads for a tenant with optional filtering.
        
        Args:
            tenant_id: UUID of the business (tenant)
            qualification_status: Optional status filter (new, qualified, contacted, converted, lost)
            search: Optional search term to filter by customer name, phone, or email
            limit: Maximum number of leads to return (default: 50)
            offset: Number of leads to skip for pagination (default: 0)
        
        Returns:
            List of Lead model instances ordered by created_at descending
        
        Requirements: 13.3
        """
        query = select(Lead).where(Lead.tenant_id == tenant_id)
        
        # Apply status filter if provided
        if qualification_status:
            query = query.where(Lead.qualification_status == qualification_status)
        
        # Apply search filter if provided
        if search and search.strip():
            search_term = f"%{search.strip()}%"
            query = query.where(
                or_(
                    Lead.customer_name.ilike(search_term),
                    Lead.customer_phone.ilike(search_term),
                    Lead.customer_email.ilike(search_term),
                )
            )
        
        # Order by most recent first
        query = query.order_by(Lead.created_at.desc())
        
        # Apply pagination
        query = query.limit(limit).offset(offset)
        
        result = await self.db.execute(query)
        return list(result.scalars().all())

    async def update_lead(
        self,
        lead_id: uuid.UUID,
        tenant_id: uuid.UUID,
        customer_name: Optional[str] = None,
        customer_email: Optional[str] = None,
        service_interest: Optional[str] = None,
        qualification_status: Optional[str] = None,
        notes: Optional[str] = None,
    ) -> Optional[Lead]:
        """
        Update lead information with tenant filtering.
        
        Only updates fields that are provided (not None).
        
        Args:
            lead_id: UUID of the lead
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
            customer_name: New customer name (if provided)
            customer_email: New customer email (if provided)
            service_interest: New service interest (if provided)
            qualification_status: New qualification status (if provided)
            notes: New notes (if provided)
        
        Returns:
            Updated Lead model instance or None if not found
        
        Raises:
            ValueError: If qualification_status is invalid
        
        Requirements: 13.2, 13.5
        """
        # Validate qualification status if provided
        valid_statuses = {"new", "qualified", "contacted", "converted", "lost"}
        if qualification_status is not None and qualification_status not in valid_statuses:
            raise ValueError(
                f"Invalid qualification_status '{qualification_status}'. "
                f"Must be one of: {', '.join(valid_statuses)}"
            )
        
        # Retrieve lead with tenant filtering
        lead = await self.get_lead(lead_id, tenant_id)
        
        if not lead:
            return None
        
        # Update fields
        if customer_name is not None:
            lead.customer_name = customer_name.strip() if customer_name else None
        
        if customer_email is not None:
            lead.customer_email = customer_email.strip() if customer_email else None
        
        if service_interest is not None:
            lead.service_interest = service_interest
        
        if qualification_status is not None:
            lead.qualification_status = qualification_status
        
        if notes is not None:
            lead.notes = notes
        
        await self.db.commit()
        await self.db.refresh(lead)
        
        return lead

    async def delete_lead(
        self, lead_id: uuid.UUID, tenant_id: uuid.UUID
    ) -> bool:
        """
        Delete a lead with tenant filtering.
        
        Args:
            lead_id: UUID of the lead
            tenant_id: UUID of the business (tenant) - enforces multi-tenancy
        
        Returns:
            True if lead was deleted, False if not found
        
        Requirements: 13.2
        """
        lead = await self.get_lead(lead_id, tenant_id)
        
        if not lead:
            return False
        
        await self.db.delete(lead)
        await self.db.commit()
        
        return True

    async def count_leads_by_status(
        self, tenant_id: uuid.UUID, qualification_status: Optional[str] = None
    ) -> int:
        """
        Count leads for a tenant, optionally filtered by status.
        
        Args:
            tenant_id: UUID of the business (tenant)
            qualification_status: Optional status filter
        
        Returns:
            Count of leads matching criteria
        
        Requirements: 13.3
        """
        query = select(func.count(Lead.id)).where(Lead.tenant_id == tenant_id)
        
        if qualification_status:
            query = query.where(Lead.qualification_status == qualification_status)
        
        result = await self.db.execute(query)
        return result.scalar_one()
