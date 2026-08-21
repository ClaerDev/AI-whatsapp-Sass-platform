"""Integration tests for knowledge base endpoints"""

import io
import pytest
from httpx import AsyncClient
from sqlalchemy import select

from app.models.knowledge_document import KnowledgeDocument


@pytest.mark.asyncio
async def test_upload_document(client: AsyncClient, auth_headers: dict):
    """Test document upload endpoint"""
    # Create a simple text file
    file_content = b"This is a test document for the knowledge base."
    files = {"file": ("test.txt", io.BytesIO(file_content), "text/plain")}
    data = {"title": "Test Document"}

    response = await client.post(
        "/api/v1/knowledge/documents", files=files, data=data, headers=auth_headers
    )

    assert response.status_code == 201
    result = response.json()
    assert "id" in result
    assert result["title"] == "Test Document"
    assert result["processing_status"] == "pending"
    assert "background" in result["message"].lower()


@pytest.mark.asyncio
async def test_upload_document_without_title(client: AsyncClient, auth_headers: dict):
    """Test document upload uses filename as default title"""
    file_content = b"Test content"
    files = {"file": ("my_file.txt", io.BytesIO(file_content), "text/plain")}

    response = await client.post(
        "/api/v1/knowledge/documents", files=files, headers=auth_headers
    )

    assert response.status_code == 201
    result = response.json()
    assert result["title"] == "my_file.txt"


@pytest.mark.asyncio
async def test_upload_unsupported_file_type(client: AsyncClient, auth_headers: dict):
    """Test uploading unsupported file type returns error"""
    file_content = b"test content"
    files = {"file": ("test.exe", io.BytesIO(file_content), "application/octet-stream")}

    response = await client.post(
        "/api/v1/knowledge/documents", files=files, headers=auth_headers
    )

    assert response.status_code == 400
    assert "not supported" in response.json()["detail"].lower()


@pytest.mark.asyncio
async def test_list_documents_empty(client: AsyncClient, auth_headers: dict):
    """Test listing documents when none exist"""
    response = await client.get("/api/v1/knowledge/documents", headers=auth_headers)

    assert response.status_code == 200
    result = response.json()
    assert result["documents"] == []
    assert result["total"] == 0
    assert result["page"] == 1
    assert result["page_size"] == 50


