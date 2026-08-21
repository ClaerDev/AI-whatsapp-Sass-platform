"""Initial schema with all core tables

Revision ID: 001
Revises: 
Create Date: 2024-01-01 12:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = '001'
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable pgvector extension
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    
    # Create businesses table
    op.create_table(
        'businesses',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('name', sa.String(255), nullable=False),
        sa.Column('whatsapp_phone_number', sa.String(20), unique=True),
        sa.Column('whatsapp_business_account_id', sa.String(255)),
        sa.Column('whatsapp_access_token', sa.Text()),
        sa.Column('calendar_provider', sa.String(50)),
        sa.Column('calendar_access_token', sa.Text()),
        sa.Column('calendar_refresh_token', sa.Text()),
        sa.Column('calendar_token_expiry', sa.String(50)),
        sa.Column('business_hours', postgresql.JSON()),
        sa.Column('ai_configuration', postgresql.JSON()),
        sa.Column('greeting_message', sa.Text()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
    )
    op.create_index('idx_businesses_whatsapp_phone', 'businesses', ['whatsapp_phone_number'])
    
    # Create users table
    op.create_table(
        'users',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('email', sa.String(255), nullable=False, unique=True),
        sa.Column('hashed_password', sa.String(255), nullable=False),
        sa.Column('full_name', sa.String(255)),
        sa.Column('role', sa.String(50), nullable=False, server_default='business_owner'),
        sa.Column('is_active', sa.Boolean(), nullable=False, server_default='true'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_users_tenant', 'users', ['tenant_id'])
    op.create_index('idx_users_email', 'users', ['email'])
    
    # Create conversations table
    op.create_table(
        'conversations',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('customer_phone_number', sa.String(20), nullable=False),
        sa.Column('customer_name', sa.String(255)),
        sa.Column('status', sa.String(50), nullable=False, server_default='active'),
        sa.Column('last_message_at', sa.DateTime()),
        sa.Column('archived_at', sa.DateTime()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_conversations_tenant', 'conversations', ['tenant_id'])
    op.create_index('idx_conversations_status', 'conversations', ['status'])
    op.create_index('idx_conversations_customer_phone', 'conversations', ['customer_phone_number'])
    op.create_index(
        'idx_conversations_tenant_customer_active',
        'conversations',
        ['tenant_id', 'customer_phone_number'],
        unique=True,
        postgresql_where=sa.text('archived_at IS NULL')
    )
    
    # Create messages table
    op.create_table(
        'messages',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('conversation_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('sender_type', sa.String(20), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('message_type', sa.String(50), nullable=False, server_default='text'),
        sa.Column('metadata', postgresql.JSON()),
        sa.Column('whatsapp_message_id', sa.String(255)),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_messages_conversation', 'messages', ['conversation_id'])
    op.create_index('idx_messages_created_at', 'messages', ['created_at'])
    
    # Create leads table
    op.create_table(
        'leads',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('conversation_id', postgresql.UUID(as_uuid=True)),
        sa.Column('customer_name', sa.String(255)),
        sa.Column('customer_phone', sa.String(20), nullable=False),
        sa.Column('customer_email', sa.String(255)),
        sa.Column('service_interest', sa.Text()),
        sa.Column('qualification_status', sa.String(50), nullable=False, server_default='new'),
        sa.Column('notes', sa.Text()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
    )
    op.create_index('idx_leads_tenant', 'leads', ['tenant_id'])
    op.create_index('idx_leads_status', 'leads', ['qualification_status'])
    op.create_index('idx_leads_tenant_phone', 'leads', ['tenant_id', 'customer_phone'], unique=True)
    
    # Create appointments table
    op.create_table(
        'appointments',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('conversation_id', postgresql.UUID(as_uuid=True)),
        sa.Column('lead_id', postgresql.UUID(as_uuid=True)),
        sa.Column('customer_name', sa.String(255), nullable=False),
        sa.Column('customer_phone', sa.String(20), nullable=False),
        sa.Column('customer_email', sa.String(255)),
        sa.Column('service_type', sa.String(255)),
        sa.Column('start_time', sa.DateTime(), nullable=False),
        sa.Column('end_time', sa.DateTime(), nullable=False),
        sa.Column('status', sa.String(50), nullable=False, server_default='pending'),
        sa.Column('calendar_event_id', sa.String(255)),
        sa.Column('notes', sa.Text()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['conversation_id'], ['conversations.id'], ondelete='SET NULL'),
        sa.ForeignKeyConstraint(['lead_id'], ['leads.id'], ondelete='SET NULL'),
    )
    op.create_index('idx_appointments_tenant', 'appointments', ['tenant_id'])
    op.create_index('idx_appointments_status', 'appointments', ['status'])
    op.create_index('idx_appointments_start_time', 'appointments', ['start_time'])
    op.create_index('idx_appointments_calendar_event', 'appointments', ['calendar_event_id'])
    
    # Create knowledge_documents table
    op.create_table(
        'knowledge_documents',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('title', sa.String(255), nullable=False),
        sa.Column('content', sa.Text(), nullable=False),
        sa.Column('file_type', sa.String(50)),
        sa.Column('file_size', sa.Integer()),
        sa.Column('chunk_count', sa.Integer(), nullable=False, server_default='0'),
        sa.Column('processing_status', sa.String(50), nullable=False, server_default='pending'),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_knowledge_docs_tenant', 'knowledge_documents', ['tenant_id'])
    op.create_index('idx_knowledge_docs_status', 'knowledge_documents', ['processing_status'])
    
    # Create vector_embeddings table with pgvector
    op.create_table(
        'vector_embeddings',
        sa.Column('id', postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column('tenant_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('document_id', postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column('chunk_text', sa.Text(), nullable=False),
        sa.Column('chunk_index', sa.Integer(), nullable=False),
        sa.Column('embedding', postgresql.ARRAY(sa.Float()), nullable=False),  # Will be converted to vector
        sa.Column('metadata', postgresql.JSON()),
        sa.Column('created_at', sa.DateTime(), nullable=False),
        sa.Column('updated_at', sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(['tenant_id'], ['businesses.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(['document_id'], ['knowledge_documents.id'], ondelete='CASCADE'),
    )
    op.create_index('idx_vector_embeddings_tenant', 'vector_embeddings', ['tenant_id'])
    op.create_index('idx_vector_embeddings_document', 'vector_embeddings', ['document_id'])
    
    # Convert embedding column to vector type
    op.execute('ALTER TABLE vector_embeddings ALTER COLUMN embedding TYPE vector(1536) USING embedding::vector(1536)')
    
    # Create pgvector index for similarity search (using ivfflat)
    op.execute(
        'CREATE INDEX idx_vector_embeddings_embedding ON vector_embeddings '
        'USING ivfflat (embedding vector_cosine_ops) WITH (lists = 100)'
    )


def downgrade() -> None:
    op.drop_table('vector_embeddings')
    op.drop_table('knowledge_documents')
    op.drop_table('appointments')
    op.drop_table('leads')
    op.drop_table('messages')
    op.drop_table('conversations')
    op.drop_table('users')
    op.drop_table('businesses')
    
    # Drop pgvector extension (optional, might be used by other apps)
    # op.execute("DROP EXTENSION IF EXISTS vector")
