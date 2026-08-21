"""
Property-based tests for embedding storage and retrieval consistency.

**Property 3: Embedding storage and retrieval consistency**
**Validates: Requirements 5.1, 5.2, 20.6**

These tests use Hypothesis to generate arbitrary text chunks and verify that
stored embeddings match retrieval (round-trip consistency). The tests ensure
that the Knowledge_Base stores document chunks with vector embeddings correctly,
and that embeddings generated and stored can be retrieved accurately without
data corruption or loss.
"""

import uuid
from typing import List

import pytest
from hypothesis import given, strategies as st, assume, settings, HealthCheck
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.business import Business
from app.models.knowledge_document import KnowledgeDocument
from app.models.vector_embedding import VectorEmbedding


# Custom strategies for generating test data
@st.composite
def document_title_strategy(draw):
    """Generate a document title"""
    return draw(
        st.text(
            min_size=3,
            max_size=100,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs")),
        ).filter(lambda x: x.strip())  # Ensure non-empty after stripping
    )


@st.composite
def chunk_text_strategy(draw):
    """Generate document chunk text"""
    return draw(
        st.text(
            min_size=10,
            max_size=1000,
            alphabet=st.characters(whitelist_categories=("L", "Nd", "P", "Zs")),
        ).filter(lambda x: x.strip())  # Ensure non-empty after stripping
    )


@st.composite
def embedding_vector_strategy(draw, dimension: int = 1536):
    """
    Generate a random embedding vector.
    
    Creates a normalized vector with random values to simulate
    embeddings from OpenAI embedding models.
    """
    # Generate random floats between -1 and 1
    vector = draw(
        st.lists(
            st.floats(
                min_value=-1.0,
                max_value=1.0,
                allow_nan=False,
                allow_infinity=False,
                allow_subnormal=False,
            ),
            min_size=dimension,
            max_size=dimension,
        )
    )
    
    # Normalize the vector to have unit length (L2 normalization)
    # This matches typical embedding model output
    magnitude = sum(x * x for x in vector) ** 0.5
    if magnitude > 0:
        vector = [x / magnitude for x in vector]
    
    return vector


@st.composite
def metadata_strategy(draw):
    """Generate optional metadata dictionary"""
    has_metadata = draw(st.booleans())
    if not has_metadata:
        return None
    
    return draw(
        st.fixed_dictionaries({
            "source": st.text(min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=("L", "Nd"))),
            "page": st.integers(min_value=1, max_value=1000),
        })
    )


