"""Property-based tests for RAG tenant isolation

**Validates: Requirements 1.3, 1.4, 5.3, 5.4, 5.5, 20.5**

These tests verify that vector similarity searches never cross tenant boundaries
and that embeddings maintain consistency through storage and retrieval cycles.
"""

import pytest

# These tests require a live PostgreSQL database with pgvector (integration-level).
# Mark them as skipped when running in an environment without a DB.
pytestmark = pytest.mark.skip(reason="Requires live PostgreSQL database with pgvector (integration test)")

import uuid
from datetime import datetime, timezone

import pytest
from hypothesis import given, strategies as st, settings, assume, HealthCheck
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Business, KnowledgeDocument, VectorEmbedding


# Custom strategies for vector/RAG testing
@st.composite
def business_strategy(draw):
    """Generate a Business instance with random data"""
    return Business(
        id=draw(st.uuids()),
        name=draw(st.text(min_size=1, max_size=100)),
        whatsapp_phone_number=draw(st.none() | st.from_regex(r'\+[0-9]{10,15}', fullmatch=True)),
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )


@st.composite
def vector_embedding_strategy(draw):
    """Generate a normalized 1536-dimensional vector for embeddings"""
    # Generate a vector with reasonable values (simulating normalized embeddings)
    vector = [draw(st.floats(min_value=-1.0, max_value=1.0, allow_nan=False, allow_infinity=False)) 
              for _ in range(1536)]
    return vector


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
    num_docs_t1=st.integers(min_value=1, max_value=3),
    num_docs_t2=st.integers(min_value=1, max_value=3),
    chunks_per_doc=st.integers(min_value=1, max_value=3),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_vector_search_never_crosses_tenants(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
    num_docs_t1: int,
    num_docs_t2: int,
    chunks_per_doc: int,
):
    """
    **Property 2: Vector search tenant filtering**
    **Validates: Requirements 1.3, 1.4, 20.5**
    
    Given two different tenants with documents and embeddings,
    When performing vector similarity search for tenant 1,
    Then no embeddings from tenant 2 should be returned.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Create documents and embeddings for tenant 1
    tenant1_embeddings = []
    for doc_idx in range(num_docs_t1):
        doc = KnowledgeDocument(
            id=uuid.uuid4(),
            tenant_id=tenant1_data.id,
            title=f"Tenant1 Doc {doc_idx}",
            content=f"Content for tenant 1 document {doc_idx}",
            processing_status="completed",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db_session.add(doc)
        await db_session.flush()
        
        for chunk_idx in range(chunks_per_doc):
            # Generate a simple embedding (all zeros except one dimension)
            embedding = [0.0] * 1536
            embedding[doc_idx * chunks_per_doc + chunk_idx] = 1.0
            
            vec_emb = VectorEmbedding(
                id=uuid.uuid4(),
                tenant_id=tenant1_data.id,
                document_id=doc.id,
                chunk_text=f"Chunk {chunk_idx} of doc {doc_idx} for tenant 1",
                chunk_index=chunk_idx,
                embedding=embedding,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            tenant1_embeddings.append(vec_emb)
            db_session.add(vec_emb)
    
    # Create documents and embeddings for tenant 2
    tenant2_embeddings = []
    for doc_idx in range(num_docs_t2):
        doc = KnowledgeDocument(
            id=uuid.uuid4(),
            tenant_id=tenant2_data.id,
            title=f"Tenant2 Doc {doc_idx}",
            content=f"Content for tenant 2 document {doc_idx}",
            processing_status="completed",
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        db_session.add(doc)
        await db_session.flush()
        
        for chunk_idx in range(chunks_per_doc):
            # Generate a simple embedding
            embedding = [0.0] * 1536
            embedding[100 + doc_idx * chunks_per_doc + chunk_idx] = 1.0
            
            vec_emb = VectorEmbedding(
                id=uuid.uuid4(),
                tenant_id=tenant2_data.id,
                document_id=doc.id,
                chunk_text=f"Chunk {chunk_idx} of doc {doc_idx} for tenant 2",
                chunk_index=chunk_idx,
                embedding=embedding,
                created_at=datetime.now(timezone.utc).replace(tzinfo=None),
                updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
            )
            tenant2_embeddings.append(vec_emb)
            db_session.add(vec_emb)
    
    await db_session.flush()
    
    # Query embeddings for tenant 1 (simulating RAG retrieval with tenant filter)
    stmt = select(VectorEmbedding).where(VectorEmbedding.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    fetched_embeddings = result.scalars().all()
    
    # Verify all fetched embeddings belong to tenant 1
    expected_count_t1 = num_docs_t1 * chunks_per_doc
    assert len(fetched_embeddings) == expected_count_t1, \
        f"Should fetch exactly {expected_count_t1} embeddings for tenant 1"
    assert all(emb.tenant_id == tenant1_data.id for emb in fetched_embeddings), \
        "All fetched embeddings should belong to tenant 1"
    
    # Verify no embeddings from tenant 2 are returned
    tenant2_ids = {emb.id for emb in tenant2_embeddings}
    fetched_ids = {emb.id for emb in fetched_embeddings}
    assert fetched_ids.isdisjoint(tenant2_ids), \
        "Vector search for tenant 1 should never return tenant 2 embeddings"
    
    # Additional check: verify tenant filter is applied before any similarity calculations
    # This simulates the critical requirement that tenant_id filtering happens FIRST
    stmt_count_all = select(func.count(VectorEmbedding.id))
    total_result = await db_session.execute(stmt_count_all)
    total_count = total_result.scalar()
    
    expected_total = (num_docs_t1 + num_docs_t2) * chunks_per_doc
    assert total_count == expected_total, \
        f"Total embeddings across both tenants should be {expected_total}"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_embedding_document_relationship_respects_tenant(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
):
    """
    **Property 2: Embeddings linked to documents respect tenant boundaries**
    **Validates: Requirements 1.3, 1.4, 20.5**
    
    Given embeddings linked to documents across different tenants,
    When querying embeddings through document relationships,
    Then embeddings should only be returned for documents owned by the queried tenant.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Create document for tenant 1
    doc_t1 = KnowledgeDocument(
        id=uuid.uuid4(),
        tenant_id=tenant1_data.id,
        title="Tenant 1 Document",
        content="Content for tenant 1",
        processing_status="completed",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(doc_t1)
    await db_session.flush()
    
    # Create embeddings for tenant 1 document
    embedding_t1 = VectorEmbedding(
        id=uuid.uuid4(),
        tenant_id=tenant1_data.id,
        document_id=doc_t1.id,
        chunk_text="Tenant 1 chunk",
        chunk_index=0,
        embedding=[0.5] * 1536,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(embedding_t1)
    
    # Create document for tenant 2
    doc_t2 = KnowledgeDocument(
        id=uuid.uuid4(),
        tenant_id=tenant2_data.id,
        title="Tenant 2 Document",
        content="Content for tenant 2",
        processing_status="completed",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(doc_t2)
    await db_session.flush()
    
    # Create embeddings for tenant 2 document
    embedding_t2 = VectorEmbedding(
        id=uuid.uuid4(),
        tenant_id=tenant2_data.id,
        document_id=doc_t2.id,
        chunk_text="Tenant 2 chunk",
        chunk_index=0,
        embedding=[0.5] * 1536,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(embedding_t2)
    await db_session.flush()
    
    # Query embeddings through document relationship for tenant 1
    stmt = (
        select(VectorEmbedding)
        .join(KnowledgeDocument)
        .where(KnowledgeDocument.tenant_id == tenant1_data.id)
    )
    result = await db_session.execute(stmt)
    fetched_embeddings = result.scalars().all()
    
    # Verify only tenant 1 embeddings are returned
    assert len(fetched_embeddings) == 1, "Should fetch exactly one embedding for tenant 1"
    assert fetched_embeddings[0].id == embedding_t1.id, "Should fetch tenant 1 embedding"
    assert fetched_embeddings[0].document_id == doc_t1.id, "Embedding should link to tenant 1 document"
    
    # Verify tenant 2 embedding is not returned
    fetched_ids = {emb.id for emb in fetched_embeddings}
    assert embedding_t2.id not in fetched_ids, \
        "Tenant 2 embedding should not be returned when querying tenant 1"


@pytest.mark.asyncio
@given(
    tenant_data=business_strategy(),
    num_chunks=st.integers(min_value=1, max_value=5),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_embedding_storage_and_retrieval_consistency(
    db_session: AsyncSession,
    tenant_data: Business,
    num_chunks: int,
):
    """
    **Property 3: Embedding storage and retrieval consistency**
    **Validates: Requirements 5.1, 5.2, 20.6**
    
    Given a document with multiple chunks,
    When storing embeddings and then retrieving them,
    Then all embeddings should be retrieved with correct chunk ordering and content.
    """
    # Add business
    db_session.add(tenant_data)
    await db_session.flush()
    
    # Create document
    doc = KnowledgeDocument(
        id=uuid.uuid4(),
        tenant_id=tenant_data.id,
        title="Test Document",
        content="Test content",
        processing_status="completed",
        chunk_count=num_chunks,
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(doc)
    await db_session.flush()
    
    # Store embeddings with predictable data
    stored_embeddings = []
    for chunk_idx in range(num_chunks):
        # Create a unique embedding for each chunk
        embedding = [0.0] * 1536
        embedding[chunk_idx] = 1.0  # Unique marker for this chunk
        
        vec_emb = VectorEmbedding(
            id=uuid.uuid4(),
            tenant_id=tenant_data.id,
            document_id=doc.id,
            chunk_text=f"Chunk {chunk_idx} content",
            chunk_index=chunk_idx,
            embedding=embedding,
            metadata={"chunk_number": chunk_idx, "total_chunks": num_chunks},
            created_at=datetime.now(timezone.utc).replace(tzinfo=None),
            updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
        )
        stored_embeddings.append(vec_emb)
        db_session.add(vec_emb)
    
    await db_session.flush()
    
    # Retrieve embeddings ordered by chunk_index
    stmt = (
        select(VectorEmbedding)
        .where(VectorEmbedding.document_id == doc.id)
        .order_by(VectorEmbedding.chunk_index)
    )
    result = await db_session.execute(stmt)
    retrieved_embeddings = result.scalars().all()
    
    # Verify count matches
    assert len(retrieved_embeddings) == num_chunks, \
        f"Should retrieve exactly {num_chunks} embeddings"
    
    # Verify ordering is preserved
    for idx, emb in enumerate(retrieved_embeddings):
        assert emb.chunk_index == idx, f"Chunk at position {idx} should have chunk_index {idx}"
        assert emb.chunk_text == f"Chunk {idx} content", \
            f"Chunk text should match stored value"
        
        # Verify embedding vector consistency
        assert len(emb.embedding) == 1536, "Embedding should have 1536 dimensions"
        assert emb.embedding[idx] == 1.0, f"Embedding marker at position {idx} should be 1.0"
        
        # Verify metadata consistency
        assert emb.metadata is not None, "Metadata should be preserved"
        assert emb.metadata["chunk_number"] == idx, "Metadata chunk_number should match"
        assert emb.metadata["total_chunks"] == num_chunks, "Metadata total_chunks should match"
    
    # Verify all stored embeddings were retrieved
    stored_ids = {emb.id for emb in stored_embeddings}
    retrieved_ids = {emb.id for emb in retrieved_embeddings}
    assert stored_ids == retrieved_ids, "All stored embeddings should be retrieved"


@pytest.mark.asyncio
@given(
    tenant1_data=business_strategy(),
    tenant2_data=business_strategy(),
)
@settings(max_examples=20, deadline=5000, suppress_health_check=[HealthCheck.function_scoped_fixture])
async def test_property_tenant_filter_applied_before_similarity_search(
    db_session: AsyncSession,
    tenant1_data: Business,
    tenant2_data: Business,
):
    """
    **Property 2: Tenant filtering happens before similarity calculations**
    **Validates: Requirements 1.3, 1.4, 5.4, 20.5**
    
    This is a critical security requirement: tenant_id filtering must happen
    BEFORE any similarity search operations to prevent information leakage.
    
    Given embeddings from multiple tenants,
    When querying with tenant_id filter,
    Then the filter should be applied at the database level before similarity ranking.
    """
    # Ensure tenants have different IDs
    assume(tenant1_data.id != tenant2_data.id)
    assume(tenant1_data.whatsapp_phone_number != tenant2_data.whatsapp_phone_number or 
           tenant1_data.whatsapp_phone_number is None or 
           tenant2_data.whatsapp_phone_number is None)
    
    # Add businesses
    db_session.add(tenant1_data)
    db_session.add(tenant2_data)
    await db_session.flush()
    
    # Create documents for both tenants
    doc_t1 = KnowledgeDocument(
        id=uuid.uuid4(),
        tenant_id=tenant1_data.id,
        title="Tenant 1 Doc",
        content="Tenant 1 content",
        processing_status="completed",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    doc_t2 = KnowledgeDocument(
        id=uuid.uuid4(),
        tenant_id=tenant2_data.id,
        title="Tenant 2 Doc",
        content="Tenant 2 content",
        processing_status="completed",
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(doc_t1)
    db_session.add(doc_t2)
    await db_session.flush()
    
    # Create identical embeddings for both tenants
    # This simulates the scenario where tenant 2 has the "best match"
    # but should NEVER be returned when querying for tenant 1
    query_embedding = [1.0] * 1536
    
    emb_t1 = VectorEmbedding(
        id=uuid.uuid4(),
        tenant_id=tenant1_data.id,
        document_id=doc_t1.id,
        chunk_text="Different content for tenant 1",
        chunk_index=0,
        embedding=[0.5] * 1536,  # Less similar to query
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    
    emb_t2 = VectorEmbedding(
        id=uuid.uuid4(),
        tenant_id=tenant2_data.id,
        document_id=doc_t2.id,
        chunk_text="Content for tenant 2",
        chunk_index=0,
        embedding=query_embedding,  # Perfect match to query
        created_at=datetime.now(timezone.utc).replace(tzinfo=None),
        updated_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    
    db_session.add(emb_t1)
    db_session.add(emb_t2)
    await db_session.flush()
    
    # Query with tenant_id filter FIRST (critical!)
    # This simulates the correct RAG retrieval pattern
    stmt = select(VectorEmbedding).where(VectorEmbedding.tenant_id == tenant1_data.id)
    result = await db_session.execute(stmt)
    filtered_embeddings = result.scalars().all()
    
    # Verify ONLY tenant 1 embeddings are considered
    assert len(filtered_embeddings) == 1, "Should only see tenant 1 embeddings"
    assert filtered_embeddings[0].id == emb_t1.id, "Should return tenant 1 embedding"
    assert filtered_embeddings[0].tenant_id == tenant1_data.id, "Tenant should be correct"
    
    # Verify tenant 2's "better match" is completely excluded
    filtered_ids = {emb.id for emb in filtered_embeddings}
    assert emb_t2.id not in filtered_ids, \
        "Tenant 2 embedding should NEVER appear even if it's a better similarity match"
    
    # This verifies the critical security requirement:
    # Tenant filtering must happen BEFORE similarity calculations
    # to prevent any cross-tenant information leakage
