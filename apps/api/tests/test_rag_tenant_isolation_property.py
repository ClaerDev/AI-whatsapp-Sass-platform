"""
Property-based tests for RAG tenant isolation in vector similarity search.

**Property 2: Vector search tenant filtering**
**Validates: Requirements 1.3, 1.4, 20.5**

These tests use Hypothesis to generate arbitrary tenant IDs and queries,
verifying that vector similarity search results never cross tenant boundaries.
The tests ensure that the Knowledge_Base stores and retrieves vectors only for
the requesting Business's Tenant_ID, and that the AI_Agent accesses knowledge
only from the Knowledge_Base filtered by the current Conversation's Tenant_ID.
"""

import uuid
from datetime import datetime
from typing import List

import pytest
from hypothesis import given, strategies as st, assume, settings, HealthCheck
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.knowledge_document import KnowledgeDocument
from app.models.vector_embedding import VectorEmbedding
from app.services.knowledge_base.retriever import RetrieverService


# Custom strategies for generating test data
@st.composite
def tenant_id_strategy(draw):
    """Generate a valid UUID for tenant_id"""
    return uuid.uuid4()


@st.composite
def document_title_strategy(draw):
    """Generate a document title"""
    return draw(
        st.text(
            min_size=3,
            max_size=100,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs")),
        )
    )


@st.composite
def chunk_text_strategy(draw):
    """Generate document chunk text"""
    return draw(
        st.text(
            min_size=10,
            max_size=1000,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs")),
        )
    )


@st.composite
def embedding_vector_strategy(draw, dimension: int = 1536):
    """
    Generate a random embedding vector.
    
    Creates a normalized vector with random values to simulate
    embeddings from different semantic spaces.
    """
    # Generate random floats between -1 and 1
    vector = draw(
        st.lists(
            st.floats(min_value=-1.0, max_value=1.0, allow_nan=False, allow_infinity=False),
            min_size=dimension,
            max_size=dimension,
        )
    )
    
    # Normalize the vector to have reasonable magnitude
    magnitude = sum(x * x for x in vector) ** 0.5
    if magnitude > 0:
        vector = [x / magnitude for x in vector]
    
    return vector


@st.composite
def query_text_strategy(draw):
    """Generate query text"""
    return draw(
        st.text(
            min_size=5,
            max_size=200,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs")),
        )
    )