class TestEmbeddingRoundTripConsistency:
    """
    Property-based tests for embedding storage and retrieval consistency.
    
    **Property 3: Embedding storage and retrieval consistency**
    **Validates: Requirements 5.1, 5.2, 20.6**
    
    Generate arbitrary text chunks, store embeddings, retrieve them,
    and verify they match what was stored (round-trip consistency).
    """

    @pytest.mark.asyncio
    @given(
        title=document_title_strategy(),
        chunk_text=chunk_text_strategy(),
        embedding=embedding_vector_strategy(),
        metadata=metadata_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=30,
    )
    async def test_single_embedding_round_trip(
        self,
        db_session: AsyncSession,
        title: str,
        chunk_text: str,
        embedding: List[float],
        metadata: dict | None,
    ):
        """
        Property test: Single embedding round-trip consistency.
        
        For any arbitrary text chunk and embedding vector, storing the embedding
        in the database and then retrieving it should return exactly the same
        embedding vector and chunk text.
        
        Validates Requirement 5.1: Knowledge_Base stores Business documents
        as chunked text with vector embeddings.
        """
        # Create a test business (tenant)
        business = Business(name="Test Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        # Create a knowledge document
        document = KnowledgeDocument(
            tenant_id=business.id,
            title=title,
            content="Original document content",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Store the embedding
        original_embedding = VectorEmbedding(
            tenant_id=business.id,
            document_id=document.id,
            chunk_text=chunk_text,
            chunk_index=0,
            embedding=embedding,
            extra_metadata=metadata,
        )
        db_session.add(original_embedding)
        await db_session.commit()
        
        # Store the original ID for retrieval
        embedding_id = original_embedding.id
        
        # Retrieve the embedding from the database
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.id == embedding_id)
        )
        retrieved_embedding = result.scalar_one()
        
        # Assert: Retrieved embedding matches original
        assert retrieved_embedding.id == original_embedding.id
        assert retrieved_embedding.tenant_id == business.id
        assert retrieved_embedding.document_id == document.id
        assert retrieved_embedding.chunk_text == chunk_text
        assert retrieved_embedding.chunk_index == 0
        assert retrieved_embedding.extra_metadata == metadata
        
        # Critical: Vector embedding should match exactly
        assert len(retrieved_embedding.embedding) == len(embedding), \
            f"Embedding dimension mismatch: expected {len(embedding)}, got {len(retrieved_embedding.embedding)}"
        
        # Compare vectors element-by-element with tolerance for floating point precision
        for i, (original_val, retrieved_val) in enumerate(
            zip(embedding, retrieved_embedding.embedding)
        ):
            assert abs(original_val - retrieved_val) < 1e-6, \
                f"Embedding mismatch at index {i}: original={original_val}, retrieved={retrieved_val}"

    @pytest.mark.asyncio
    @given(
        num_chunks=st.integers(min_value=2, max_value=10),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_multiple_embeddings_round_trip(
        self,
        db_session: AsyncSession,
        num_chunks: int,
    ):
        """
        Property test: Multiple embeddings round-trip consistency.
        
        For any N chunks of a document, storing N embeddings and retrieving them
        should return all N embeddings with correct ordering and content.
        
        Validates Requirement 5.1: Knowledge_Base stores Business documents
        as chunked text with vector embeddings (multiple chunks per document).
        """
        # Create a test business
        business = Business(name="Multi-Chunk Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        # Create a knowledge document
        document = KnowledgeDocument(
            tenant_id=business.id,
            title="Multi-Chunk Document",
            content="Document with multiple chunks",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Generate and store multiple embeddings
        original_embeddings = []
        for i in range(num_chunks):
            # Create unique vector for each chunk
            vector = [(i + 1) * 0.1] * 512 + [0.5] * 512 + [(i + 1) * 0.05] * 512
            
            # Normalize the vector
            magnitude = sum(x * x for x in vector) ** 0.5
            if magnitude > 0:
                vector = [x / magnitude for x in vector]
            
            embedding = VectorEmbedding(
                tenant_id=business.id,
                document_id=document.id,
                chunk_text=f"Chunk {i} of the document",
                chunk_index=i,
                embedding=vector,
                metadata={"chunk_number": i},
            )
            db_session.add(embedding)
            original_embeddings.append(embedding)
        
        await db_session.commit()
        
        # Retrieve all embeddings for the document
        result = await db_session.execute(
            select(VectorEmbedding)
            .where(VectorEmbedding.document_id == document.id)
            .order_by(VectorEmbedding.chunk_index)
        )
        retrieved_embeddings = result.scalars().all()
        
        # Assert: Should get exactly num_chunks embeddings
        assert len(retrieved_embeddings) == num_chunks, \
            f"Expected {num_chunks} embeddings, got {len(retrieved_embeddings)}"
        
        # Verify each embedding round-trip
        for i, (original, retrieved) in enumerate(
            zip(original_embeddings, retrieved_embeddings)
        ):
            assert retrieved.id == original.id
            assert retrieved.tenant_id == business.id
            assert retrieved.document_id == document.id
            assert retrieved.chunk_text == f"Chunk {i} of the document"
            assert retrieved.chunk_index == i
            assert retrieved.metadata == {"chunk_number": i}
            
            # Verify vector embedding matches
            assert len(retrieved.embedding) == 1536, \
                f"Embedding {i} dimension mismatch"
            
            for j, (orig_val, retr_val) in enumerate(
                zip(original.embedding, retrieved.embedding)
            ):
                assert abs(orig_val - retr_val) < 1e-6, \
                    f"Embedding {i} mismatch at index {j}"

    @pytest.mark.asyncio
    @given(
        chunk_1=chunk_text_strategy(),
        chunk_2=chunk_text_strategy(),
        embedding_1=embedding_vector_strategy(),
        embedding_2=embedding_vector_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=25,
    )
    async def test_tenant_isolated_embedding_round_trip(
        self,
        db_session: AsyncSession,
        chunk_1: str,
        chunk_2: str,
        embedding_1: List[float],
        embedding_2: List[float],
    ):
        """
        Property test: Embeddings maintain tenant isolation during round-trip.
        
        When storing embeddings for multiple tenants, retrieving embeddings
        by tenant_id should return only that tenant's embeddings with correct values.
        
        Validates Requirements 5.1, 5.2: Knowledge_Base stores embeddings with
        proper tenant isolation.
        """
        # Create two businesses (tenants)
        business_1 = Business(name="Business 1", ai_configuration={})
        business_2 = Business(name="Business 2", ai_configuration={})
        db_session.add_all([business_1, business_2])
        await db_session.flush()
        
        # Ensure tenants are different
        assume(business_1.id != business_2.id)
        
        # Create documents for each tenant
        doc_1 = KnowledgeDocument(
            tenant_id=business_1.id,
            title="Doc 1",
            content="Content 1",
            processing_status="completed",
        )
        doc_2 = KnowledgeDocument(
            tenant_id=business_2.id,
            title="Doc 2",
            content="Content 2",
            processing_status="completed",
        )
        db_session.add_all([doc_1, doc_2])
        await db_session.flush()
        
        # Store embeddings for each tenant
        emb_1 = VectorEmbedding(
            tenant_id=business_1.id,
            document_id=doc_1.id,
            chunk_text=chunk_1,
            chunk_index=0,
            embedding=embedding_1,
        )
        emb_2 = VectorEmbedding(
            tenant_id=business_2.id,
            document_id=doc_2.id,
            chunk_text=chunk_2,
            chunk_index=0,
            embedding=embedding_2,
        )
        db_session.add_all([emb_1, emb_2])
        await db_session.commit()
        
        # Retrieve embeddings for tenant 1
        result_1 = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_1.id)
        )
        tenant_1_embeddings = result_1.scalars().all()
        
        # Assert: Should get only tenant 1's embedding
        assert len(tenant_1_embeddings) == 1
        retrieved_1 = tenant_1_embeddings[0]
        assert retrieved_1.id == emb_1.id
        assert retrieved_1.tenant_id == business_1.id
        assert retrieved_1.chunk_text == chunk_1
        
        # Verify embedding vector matches
        for i, (orig, retr) in enumerate(zip(embedding_1, retrieved_1.embedding)):
            assert abs(orig - retr) < 1e-6, \
                f"Tenant 1 embedding mismatch at index {i}"
        
        # Retrieve embeddings for tenant 2
        result_2 = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.tenant_id == business_2.id)
        )
        tenant_2_embeddings = result_2.scalars().all()
        
        # Assert: Should get only tenant 2's embedding
        assert len(tenant_2_embeddings) == 1
        retrieved_2 = tenant_2_embeddings[0]
        assert retrieved_2.id == emb_2.id
        assert retrieved_2.tenant_id == business_2.id
        assert retrieved_2.chunk_text == chunk_2
        
        # Verify embedding vector matches
        for i, (orig, retr) in enumerate(zip(embedding_2, retrieved_2.embedding)):
            assert abs(orig - retr) < 1e-6, \
                f"Tenant 2 embedding mismatch at index {i}"

    @pytest.mark.asyncio
    @given(
        embedding=embedding_vector_strategy(dimension=1536),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=30,
    )
    async def test_embedding_dimension_consistency(
        self,
        db_session: AsyncSession,
        embedding: List[float],
    ):
        """
        Property test: Embedding dimension remains consistent after storage.
        
        For any embedding vector of dimension 1536, storing and retrieving
        should preserve the exact dimension (no truncation or padding).
        
        Validates Requirement 5.2: Embeddings use OpenAI embedding models
        (which produce 1536-dimensional vectors for text-embedding-3-small).
        """
        # Verify input dimension
        assert len(embedding) == 1536, f"Test input has incorrect dimension: {len(embedding)}"
        
        # Create business and document
        business = Business(name="Dimension Test Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        document = KnowledgeDocument(
            tenant_id=business.id,
            title="Dimension Test Doc",
            content="Content",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Store embedding
        vector_embedding = VectorEmbedding(
            tenant_id=business.id,
            document_id=document.id,
            chunk_text="Test chunk for dimension consistency",
            chunk_index=0,
            embedding=embedding,
        )
        db_session.add(vector_embedding)
        await db_session.commit()
        
        # Retrieve embedding
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.id == vector_embedding.id)
        )
        retrieved = result.scalar_one()
        
        # Assert: Dimension must be exactly 1536
        assert len(retrieved.embedding) == 1536, \
            f"Retrieved embedding has incorrect dimension: {len(retrieved.embedding)}"
        
        # Verify values match
        for i, (orig, retr) in enumerate(zip(embedding, retrieved.embedding)):
            assert abs(orig - retr) < 1e-6, \
                f"Embedding value mismatch at index {i}: original={orig}, retrieved={retr}"

    @pytest.mark.asyncio
    @given(
        num_documents=st.integers(min_value=2, max_value=5),
        chunks_per_doc=st.integers(min_value=1, max_value=3),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=15,
    )
    async def test_batch_embedding_round_trip_consistency(
        self,
        db_session: AsyncSession,
        num_documents: int,
        chunks_per_doc: int,
    ):
        """
        Property test: Batch embedding storage maintains consistency at scale.
        
        For N documents with M chunks each, storing all N×M embeddings and
        retrieving them should return all embeddings with correct associations
        and values.
        
        Validates Requirement 5.1: Knowledge_Base stores multiple documents
        with multiple chunks, maintaining correct relationships.
        """
        # Create business
        business = Business(name="Batch Test Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        # Store all embeddings with their expected properties
        expected_embeddings = []
        
        # Create multiple documents
        for doc_idx in range(num_documents):
            document = KnowledgeDocument(
                tenant_id=business.id,
                title=f"Document {doc_idx}",
                content=f"Content for document {doc_idx}",
                processing_status="completed",
            )
            db_session.add(document)
            await db_session.flush()
            
            # Create multiple chunks per document
            for chunk_idx in range(chunks_per_doc):
                # Create unique vector
                base_value = (doc_idx + 1) * 0.1 + (chunk_idx + 1) * 0.01
                vector = [base_value] * 512 + [0.5] * 512 + [base_value * 0.5] * 512
                
                # Normalize
                magnitude = sum(x * x for x in vector) ** 0.5
                if magnitude > 0:
                    vector = [x / magnitude for x in vector]
                
                embedding = VectorEmbedding(
                    tenant_id=business.id,
                    document_id=document.id,
                    chunk_text=f"Doc {doc_idx} Chunk {chunk_idx}",
                    chunk_index=chunk_idx,
                    embedding=vector,
                )
                db_session.add(embedding)
                expected_embeddings.append({
                    "document_id": document.id,
                    "chunk_text": f"Doc {doc_idx} Chunk {chunk_idx}",
                    "chunk_index": chunk_idx,
                    "embedding": vector,
                })
        
        await db_session.commit()
        
        # Retrieve all embeddings for the business
        result = await db_session.execute(
            select(VectorEmbedding)
            .where(VectorEmbedding.tenant_id == business.id)
            .order_by(VectorEmbedding.document_id, VectorEmbedding.chunk_index)
        )
        retrieved_embeddings = result.scalars().all()
        
        # Assert: Should get exactly num_documents × chunks_per_doc embeddings
        total_expected = num_documents * chunks_per_doc
        assert len(retrieved_embeddings) == total_expected, \
            f"Expected {total_expected} embeddings, got {len(retrieved_embeddings)}"
        
        # Verify each embedding matches expected
        for retrieved in retrieved_embeddings:
            # Find matching expected embedding
            matching = [
                exp for exp in expected_embeddings
                if exp["document_id"] == retrieved.document_id
                and exp["chunk_index"] == retrieved.chunk_index
            ]
            
            assert len(matching) == 1, \
                f"Expected to find 1 matching embedding for doc={retrieved.document_id}, " \
                f"chunk={retrieved.chunk_index}, found {len(matching)}"
            
            expected = matching[0]
            
            # Verify properties
            assert retrieved.tenant_id == business.id
            assert retrieved.chunk_text == expected["chunk_text"]
            assert len(retrieved.embedding) == 1536
            
            # Verify vector values
            for i, (exp_val, retr_val) in enumerate(
                zip(expected["embedding"], retrieved.embedding)
            ):
                assert abs(exp_val - retr_val) < 1e-6, \
                    f"Embedding mismatch at index {i} for {expected['chunk_text']}"

    @pytest.mark.asyncio
    @given(
        chunk_text=chunk_text_strategy(),
        embedding=embedding_vector_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=25,
    )
    async def test_embedding_metadata_round_trip(
        self,
        db_session: AsyncSession,
        chunk_text: str,
        embedding: List[float],
    ):
        """
        Property test: Embedding metadata persists correctly through round-trip.
        
        For any chunk with metadata, storing and retrieving should preserve
        the metadata exactly (no loss or corruption).
        
        Validates Requirement 5.1: Knowledge_Base stores chunked text with
        complete metadata.
        """
        # Create business and document
        business = Business(name="Metadata Test Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        document = KnowledgeDocument(
            tenant_id=business.id,
            title="Metadata Test Doc",
            content="Content",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Create metadata with various types
        original_metadata = {
            "source": "test_document.pdf",
            "page": 42,
            "section": "Introduction",
            "confidence": 0.95,
            "tags": ["important", "reviewed"],
        }
        
        # Store embedding with metadata
        vector_embedding = VectorEmbedding(
            tenant_id=business.id,
            document_id=document.id,
            chunk_text=chunk_text,
            chunk_index=0,
            embedding=embedding,
            metadata=original_metadata,
        )
        db_session.add(vector_embedding)
        await db_session.commit()
        
        # Retrieve embedding
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.id == vector_embedding.id)
        )
        retrieved = result.scalar_one()
        
        # Assert: Metadata should match exactly
        assert retrieved.metadata == original_metadata, \
            f"Metadata mismatch: expected {original_metadata}, got {retrieved.metadata}"
        
        # Verify specific fields
        assert retrieved.metadata["source"] == "test_document.pdf"
        assert retrieved.metadata["page"] == 42
        assert retrieved.metadata["section"] == "Introduction"
        assert retrieved.metadata["confidence"] == 0.95
        assert retrieved.metadata["tags"] == ["important", "reviewed"]

    @pytest.mark.asyncio
    @given(
        chunk_text=chunk_text_strategy(),
        embedding=embedding_vector_strategy(),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=20,
    )
    async def test_embedding_with_null_metadata_round_trip(
        self,
        db_session: AsyncSession,
        chunk_text: str,
        embedding: List[float],
    ):
        """
        Property test: Embeddings with null metadata persist correctly.
        
        Embeddings without metadata should store and retrieve with metadata=None
        (not empty dict or other default).
        
        Validates Requirement 5.1: Knowledge_Base handles optional metadata correctly.
        """
        # Create business and document
        business = Business(name="Null Metadata Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        document = KnowledgeDocument(
            tenant_id=business.id,
            title="No Metadata Doc",
            content="Content",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Store embedding with null metadata
        vector_embedding = VectorEmbedding(
            tenant_id=business.id,
            document_id=document.id,
            chunk_text=chunk_text,
            chunk_index=0,
            embedding=embedding,
            metadata=None,
        )
        db_session.add(vector_embedding)
        await db_session.commit()
        
        # Retrieve embedding
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.id == vector_embedding.id)
        )
        retrieved = result.scalar_one()
        
        # Assert: Metadata should be None, not empty dict
        assert retrieved.metadata is None, \
            f"Expected metadata=None, got {retrieved.metadata}"

    @pytest.mark.asyncio
    @given(
        embedding_values=st.lists(
            st.floats(min_value=-1.0, max_value=1.0, allow_nan=False, allow_infinity=False),
            min_size=1536,
            max_size=1536,
        ),
    )
    @settings(
        suppress_health_check=[HealthCheck.function_scoped_fixture],
        deadline=None,
        max_examples=25,
    )
    async def test_embedding_precision_preserved(
        self,
        db_session: AsyncSession,
        embedding_values: List[float],
    ):
        """
        Property test: Floating point precision is preserved in embeddings.
        
        For any embedding vector, the stored values should maintain sufficient
        precision (within 1e-6 tolerance) to preserve semantic meaning.
        
        Validates Requirement 5.2: Embeddings maintain precision required
        for accurate similarity search.
        """
        # Create business and document
        business = Business(name="Precision Test Business", ai_configuration={})
        db_session.add(business)
        await db_session.flush()
        
        document = KnowledgeDocument(
            tenant_id=business.id,
            title="Precision Test Doc",
            content="Content",
            processing_status="completed",
        )
        db_session.add(document)
        await db_session.flush()
        
        # Store embedding
        vector_embedding = VectorEmbedding(
            tenant_id=business.id,
            document_id=document.id,
            chunk_text="Precision test chunk",
            chunk_index=0,
            embedding=embedding_values,
        )
        db_session.add(vector_embedding)
        await db_session.commit()
        
        # Retrieve embedding
        result = await db_session.execute(
            select(VectorEmbedding).where(VectorEmbedding.id == vector_embedding.id)
        )
        retrieved = result.scalar_one()
        
        # Assert: Each value should be preserved within tolerance
        for i, (original, retrieved_val) in enumerate(
            zip(embedding_values, retrieved.embedding)
        ):
            precision_error = abs(original - retrieved_val)
            assert precision_error < 1e-6, \
                f"Precision loss at index {i}: original={original}, " \
                f"retrieved={retrieved_val}, error={precision_error}"


# Note: These tests validate the complete embedding storage and retrieval pipeline,
# ensuring that:
# 1. Embeddings are stored correctly in the vector_embeddings table with pgvector
# 2. All embedding dimensions are preserved (1536 for text-embedding-3-small)
# 3. Floating point precision is maintained within acceptable tolerance (1e-6)
# 4. Tenant isolation is maintained during storage and retrieval
# 5. Metadata (optional) is correctly preserved
# 6. Multiple documents and chunks can be stored and retrieved accurately
#
# This ensures the Knowledge_Base meets Requirements 5.1, 5.2, and 20.6 for
# reliable document chunking, embedding generation, and round-trip consistency.