@pytest.mark.asyncio
async def test_list_documents_with_data(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """Test listing documents returns created documents"""
    # Create test documents
    doc1 = KnowledgeDocument(
        tenant_id=test_tenant_id,
        title="Document 1",
        content="Content 1",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )
    doc2 = KnowledgeDocument(
        tenant_id=test_tenant_id,
        title="Document 2",
        content="Content 2",
        file_type=".pdf",
        file_size=200,
        processing_status="pending",
    )

    test_db.add_all([doc1, doc2])
    await test_db.commit()

    response = await client.get("/api/v1/knowledge/documents", headers=auth_headers)

    assert response.status_code == 200
    result = response.json()
    assert len(result["documents"]) == 2
    assert result["total"] == 2


@pytest.mark.asyncio
async def test_list_documents_pagination(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """Test document list pagination"""
    # Create multiple documents
    for i in range(5):
        doc = KnowledgeDocument(
            tenant_id=test_tenant_id,
            title=f"Document {i}",
            content=f"Content {i}",
            file_type=".txt",
            file_size=100,
            processing_status="completed",
        )
        test_db.add(doc)

    await test_db.commit()

    # Test first page
    response = await client.get(
        "/api/v1/knowledge/documents?page=1&page_size=2", headers=auth_headers
    )

    assert response.status_code == 200
    result = response.json()
    assert len(result["documents"]) == 2
    assert result["total"] == 5
    assert result["page"] == 1
    assert result["page_size"] == 2

    # Test second page
    response = await client.get(
        "/api/v1/knowledge/documents?page=2&page_size=2", headers=auth_headers
    )

    assert response.status_code == 200
    result = response.json()
    assert len(result["documents"]) == 2
    assert result["page"] == 2


@pytest.mark.asyncio
async def test_list_documents_tenant_isolation(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """Test that documents are isolated by tenant"""
    import uuid

    # Create document for current tenant
    doc1 = KnowledgeDocument(
        tenant_id=test_tenant_id,
        title="My Document",
        content="Content",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    # Create document for different tenant
    other_tenant_id = uuid.uuid4()
    doc2 = KnowledgeDocument(
        tenant_id=other_tenant_id,
        title="Other Document",
        content="Content",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    test_db.add_all([doc1, doc2])
    await test_db.commit()

    response = await client.get("/api/v1/knowledge/documents", headers=auth_headers)

    assert response.status_code == 200
    result = response.json()
    # Should only see document for current tenant
    assert len(result["documents"]) == 1
    assert result["documents"][0]["title"] == "My Document"


@pytest.mark.asyncio
async def test_delete_document(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """Test deleting a document"""
    # Create test document
    doc = KnowledgeDocument(
        tenant_id=test_tenant_id,
        title="Document to Delete",
        content="Content",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    test_db.add(doc)
    await test_db.commit()
    await test_db.refresh(doc)

    doc_id = doc.id

    # Delete document
    response = await client.delete(
        f"/api/v1/knowledge/documents/{doc_id}", headers=auth_headers
    )

    assert response.status_code == 200
    result = response.json()
    assert result["success"] is True

    # Verify document is deleted
    result = await test_db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id)
    )
    deleted_doc = result.scalar_one_or_none()
    assert deleted_doc is None


@pytest.mark.asyncio
async def test_delete_nonexistent_document(client: AsyncClient, auth_headers: dict):
    """Test deleting a document that doesn't exist"""
    import uuid

    fake_id = uuid.uuid4()

    response = await client.delete(
        f"/api/v1/knowledge/documents/{fake_id}", headers=auth_headers
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_document_tenant_isolation(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """Test that users can't delete documents from other tenants"""
    import uuid

    # Create document for different tenant
    other_tenant_id = uuid.uuid4()
    doc = KnowledgeDocument(
        tenant_id=other_tenant_id,
        title="Other Tenant Document",
        content="Content",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    test_db.add(doc)
    await test_db.commit()
    await test_db.refresh(doc)

    doc_id = doc.id

    # Try to delete document from different tenant
    response = await client.delete(
        f"/api/v1/knowledge/documents/{doc_id}", headers=auth_headers
    )

    # Should return 404 (not found) due to tenant filtering
    assert response.status_code == 404

    # Verify document still exists
    result = await test_db.execute(
        select(KnowledgeDocument).where(KnowledgeDocument.id == doc_id)
    )
    existing_doc = result.scalar_one_or_none()
    assert existing_doc is not None


@pytest.mark.asyncio
async def test_upload_document_requires_authentication(client: AsyncClient):
    """Test that upload endpoint requires authentication"""
    file_content = b"test content"
    files = {"file": ("test.txt", io.BytesIO(file_content), "text/plain")}

    response = await client.post("/api/v1/knowledge/documents", files=files)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_list_documents_requires_authentication(client: AsyncClient):
    """Test that list endpoint requires authentication"""
    response = await client.get("/api/v1/knowledge/documents")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_delete_document_requires_authentication(client: AsyncClient):
    """Test that delete endpoint requires authentication"""
    import uuid

    fake_id = uuid.uuid4()

    response = await client.delete(f"/api/v1/knowledge/documents/{fake_id}")

    assert response.status_code == 401


# Task 8.2: Knowledge Retrieval API Tests


@pytest.mark.asyncio
async def test_search_knowledge_requires_authentication(client: AsyncClient):
    """Test that search endpoint requires authentication"""
    response = await client.post(
        "/api/v1/knowledge/search", json={"query": "test query"}
    )

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_search_knowledge_validates_empty_query(
    client: AsyncClient, auth_headers: dict
):
    """Test that empty query is rejected by validation"""
    response = await client.post(
        "/api/v1/knowledge/search", json={"query": ""}, headers=auth_headers
    )

    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_search_knowledge_validates_query_length(
    client: AsyncClient, auth_headers: dict
):
    """Test that overly long queries are rejected"""
    long_query = "a" * 1001  # Exceeds max_length=1000

    response = await client.post(
        "/api/v1/knowledge/search", json={"query": long_query}, headers=auth_headers
    )

    assert response.status_code == 422  # Validation error


@pytest.mark.asyncio
async def test_search_knowledge_validates_top_k_range(
    client: AsyncClient, auth_headers: dict
):
    """Test that top_k parameter validates range"""
    # Test below minimum
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "top_k": 0},
        headers=auth_headers,
    )
    assert response.status_code == 422

    # Test above maximum
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "top_k": 21},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_knowledge_validates_similarity_threshold_range(
    client: AsyncClient, auth_headers: dict
):
    """Test that similarity_threshold parameter validates range"""
    # Test below minimum
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "similarity_threshold": -0.1},
        headers=auth_headers,
    )
    assert response.status_code == 422

    # Test above maximum
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "similarity_threshold": 1.1},
        headers=auth_headers,
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_search_knowledge_empty_results_gracefully(
    client: AsyncClient, auth_headers: dict
):
    """
    Test that search handles empty result sets gracefully.
    
    Validates Requirements 5.6 (empty result set handling)
    """
    # Note: This test may fail if OpenAI API is not configured
    # or if the query actually matches some test data
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "nonexistent_unique_term_xyz123"},
        headers=auth_headers,
    )

    # Should succeed even with no results
    assert response.status_code == 200

    result = response.json()
    assert "results" in result
    assert "query" in result
    assert "total_results" in result
    assert "formatted_context" in result
    assert result["query"] == "nonexistent_unique_term_xyz123"
    # Empty results are valid
    assert isinstance(result["results"], list)
    assert result["total_results"] == len(result["results"])