class TestRAGTenantIsolation:
    """
    Property-based tests for RAG tenant isolation in vector similarity search.
    
    **Property 2: Vector search tenant filtering**
    **Validates: Requirements 1.3, 1.4, 20.5**
    
    Generate arbitrary tenant_id and queries, verify results never cross tenant boundaries.
    """

    @pytest.mark.asyncio
    @given(
        title_1=document_title_strategy(),
        title_2=document_title_strategy(),
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
        vector_1=embedding_vector_strategy(),
        vector_2=embedding_vector_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=25,
    )
    async def test_vector_search_respects_tenant_boundaries(
        self,
        db_session: AsyncSession,
        title_1: str,
        title_2: str,
        chunk_1: str,
        chunk_2: str,
        vector_1: List[float],
        vector_2: List[float],
    ):
        """
        Property test: Vector similarity search never returns cross-tenant results.
        
        For any two tenants with their respective embeddings, querying vector search
        by one tenant_id should never return embeddings from the other tenant,
        regardless of similarity scores.
        
        Validates Requirement 1.3: Knowledge_Base SHALL store and retrieve vectors
        only for the requesting Business's Tenant_ID.
        """
        # Create two distinct businesses (tenants)
        business_1 = Business(name="Tenant 1", ai_configuration={})
        business_2 = Business(name="Tenant 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Ensure tenants have different IDs
        assume(business_1.id != business_2.id)
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title=title_1,
            content="Content for tenant 1",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title=title_2,
            content="Content for tenant 2",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create embeddings for each tenant
        # Even if vectors are similar, they should not cross tenant boundaries
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=vector_1,
        )
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=vector_2,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.flush()
        
        # Query embeddings for tenant 1 using raw SQL
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_1.id)
        )
        tenant_1_embeddings = result.scalars().all()
        
        # Assert: Should only get emb_1, never emb_2
        assert len(tenant_1_embeddings) == 1
        assert tenant_1_embeddings[0].id == emb_1.id
        assert tenant_1_embeddings[0].tenant_id == business_1.id
        assert tenant_1_embeddings[0].chunk_text == chunk_1
        
        # Verify no cross-tenant contamination
        assert all(e.tenant_id == business_1.id for e in tenant_1_embeddings)
        assert all(e.tenant_id != business_2.id for e in tenant_1_embeddings)
        
        # Query embeddings for tenant 2
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_2.id)
        )
        tenant_2_embeddings = result.scalars().all()
        
        # Assert: Should only get emb_2, never emb_1
        assert len(tenant_2_embeddings) == 1
        assert tenant_2_embeddings[0].id == emb_2.id
        assert tenant_2_embeddings[0].tenant_id == business_2.id
        assert tenant_2_embeddings[0].chunk_text == chunk_2
        
        # Verify no cross-tenant contamination
        assert all(e.tenant_id == business_2.id for e in tenant_2_embeddings)
        assert all(e.tenant_id != business_1.id for e in tenant_2_embeddings)

    @pytest.mark.asyncio
    @given(
        num_chunks_tenant_1=st.integers(min_value=2, max_value=5),
        num_chunks_tenant_2=st.integers(min_value=2, max_value=5),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_vector_search_with_multiple_chunks_per_tenant(
        self,
        db_session: AsyncSession,
        num_chunks_tenant_1: int,
        num_chunks_tenant_2: int,
    ):
        """
        Property test: Vector search with multiple chunks maintains tenant isolation.
        
        For any N chunks belonging to different tenants, vector search by one tenant_id
        should return only chunks from that tenant, regardless of the number of chunks.
        
        Validates Requirement 1.3: Knowledge_Base SHALL store and retrieve vectors
        only for the requesting Business's Tenant_ID.
        """
        # Create two businesses (tenants)
        business_1 = Business(name="Business A", ai_configuration={})
        business_2 = Business(name="Business B", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Document A",
            content="Content A",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Document B",
            content="Content B",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create multiple embeddings for tenant 1
        embeddings_1 = []
        for i in range(num_chunks_tenant_1):
            # Create distinct vectors for each chunk
            vector = [0.1 * (i + 1)] * 512 + [0.5] * 512 + [0.2 * (i + 1)] * 512
            emb = VectorEmbedding(
                tenant_id=business_1.id,
                document_id=doc_1.id,
                chunk_text=f"Chunk {i} from tenant 1",
                chunk_index=i,
                embedding=vector,
            )
            embeddings_1.append(emb)
            db_session.add(emb)
        
        # Create multiple embeddings for tenant 2
        embeddings_2 = []
        for i in range(num_chunks_tenant_2):
            # Create similar vectors to test isolation even with high similarity
            vector = [0.1 * (i + 1)] * 512 + [0.5] * 512 + [0.2 * (i + 1)] * 512
            emb = VectorEmbedding(
                tenant_id=business_2.id,
                document_id=doc_2.id,
                chunk_text=f"Chunk {i} from tenant 2",
                chunk_index=i,
                embedding=vector,
            )
            embeddings_2.append(emb)
            db_session.add(emb)
        
        await db_session.flush()
        
        # Query embeddings for tenant 1
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_1.id)
        )
        tenant_1_results = result.scalars().all()
        
        # Assert: Should get exactly num_chunks_tenant_1 results
        assert len(tenant_1_results) == num_chunks_tenant_1
        
        # Verify all results belong to tenant 1
        for emb in tenant_1_results:
            assert emb.tenant_id == business_1.id
            assert emb.document_id == doc_1.id
            assert "tenant 1" in emb.chunk_text
        
        # Query embeddings for tenant 2
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_2.id)
        )
        tenant_2_results = result.scalars().all()
        
        # Assert: Should get exactly num_chunks_tenant_2 results
        assert len(tenant_2_results) == num_chunks_tenant_2
        
        # Verify all results belong to tenant 2
        for emb in tenant_2_results:
            assert emb.tenant_id == business_2.id
            assert emb.document_id == doc_2.id
            assert "tenant 2" in emb.chunk_text

    @pytest.mark.asyncio
    @given(
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
        chunk_3=chunk_text_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_similarity_search_filters_by_tenant_before_ranking(
        self,
        db_session: AsyncSession,
        chunk_1: str,
        chunk_2: str,
        chunk_3: str,
    ):
        """
        Property test: Similarity search applies tenant filter before ranking results.
        
        Even if embeddings from other tenants have higher similarity scores,
        they should never appear in results. Tenant filtering is the first step,
        not the last step.
        
        Validates Requirement 1.3: Knowledge_Base SHALL store and retrieve vectors
        only for the requesting Business's Tenant_ID (filtering happens BEFORE similarity ranking).
        """
        # Create three businesses (tenants)
        business_1 = Business(name="Target Business", ai_configuration={})
        business_2 = Business(name="Other Business 1", ai_configuration={})
        business_3 = Business(name="Other Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2, business_3])
        await db_session.flush()
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Target Doc",
            content="Target content",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Other Doc 1",
            content="Other content 1",
            processing_status="completed",
        )
        doc_3 = KnowledgeDocument(
            tenant_id=business_3.id,
            title="Other Doc 2",
            content="Other content 2",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2, doc_3])
        await db_session.flush()
        
        # Create embeddings with specific similarity patterns
        # Target query vector (what we'll search for)
        query_vector = [0.8] * 512 + [0.2] * 512 + [0.1] * 512
        
        # Embedding for tenant 1 - moderate similarity to query
        vector_1 = [0.6] * 512 + [0.3] * 512 + [0.2] * 512
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=vector_1,
        )
        
        # Embedding for tenant 2 - high similarity to query (should NOT appear in results)
        vector_2 = [0.9] * 512 + [0.2] * 512 + [0.1] * 512  # Very similar to query_vector
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=vector_2,
        )
        
        # Embedding for tenant 3 - high similarity to query (should NOT appear in results)
        vector_3 = [0.85] * 512 + [0.2] * 512 + [0.15] * 512  # Very similar to query_vector
        emb_3 = VectorEmbedding(
            tenant_id=business_3.id,
            document_id=doc_3.id,
            chunk_text=chunk_3,
            chunk_index=0,
            embedding=vector_3,
        )
        
        db_session.add_all([emb_1, emb_2, emb_3])
        await db_session.flush()
        
        # Perform similarity search for tenant 1 only
        # This simulates: SELECT ... WHERE tenant_id = business_1.id ORDER BY similarity
        result = await db_session.execute(
            select(VectorEmbedding)
            .where(VectorEmbedding.tenant_id == business_1.id)
            .order_by(VectorEmbedding.embedding.cosine_distance(query_vector))
        )
        search_results = result.scalars().all()
        
        # Assert: Should only get emb_1, even though emb_2 and emb_3 have higher similarity
        assert len(search_results) == 1
        assert search_results[0].id == emb_1.id
        assert search_results[0].tenant_id == business_1.id
        
        # Verify no results from other tenants appear
        for emb in search_results:
            assert emb.tenant_id == business_1.id
            assert emb.tenant_id not in [business_2.id, business_3.id]

    @pytest.mark.asyncio
    @given(
        num_tenants=st.integers(min_value=2, max_value=5),
        chunks_per_tenant=st.integers(min_value=1, max_value=3),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=15,
    )
    async def test_multi_tenant_vector_isolation_at_scale(
        self,
        db_session: AsyncSession,
        num_tenants: int,
        chunks_per_tenant: int,
    ):
        """
        Property test: Vector isolation holds across multiple tenants at scale.
        
        For any N tenants with M chunks each, querying by one tenant_id should
        return exactly M results, all belonging to that tenant.
        
        Validates Requirements 1.3, 1.4, 20.5: Complete tenant isolation in RAG system.
        """
        # Create multiple businesses (tenants)
        businesses = []
        for i in range(num_tenants):
            business = Business(name=f"Business {i}", ai_configuration={})
            db_session.add(business)
            businesses.append(business)
        await db_session.flush()
        
        # Create documents and embeddings for each tenant
        all_embeddings = {}
        for i, business in enumerate(businesses):
            doc = KnowledgeDocument(
                tenant_id=business.id,
                title=f"Document {i}",
                content=f"Content {i}",
                processing_status="completed",
            )
            db_session.add(doc)
            await db_session.flush()
            
            # Create multiple chunks for this tenant
            tenant_embeddings = []
            for j in range(chunks_per_tenant):
                # Create unique vector for each chunk
                vector = [0.1 * (j + 1)] * 512 + [0.5 * (i + 1)] * 512 + [0.3] * 512
                emb = VectorEmbedding(
                    tenant_id=business.id,
                    document_id=doc.id,
                    chunk_text=f"Tenant {i} chunk {j}",
                    chunk_index=j,
                    embedding=vector,
                )
                tenant_embeddings.append(emb)
                db_session.add(emb)
            
            all_embeddings[business.id] = tenant_embeddings
        
        await db_session.flush()
        
        # For each tenant, verify isolation
        for business in businesses:
            result = await db_session.execute(
                select(VectorEmbedding).where(VectorEmbedding.tenant_id == business.id)
            )
            tenant_results = result.scalars().all()
            
            # Assert: Should get exactly chunks_per_tenant results
            assert len(tenant_results) == chunks_per_tenant
            
            # Verify all results belong to this tenant only
            for emb in tenant_results:
                assert emb.tenant_id == business.id
                assert f"Tenant {businesses.index(business)}" in emb.chunk_text
            
            # Verify no results from other tenants
            other_tenant_ids = [b.id for b in businesses if b.id != business.id]
            for emb in tenant_results:
                assert emb.tenant_id not in other_tenant_ids

    @pytest.mark.asyncio
    @given(
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_conversation_tenant_filters_knowledge_retrieval(
        self,
        db_session: AsyncSession,
        chunk_1: str,
        chunk_2: str,
    ):
        """
        Property test: AI_Agent accesses knowledge filtered by Conversation's Tenant_ID.
        
        Simulates the scenario where an AI_Agent handling a conversation for tenant A
        should never retrieve knowledge from tenant B, even if tenant B has relevant content.
        
        Validates Requirement 1.4: AI_Agent SHALL access knowledge only from the
        Knowledge_Base filtered by the current Conversation's Tenant_ID.
        """
        # Create two businesses representing two different conversations
        conversation_tenant_1 = Business(name="Conversation Tenant 1", ai_configuration={})
        conversation_tenant_2 = Business(name="Conversation Tenant 2", ai_configuration={})
        db_session.add_all([conversation_tenant_1, conversation_tenant_2])
        await db_session.flush()
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=conversation_tenant_1.id,
            title="Tenant 1 Knowledge",
            content="Tenant 1 content",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=conversation_tenant_2.id,
            title="Tenant 2 Knowledge",
            content="Tenant 2 content",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create embeddings for each tenant
        vector_1 = [0.5] * 1536
        vector_2 = [0.6] * 1536
        
        emb_1 = VectorEmbedding(
            tenant_id=conversation_tenant_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=vector_1,
        )
        emb_2 = VectorEmbedding(
            tenant_id=conversation_tenant_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=vector_2,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.flush()
        
        # Simulate AI_Agent retrieving knowledge for a conversation from tenant 1
        # The query MUST filter by the conversation's tenant_id
        result = await db_session.execute(
            select(VectorEmbedding)
            .join(KnowledgeDocument, VectorEmbedding.document_id == KnowledgeDocument.id)
            .where(VectorEmbedding.tenant_id == conversation_tenant_1.id)
            .where(KnowledgeDocument.processing_status == "completed")
        )
        knowledge_for_conversation = result.scalars().all()
        
        # Assert: AI_Agent should only get knowledge from conversation's tenant
        assert len(knowledge_for_conversation) == 1
        assert knowledge_for_conversation[0].id == emb_1.id
        assert knowledge_for_conversation[0].tenant_id == conversation_tenant_1.id
        assert knowledge_for_conversation[0].chunk_text == chunk_1
        
        # Verify no knowledge from other tenants
        for emb in knowledge_for_conversation:
            assert emb.tenant_id == conversation_tenant_1.id
            assert emb.tenant_id != conversation_tenant_2.id

    @pytest.mark.asyncio
    @given(
        title_1=document_title_strategy(),
        title_2=document_title_strategy(),
        chunk_text=chunk_text_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_completed_documents_only_appear_in_tenant_search(
        self,
        db_session: AsyncSession,
        title_1: str,
        title_2: str,
        chunk_text: str,
    ):
        """
        Property test: Only completed documents from the correct tenant appear in search.
        
        Validates that tenant filtering is combined with document status filtering,
        ensuring AI_Agent only accesses completed documents from the correct tenant.
        
        Validates Requirements 1.3, 1.4: Combined tenant and status filtering in RAG.
        """
        # Create two businesses
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create completed document for tenant 1
        doc_1_completed = KnowledgeDocument(
            tenant_id=business_1.id,
            title=title_1,
            content="Completed content",
            processing_status="completed",
        )
        
        # Create pending document for tenant 1 (should not appear in search)
        doc_1_pending = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Pending doc",
            content="Pending content",
            processing_status="pending",
        )
        
        # Create completed document for tenant 2 (should not appear in tenant 1 search)
        doc_2_completed = KnowledgeDocument(
            tenant_id=business_2.id,
            title=title_2,
            content="Other tenant content",
            processing_status="completed",
        )
        
        db_session.add_all([doc_1_completed, doc_1_pending, doc_2_completed])
        await db_session.flush()
        
        # Create embeddings
        vector = [0.5] * 1536
        
        emb_1_completed = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1_completed.id,
            chunk_text=chunk_text,
            chunk_index=0,
            embedding=vector,
        )
        emb_1_pending = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1_pending.id,
            chunk_text="Pending chunk",
            chunk_index=0,
            embedding=vector,
        )
        emb_2_completed = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2_completed.id,
            chunk_text="Other tenant chunk",
            chunk_index=0,
            embedding=vector,
        )
        
        db_session.add_all([emb_1_completed, emb_1_pending, emb_2_completed])
        await db_session.flush()
        
        # Query embeddings for tenant 1 with completed documents only
        result = await db_session.execute(
            select(VectorEmbedding)
            .join(KnowledgeDocument, VectorEmbedding.document_id == KnowledgeDocument.id)
            .where(VectorEmbedding.tenant_id == business_1.id)
            .where(KnowledgeDocument.processing_status == "completed")
        )
        search_results = result.scalars().all()
        
        # Assert: Should only get embedding from completed document of tenant 1
        assert len(search_results) == 1
        assert search_results[0].id == emb_1_completed.id
        assert search_results[0].tenant_id == business_1.id
        assert search_results[0].chunk_text == chunk_text
        
        # Verify no pending documents or other tenants appear
        for emb in search_results:
            assert emb.tenant_id == business_1.id
            assert emb.document_id == doc_1_completed.id


