"""Pydantic schemas for knowledge base endpoints.

Requirements: 5.1–5.7, 19.1–19.4
"""

from datetime import datetime
from typing import Optional
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class KnowledgeDocumentResponse(BaseModel):
    """Schema for a knowledge base document in list or detail responses.

    The `processing_status` field tracks the asynchronous embedding pipeline:
    - `pending` — queued, not yet started
    - `processing` — embedding generation in progress
    - `completed` — ready for RAG search
    - `failed` — embedding generation failed
    """

    id: UUID = Field(..., description="Document UUID")
    tenant_id: UUID = Field(..., description="Owning business (tenant) UUID")
    title: str = Field(..., description="Document display title")
    file_type: Optional[str] = Field(None, description="File type: 'txt' or 'pdf'")
    file_size: Optional[int] = Field(None, description="File size in bytes")
    chunk_count: int = Field(0, description="Number of text chunks generated from the document")
    processing_status: str = Field(
        ...,
        description="Embedding pipeline status: pending | processing | completed | failed",
    )
    created_at: datetime = Field(..., description="Upload timestamp")
    updated_at: datetime = Field(..., description="Last status update timestamp")

    model_config = ConfigDict(
        from_attributes=True,
        json_schema_extra={
            "example": {
                "id": "doc00000-e89b-12d3-a456-426614174000",
                "tenant_id": "223e4567-e89b-12d3-a456-426614174001",
                "title": "Service Menu 2024",
                "file_type": "pdf",
                "file_size": 245120,
                "chunk_count": 12,
                "processing_status": "completed",
                "created_at": "2024-06-01T09:00:00Z",
                "updated_at": "2024-06-01T09:01:30Z",
            }
        },
    )


class KnowledgeDocumentListResponse(BaseModel):
    """Paginated list of knowledge base documents."""

    documents: list[KnowledgeDocumentResponse] = Field(..., description="Document list")
    total: int = Field(..., description="Total document count for this tenant")
    page: int = Field(..., description="Current page number (1-indexed)")
    page_size: int = Field(..., description="Documents per page")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"documents": [], "total": 5, "page": 1, "page_size": 50}
        }
    )


class DocumentUploadResponse(BaseModel):
    """Response returned immediately after a document upload."""

    id: UUID = Field(..., description="Document UUID (use this to poll job status)")
    title: str = Field(..., description="Assigned document title")
    processing_status: str = Field(..., description="Initial status, always 'pending'")
    message: str = Field(..., description="Human-readable status message")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "id": "doc00000-e89b-12d3-a456-426614174000",
                "title": "Service Menu 2024",
                "processing_status": "pending",
                "message": "Document uploaded successfully. Embeddings are being generated in the background.",
            }
        }
    )


class DocumentDeleteResponse(BaseModel):
    """Response for a successful document deletion."""

    success: bool = Field(..., description="Always true on success")
    message: str = Field(..., description="Confirmation message")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {"success": True, "message": "Document deleted successfully"}
        }
    )


class KnowledgeSearchRequest(BaseModel):
    """Request body for vector similarity search over the knowledge base."""

    query: str = Field(
        ...,
        min_length=1,
        max_length=1000,
        description="Natural language search query",
        examples=["What teeth whitening options do you offer?"],
    )
    top_k: Optional[int] = Field(
        None,
        ge=1,
        le=20,
        description="Maximum results to return (default: system VECTOR_TOP_K setting)",
    )
    similarity_threshold: Optional[float] = Field(
        None,
        ge=0.0,
        le=1.0,
        description="Minimum cosine similarity score (0–1, default: system VECTOR_SIMILARITY_THRESHOLD)",
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "What teeth whitening options do you offer?",
                "top_k": 5,
                "similarity_threshold": 0.7,
            }
        }
    )


class SearchResultItem(BaseModel):
    """A single ranked result from the knowledge base vector search."""

    chunk_text: str = Field(..., description="Text content of the matching chunk")
    similarity_score: float = Field(
        ..., description="Cosine similarity score (0–1, higher is better)"
    )
    document_title: str = Field(..., description="Title of the source document")
    document_id: str = Field(..., description="UUID of the source document")
    chunk_index: int = Field(..., description="Zero-based index of this chunk within its document")
    metadata: dict = Field(default_factory=dict, description="Additional chunk metadata")

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "chunk_text": "Teeth whitening services: in-office Zoom whitening ($299), take-home kit ($149).",
                "similarity_score": 0.92,
                "document_title": "Service Menu 2024",
                "document_id": "doc00000-e89b-12d3-a456-426614174000",
                "chunk_index": 3,
                "metadata": {},
            }
        }
    )


class KnowledgeSearchResponse(BaseModel):
    """Response for a knowledge base search, including ranked chunks and formatted context."""

    results: list[SearchResultItem] = Field(
        ..., description="Ranked list of matching chunks (most similar first)"
    )
    query: str = Field(..., description="The original search query")
    total_results: int = Field(..., description="Number of results returned")
    formatted_context: str = Field(
        ...,
        description=(
            "Pre-formatted context string suitable for injection into an AI system prompt. "
            "Empty string when no results are found."
        ),
    )

    model_config = ConfigDict(
        json_schema_extra={
            "example": {
                "query": "What teeth whitening options do you offer?",
                "total_results": 1,
                "results": [
                    {
                        "chunk_text": "Teeth whitening services: in-office Zoom whitening ($299), take-home kit ($149).",
                        "similarity_score": 0.92,
                        "document_title": "Service Menu 2024",
                        "document_id": "doc00000-e89b-12d3-a456-426614174000",
                        "chunk_index": 3,
                        "metadata": {},
                    }
                ],
                "formatted_context": "From 'Service Menu 2024':\nTeeth whitening services: in-office Zoom whitening ($299), take-home kit ($149).",
            }
        }
    )

