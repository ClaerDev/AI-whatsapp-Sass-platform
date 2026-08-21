"""Unit tests for database models and configuration"""

import uuid
from datetime import datetime, timezone

import pytest
from sqlalchemy import select

from app.db import Base, BaseModel
from app.models import (
    Appointment,
    Business,
    Conversation,
    KnowledgeDocument,
    Lead,
    Message,
    User,
    VectorEmbedding,
)


def test_base_model_has_common_fields():
    """Test that BaseModel includes id, created_at, and updated_at fields"""
    # Check that BaseModel has the expected fields
    assert hasattr(BaseModel, "id")
    assert hasattr(BaseModel, "created_at")
    assert hasattr(BaseModel, "updated_at")


def test_all_models_inherit_from_base():
    """Test that all models inherit from Base or BaseModel"""
    models = [
        Business,
        User,
        Conversation,
        Message,
        Lead,
        Appointment,
        KnowledgeDocument,
        VectorEmbedding,
    ]
    
    for model in models:
        assert issubclass(model, Base), f"{model.__name__} should inherit from Base"


def test_business_model_structure():
    """Test Business model has all required fields"""
    # Check that Business has the expected columns
    assert hasattr(Business, "name")
    assert hasattr(Business, "whatsapp_phone_number")
    assert hasattr(Business, "ai_configuration")
    assert hasattr(Business, "business_hours")
    
    # Check relationships
    assert hasattr(Business, "users")
    assert hasattr(Business, "conversations")
    assert hasattr(Business, "leads")
    assert hasattr(Business, "appointments")
    assert hasattr(Business, "knowledge_documents")


def test_user_model_has_tenant_id():
    """Test User model includes tenant_id for multi-tenancy"""
    assert hasattr(User, "tenant_id")
    assert hasattr(User, "email")
    assert hasattr(User, "hashed_password")
    assert hasattr(User, "role")


def test_conversation_model_structure():
    """Test Conversation model has all required fields"""
    assert hasattr(Conversation, "tenant_id")
    assert hasattr(Conversation, "customer_phone_number")
    assert hasattr(Conversation, "status")
    assert hasattr(Conversation, "messages")


def test_message_model_structure():
    """Test Message model has all required fields"""
    assert hasattr(Message, "conversation_id")
    assert hasattr(Message, "sender_type")
    assert hasattr(Message, "content")
    assert hasattr(Message, "message_type")


def test_lead_model_has_tenant_id():
    """Test Lead model includes tenant_id for multi-tenancy"""
    assert hasattr(Lead, "tenant_id")
    assert hasattr(Lead, "customer_phone")
    assert hasattr(Lead, "qualification_status")


def test_appointment_model_structure():
    """Test Appointment model has all required fields"""
    assert hasattr(Appointment, "tenant_id")
    assert hasattr(Appointment, "customer_name")
    assert hasattr(Appointment, "start_time")
    assert hasattr(Appointment, "end_time")
    assert hasattr(Appointment, "status")


def test_knowledge_document_has_tenant_id():
    """Test KnowledgeDocument model includes tenant_id for multi-tenancy"""
    assert hasattr(KnowledgeDocument, "tenant_id")
    assert hasattr(KnowledgeDocument, "title")
    assert hasattr(KnowledgeDocument, "content")
    assert hasattr(KnowledgeDocument, "processing_status")


def test_vector_embedding_has_tenant_id():
    """Test VectorEmbedding model includes tenant_id for multi-tenancy"""
    assert hasattr(VectorEmbedding, "tenant_id")
    assert hasattr(VectorEmbedding, "document_id")
    assert hasattr(VectorEmbedding, "embedding")
    assert hasattr(VectorEmbedding, "chunk_text")


def test_all_tenant_tables_have_tenant_id():
    """Test that all business-specific tables include tenant_id"""
    tenant_models = [
        User,
        Conversation,
        Lead,
        Appointment,
        KnowledgeDocument,
        VectorEmbedding,
    ]
    
    for model in tenant_models:
        assert hasattr(model, "tenant_id"), f"{model.__name__} should have tenant_id field"


def test_model_repr():
    """Test that models have string representation"""
    # Create a mock business instance
    business = Business(
        id=uuid.uuid4(),
        name="Test Business",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    
    # Check that repr works
    repr_str = repr(business)
    assert "Business" in repr_str
    assert "Test Business" in repr_str


def test_cascade_relationships():
    """Test that relationships have proper cascade rules"""
    # Business should cascade delete to users
    business_users_rel = Business.users.property
    assert "delete-orphan" in str(business_users_rel.cascade)
    
    # Conversation should cascade delete to messages
    conversation_messages_rel = Conversation.messages.property
    assert "delete-orphan" in str(conversation_messages_rel.cascade)