class TestRetrieverServiceTenantIsolation:
    """
    Property-based tests for RetrieverService with mocked embeddings.
    
    **Property 2: Vector search tenant filtering (end-to-end)**
    **Validates: Requirements 1.3, 1.4, 20.5**
    
    Tests the complete retrieval pipeline including the RetrieverService.retrieve() method.
    """

    @pytest.mark.asyncio
    @given(
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
        query_text=query_text_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_retriever_service_never_returns_cross_tenant_results(
        self,
        db_session: AsyncSession,
        chunk_1: str,
        chunk_2: str,
        query_text: str,
    ):
        """
        Property test: RetrieverService.retrieve() never returns cross-tenant results.
        
        For any two tenants with embeddings, retrieval for one tenant should never
        return results from the other tenant, even if embeddings are similar.
        
        Validates Requirement 1.3: Knowledge_Base SHALL store and retrieve vectors
        only for the requesting Business's Tenant_ID.
        """
        # Create two businesses (tenants)
        business_1 = Business(name="Business Alpha", ai_configuration={})
        business_2 = Business(name="Business Beta", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Alpha Document",
            content="Alpha content",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Beta Document",
            content="Beta content",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create query vector (what we'll search for)
        query_vector = [0.5] * 1536
        
        # Create embeddings with similar vectors (to test isolation even with similarity)
        similar_vector_1 = [0.5] * 512 + [0.4] * 512 + [0.6] * 512
        similar_vector_2 = [0.5] * 512 + [0.45] * 512 + [0.55] * 512  # Very similar
        
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=similar_vector_1,
        )
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=similar_vector_2,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.commit()
        
        # Create mock embedder that returns the query vector
        class MockEmbedder:
            async def generate_embedding(self, text: str) -> list[float]:
                return query_vector
        
        # Create retriever service with mock embedder
        retriever = RetrieverService(
            embedder=MockEmbedder(),
            top_k=10,
            similarity_threshold=0.0,  # No threshold to ensure we catch any results
        )
        
        # Retrieve knowledge for business 1
        results_1 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_1.id,
            query=query_text,
        )
        
        # Assert: Should only get results from business 1
        assert all(
            result.chunk_text == chunk_1 for result in results_1
        ), "Retrieved results should only contain chunks from tenant 1"
        
        # Verify no results contain chunks from business 2
        for result in results_1:
            assert result.chunk_text != chunk_2, \
                f"Found cross-tenant contamination: tenant 1 results contain tenant 2 chunk"
        
        # Retrieve knowledge for business 2
        results_2 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_2.id,
            query=query_text,
        )
        
        # Assert: Should only get results from business 2
        assert all(
            result.chunk_text == chunk_2 for result in results_2
        ), "Retrieved results should only contain chunks from tenant 2"
        
        # Verify no results contain chunks from business 1
        for result in results_2:
            assert result.chunk_text != chunk_1, \
                f"Found cross-tenant contamination: tenant 2 results contain tenant 1 chunk"

    @pytest.mark.asyncio
    @given(
        num_chunks_per_tenant=st.integers(min_value=1, max_value=5),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=15,
    )
    async def test_retriever_service_returns_correct_count_per_tenant(
        self,
        db_session: AsyncSession,
        num_chunks_per_tenant: int,
    ):
        """
        Property test: RetrieverService returns correct number of chunks per tenant.
        
        For N chunks belonging to different tenants, retrieval for one tenant should
        return at most N results, all from that tenant.
        
        Validates Requirement 1.3: Knowledge_Base SHALL store and retrieve vectors
        only for the requesting Business's Tenant_ID.
        """
        # Create two businesses
        business_1 = Business(name="Tenant A", ai_configuration={})
        business_2 = Business(name="Tenant B", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create documents
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Document A",
            content="Content A",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Document B",
            content="Content B",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create multiple embeddings for each tenant
        query_vector = [0.5] * 1536
        
        for i in range(num_chunks_per_tenant):
            # Tenant 1 embeddings (similar to query)
            vector_1 = [0.5 + (0.01 * i)] * 512 + [0.4] * 512 + [0.6] * 512
            emb_1 = VectorEmbedding(
                tenant_id=business_1.id,
                document_id=doc_1.id,
                chunk_text=f"Tenant A chunk {i}",
                chunk_index=i,
                embedding=vector_1,
            )
            db_session.add(emb_1)
            
            # Tenant 2 embeddings (also similar to query)
            vector_2 = [0.5 + (0.01 * i)] * 512 + [0.45] * 512 + [0.55] * 512
            emb_2 = VectorEmbedding(
                tenant_id=business_2.id,
                document_id=doc_2.id,
                chunk_text=f"Tenant B chunk {i}",
                chunk_index=i,
                embedding=vector_2,
            )
            db_session.add(emb_2)
        
        await db_session.commit()
        
        # Create mock embedder
        class MockEmbedder:
            async def generate_embedding(self, text: str) -> list[float]:
                return query_vector
        
        # Create retriever with high top_k to get all results
        retriever = RetrieverService(
            embedder=MockEmbedder(),
            top_k=100,
            similarity_threshold=0.0,
        )
        
        # Retrieve for tenant 1
        results_1 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_1.id,
            query="test query",
        )
        
        # Assert: Should get exactly num_chunks_per_tenant results
        assert len(results_1) == num_chunks_per_tenant, \
            f"Expected {num_chunks_per_tenant} results for tenant 1, got {len(results_1)}"
        
        # Verify all results are from tenant 1
        for result in results_1:
            assert "Tenant A" in result.chunk_text, \
                f"Result '{result.chunk_text}' does not belong to Tenant A"
            assert "Tenant B" not in result.chunk_text, \
                f"Result '{result.chunk_text}' belongs to Tenant B (cross-tenant leak)"
        
        # Retrieve for tenant 2
        results_2 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_2.id,
            query="test query",
        )
        
        # Assert: Should get exactly num_chunks_per_tenant results
        assert len(results_2) == num_chunks_per_tenant, \
            f"Expected {num_chunks_per_tenant} results for tenant 2, got {len(results_2)}"
        
        # Verify all results are from tenant 2
        for result in results_2:
            assert "Tenant B" in result.chunk_text, \
                f"Result '{result.chunk_text}' does not belong to Tenant B"
            assert "Tenant A" not in result.chunk_text, \
                f"Result '{result.chunk_text}' belongs to Tenant A (cross-tenant leak)"

    @pytest.mark.asyncio
    @given(
        threshold=st.floats(min_value=0.5, max_value=0.95),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=15,
    )
    async def test_retriever_empty_results_maintains_tenant_isolation(
        self,
        db_session: AsyncSession,
        threshold: float,
    ):
        """
        Property test: Empty retrieval results still maintain tenant isolation.
        
        When no results meet the similarity threshold for a tenant, the retriever
        should return an empty list rather than returning results from other tenants.
        
        Validates Requirement 5.6: Knowledge_Base SHALL return empty result set
        without error when no relevant knowledge is found (and never cross tenant boundaries).
        """
        # Create two businesses
        business_1 = Business(name="Business One", ai_configuration={})
        business_2 = Business(name="Business Two", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create documents
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Doc One",
            content="Content One",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Doc Two",
            content="Content Two",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Query vector
        query_vector = [1.0] * 512 + [0.0] * 512 + [0.0] * 512
        
        # Create embedding for tenant 1 with LOW similarity to query
        low_similarity_vector_1 = [0.0] * 512 + [1.0] * 512 + [0.0] * 512  # Orthogonal
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text="Low similarity chunk for tenant 1",
            chunk_index=0,
            embedding=low_similarity_vector_1,
        )
        
        # Create embedding for tenant 2 with HIGH similarity to query
        high_similarity_vector_2 = [0.95] * 512 + [0.05] * 512 + [0.05] * 512  # Very similar
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text="High similarity chunk for tenant 2",
            chunk_index=0,
            embedding=high_similarity_vector_2,
        )
        
        db_session.add_all([emb_1, emb_2])
        await db_session.commit()
        
        # Create mock embedder
        class MockEmbedder:
            async def generate_embedding(self, text: str) -> list[float]:
                return query_vector
        
        # Create retriever with high threshold
        retriever = RetrieverService(
            embedder=MockEmbedder(),
            top_k=10,
            similarity_threshold=threshold,
        )
        
        # Retrieve for tenant 1 (has low similarity, likely below threshold)
        results_1 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_1.id,
            query="test query",
        )
        
        # If results are empty, that's correct behavior (no cross-tenant contamination)
        # If results are not empty, they must ALL be from tenant 1
        for result in results_1:
            assert "tenant 1" in result.chunk_text.lower(), \
                f"Empty/low results scenario leaked tenant 2 data: {result.chunk_text}"
            assert "tenant 2" not in result.chunk_text.lower(), \
                f"Cross-tenant contamination in low-similarity results"
        
        # Critical: Tenant 1 should NEVER get tenant 2's high-similarity chunk
        for result in results_1:
            assert result.chunk_text != "High similarity chunk for tenant 2", \
                "CRITICAL: Tenant 1 retrieved high-similarity chunk from tenant 2!"

    @pytest.mark.asyncio
    @given(
        num_tenants=st.integers(min_value=2, max_value=4),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=10,
    )
    async def test_retriever_service_isolation_with_multiple_tenants(
        self,
        db_session: AsyncSession,
        num_tenants: int,
    ):
        """
        Property test: Retriever service maintains isolation across multiple tenants.
        
        For N tenants, each with similar content, retrieval for one tenant should
        only return that tenant's content, never content from any other tenant.
        
        Validates Requirements 1.3, 1.4, 20.5: Complete tenant isolation in RAG
        system across multiple tenants.
        """
        # Create multiple businesses
        businesses = []
        for i in range(num_tenants):
            business = Business(name=f"Business {i}", ai_configuration={})
            db_session.add(business)
            businesses.append(business)
        await db_session.flush()
        
        # Query vector (shared across all tenants)
        query_vector = [0.6] * 1536
        
        # Create documents and embeddings for each tenant
        # All tenants have similar content to test isolation
        for i, business in enumerate(businesses):
            doc = KnowledgeDocument(
                tenant_id=business.id,
                title=f"Document {i}",
                content=f"Content {i}",
                processing_status="completed",
            )
            db_session.add(doc)
            await db_session.flush()
            
            # Create embedding with similar vector (to test isolation with high similarity)
            similar_vector = [0.6 + (0.01 * i)] * 512 + [0.4] * 512 + [0.5] * 512
            emb = VectorEmbedding(
                tenant_id=business.id,
                document_id=doc.id,
                chunk_text=f"Chunk from tenant {i}",
                chunk_index=0,
                embedding=similar_vector,
            )
            db_session.add(emb)
        
        await db_session.commit()
        
        # Create mock embedder
        class MockEmbedder:
            async def generate_embedding(self, text: str) -> list[float]:
                return query_vector
        
        # Create retriever
        retriever = RetrieverService(
            embedder=MockEmbedder(),
            top_k=10,
            similarity_threshold=0.0,
        )
        
        # Test retrieval for each tenant
        for i, business in enumerate(businesses):
            results = await retriever.retrieve(
                db=db_session,
                tenant_id=business.id,
                query="test query",
            )
            
            # Assert: Should only get results from this tenant
            for result in results:
                assert f"tenant {i}" in result.chunk_text.lower(), \
                    f"Tenant {i} results should only contain 'tenant {i}'"
                
                # Verify no contamination from other tenants
                for j in range(num_tenants):
                    if j != i:
                        assert f"tenant {j}" not in result.chunk_text.lower(), \
                            f"Tenant {i} retrieved content from tenant {j}: {result.chunk_text}"

    @pytest.mark.asyncio
    @given(
        similar_content=st.text(
            min_size=20,
            max_size=200,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "Zs")),
        ),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=15,
    )
    async def test_retriever_isolation_with_identical_content(
        self,
        db_session: AsyncSession,
        similar_content: str,
    ):
        """
        Property test: Tenant isolation holds even with identical content.
        
        When multiple tenants have identical or very similar content,
        retrieval should still respect tenant boundaries and never mix results.
        
        This is a critical edge case: semantic similarity should never override
        tenant isolation.
        
        Validates Requirement 1.3: Tenant filtering is enforced BEFORE similarity
        ranking, not after.
        """
        # Create two businesses with identical content
        business_1 = Business(name="Company X", ai_configuration={})
        business_2 = Business(name="Company Y", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Create documents with identical content
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Services",
            content=similar_content,
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Services",
            content=similar_content,
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Create identical embeddings (simulating identical content)
        identical_vector = [0.7] * 768 + [0.3] * 768
        
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=similar_content,
            chunk_index=0,
            embedding=identical_vector,
        )
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=similar_content,
            chunk_index=0,
            embedding=identical_vector,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.commit()
        
        # Create mock embedder that returns identical vector
        class MockEmbedder:
            async def generate_embedding(self, text: str) -> list[float]:
                return identical_vector
        
        # Create retriever
        retriever = RetrieverService(
            embedder=MockEmbedder(),
            top_k=10,
            similarity_threshold=0.0,
        )
        
        # Retrieve for business 1
        results_1 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_1.id,
            query=similar_content,
        )
        
        # Assert: Should get exactly 1 result from business 1
        assert len(results_1) == 1, \
            f"Expected exactly 1 result for tenant 1, got {len(results_1)}"
        assert results_1[0].document_id == doc_1.id, \
            "Result should be from tenant 1's document"
        
        # Retrieve for business 2
        results_2 = await retriever.retrieve(
            db=db_session,
            tenant_id=business_2.id,
            query=similar_content,
        )
        
        # Assert: Should get exactly 1 result from business 2
        assert len(results_2) == 1, \
            f"Expected exactly 1 result for tenant 2, got {len(results_2)}"
        assert results_2[0].document_id == doc_2.id, \
            "Result should be from tenant 2's document"
        
        # Critical: Results should be from different documents
        assert results_1[0].document_id != results_2[0].document_id, \
            "CRITICAL: Identical content caused tenant boundaries to be crossed!"


# Note: These tests validate both database-level AND service-level tenant isolation.
# The RetrieverService tests use mocked EmbedderService to avoid OpenAI API calls
# while still testing the complete retrieval pipeline with tenant filtering.
# 
# The tests confirm the critical invariant: tenant_id filtering in SQL queries
# ensures that vector similarity search never crosses tenant boundaries, regardless
# of similarity scores, content similarity, or number of tenants.