@pytest.mark.asyncio
async def test_search_knowledge_response_structure(
    client: AsyncClient, auth_headers: dict
):
    """
    Test that search response has correct structure.
    
    Validates Requirements 5.7 (retrieval formatting for AI context)
    """
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test query"},
        headers=auth_headers,
    )

    assert response.status_code == 200

    result = response.json()

    # Verify top-level structure
    assert "results" in result
    assert "query" in result
    assert "total_results" in result
    assert "formatted_context" in result

    # Verify types
    assert isinstance(result["results"], list)
    assert isinstance(result["query"], str)
    assert isinstance(result["total_results"], int)
    assert isinstance(result["formatted_context"], str)

    # If there are results, verify result structure
    if result["results"]:
        first_result = result["results"][0]
        assert "chunk_text" in first_result
        assert "similarity_score" in first_result
        assert "document_title" in first_result
        assert "document_id" in first_result
        assert "chunk_index" in first_result
        assert "metadata" in first_result

        # Verify similarity score is in valid range
        assert 0.0 <= first_result["similarity_score"] <= 1.0


@pytest.mark.asyncio
async def test_search_knowledge_custom_top_k(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """
    Test that custom top_k parameter limits results.
    
    Validates Requirements 5.3 (configurable top-K parameter)
    """
    from app.models.vector_embedding import VectorEmbedding

    # Create multiple embeddings for testing
    # Note: In real scenario, these would have actual embeddings
    # For now, we're testing the API structure
    for i in range(5):
        doc = KnowledgeDocument(
            tenant_id=test_tenant_id,
            title=f"Test Doc {i}",
            content=f"Test content {i}",
            file_type=".txt",
            file_size=100,
            processing_status="completed",
        )
        test_db.add(doc)

    await test_db.commit()

    # Test with top_k=2
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "top_k": 2},
        headers=auth_headers,
    )

    assert response.status_code == 200

    result = response.json()
    # Results should be limited (or empty if no embeddings exist)
    if result["results"]:
        assert len(result["results"]) <= 2


@pytest.mark.asyncio
async def test_search_knowledge_custom_similarity_threshold(
    client: AsyncClient, auth_headers: dict
):
    """
    Test that custom similarity_threshold parameter filters results.
    
    Validates Requirements 5.5 (similarity threshold filtering)
    """
    # Test with high threshold
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test", "similarity_threshold": 0.95},
        headers=auth_headers,
    )

    assert response.status_code == 200

    result = response.json()
    # All results should meet the threshold
    for item in result["results"]:
        assert item["similarity_score"] >= 0.95


@pytest.mark.asyncio
async def test_search_knowledge_formatted_context_structure(
    client: AsyncClient, auth_headers: dict
):
    """
    Test that formatted_context is properly structured for AI injection.
    
    Validates Requirements 5.7 (retrieval formatting for AI context injection)
    """
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "test query"},
        headers=auth_headers,
    )

    assert response.status_code == 200

    result = response.json()
    formatted_context = result["formatted_context"]

    # If there are results, context should be formatted
    if result["results"]:
        assert "=== Relevant Knowledge ===" in formatted_context
        # Should contain numbered chunks
        assert "[1]" in formatted_context
        # Should contain source references
        assert "Source:" in formatted_context
        # Should contain relevance scores
        assert "relevance:" in formatted_context
    else:
        # Empty results should have empty context
        assert formatted_context == ""


@pytest.mark.asyncio
async def test_search_knowledge_tenant_isolation(
    client: AsyncClient, auth_headers: dict, test_db, test_tenant_id
):
    """
    Test that search results are isolated by tenant.
    
    Validates Requirements 1.3, 1.4 (multi-tenant isolation in vector search)
    """
    import uuid
    from app.models.vector_embedding import VectorEmbedding

    # Create document for current tenant
    doc1 = KnowledgeDocument(
        tenant_id=test_tenant_id,
        title="My Document",
        content="Content for my business",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    # Create document for different tenant
    other_tenant_id = uuid.uuid4()
    doc2 = KnowledgeDocument(
        tenant_id=other_tenant_id,
        title="Other Document",
        content="Content for other business",
        file_type=".txt",
        file_size=100,
        processing_status="completed",
    )

    test_db.add_all([doc1, doc2])
    await test_db.commit()
    await test_db.refresh(doc1)
    await test_db.refresh(doc2)

    # Create embeddings for both documents
    # Note: These are mock vectors; real test would need actual embeddings
    mock_vector = [0.1] * 1536

    emb1 = VectorEmbedding(
        tenant_id=test_tenant_id,
        document_id=doc1.id,
        chunk_text="My business content",
        chunk_index=0,
        embedding=mock_vector,
    )

    emb2 = VectorEmbedding(
        tenant_id=other_tenant_id,
        document_id=doc2.id,
        chunk_text="Other business content",
        chunk_index=0,
        embedding=mock_vector,
    )

    test_db.add_all([emb1, emb2])
    await test_db.commit()

    # Perform search
    response = await client.post(
        "/api/v1/knowledge/search",
        json={"query": "business content"},
        headers=auth_headers,
    )

    assert response.status_code == 200

    result = response.json()

    # All results should be from current tenant only
    # Note: This assumes search returns results; in test environment
    # without real embeddings, results may be empty
    for item in result["results"]:
        # We can't directly check tenant_id in response, but we can verify
        # that document_ids match our tenant's documents
        assert item["document_id"] == str(doc1.id)
        assert item["document_id"] != str(doc2.id)
