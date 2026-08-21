"""Knowledge base API endpoints.

All endpoints require a valid JWT Bearer token.
The `tenant_id` from the token scopes all document operations to the authenticated business.

Requirements: 5.1–5.7, 19.1–19.4
"""

import logging
from uuid import UUID
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, UploadFile, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, get_current_tenant_id
from app.schemas.knowledge import (
    DocumentDeleteResponse,
    DocumentUploadResponse,
    KnowledgeDocumentListResponse,
    KnowledgeDocumentResponse,
    KnowledgeSearchRequest,
    KnowledgeSearchResponse,
    SearchResultItem,
)
from app.schemas.errors import ErrorResponse
from app.services.knowledge_base import (
    DocumentProcessor,
    DocumentProcessorError,
    DocumentService,
    schedule_embedding_generation,
    RetrieverService,
    EmbeddingGenerationError,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/knowledge", tags=["knowledge"])


@router.post(
    "/documents",
    response_model=DocumentUploadResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Upload a knowledge base document",
    description=(
        "Upload a text or PDF document to the business's knowledge base.\n\n"
        "**Supported formats:** `.txt` (plain text), `.pdf`\n\n"
        "The document is stored immediately and an **asynchronous background job** is queued "
        "to chunk the text and generate OpenAI embeddings. The response returns immediately "
        "with `processing_status: pending`.\n\n"
        "Poll `GET /jobs/document/{document_id}` to track embedding progress. "
        "Once `processing_status` is `completed`, the document is available for RAG search."
    ),
    responses={
        201: {
            "description": "Document uploaded, embedding job queued",
            "content": {
                "application/json": {
                    "example": {
                        "id": "doc00000-e89b-12d3-a456-426614174000",
                        "title": "Service Menu 2024",
                        "processing_status": "pending",
                        "message": "Document uploaded successfully. Embeddings are being generated in the background.",
                    }
                }
            },
        },
        400: {"model": ErrorResponse, "description": "Unsupported file type or empty filename"},
        401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
        500: {"model": ErrorResponse, "description": "Upload processing failed"},
    },
)
async def upload_document(
    file: UploadFile = File(..., description="Document file to upload (.txt or .pdf)"),
    title: Annotated[str | None, Form(description="Optional display title (defaults to filename)")] = None,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Upload a knowledge base document.

    **Requirements: 19.1, 19.2**
    """
    if not file.filename:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Filename is required",
        )

    processor = DocumentProcessor()

    try:
        document = await processor.process_document(
            db=db,
            tenant_id=tenant_id,
            file=file.file,
            filename=file.filename,
            title=title,
        )

        schedule_embedding_generation(document.id)

        logger.info(
            "Document uploaded: id=%s, tenant_id=%s, title=%s",
            document.id, tenant_id, document.title,
        )

        return DocumentUploadResponse(
            id=document.id,
            title=document.title,
            processing_status=document.processing_status,
            message="Document uploaded successfully. Embeddings are being generated in the background.",
        )

    except DocumentProcessorError as e:
        logger.warning("Document upload failed: %s", e)
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(e),
        )
    except Exception as e:
        logger.error("Unexpected error during document upload: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to upload document",
        )


@router.get(
    "/documents",
    response_model=KnowledgeDocumentListResponse,
    summary="List knowledge base documents",
    description=(
        "Return a paginated list of documents in the business's knowledge base, "
        "ordered by upload date (newest first).\n\n"
        "**Processing status values:**\n"
        "- `pending` — waiting for embedding job to start\n"
        "- `processing` — embedding generation in progress\n"
        "- `completed` — ready for RAG search\n"
        "- `failed` — embedding generation failed (see job status endpoint)"
    ),
    responses={
        200: {
            "description": "Paginated document list",
            "content": {
                "application/json": {
                    "example": {
                        "documents": [
                            {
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
                        ],
                        "total": 5,
                        "page": 1,
                        "page_size": 50,
                    }
                }
            },
        },
        401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
    },
)
async def list_documents(
    page: int = Query(1, ge=1, description="Page number (1-indexed)"),
    page_size: int = Query(50, ge=1, le=100, description="Number of documents per page"),
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    List knowledge base documents.

    **Requirements: 19.1**
    """
    service = DocumentService(db)

    try:
        documents, total = await service.list_documents(
            tenant_id=tenant_id,
            page=page,
            page_size=page_size,
        )

        return KnowledgeDocumentListResponse(
            documents=[
                KnowledgeDocumentResponse.model_validate(doc) for doc in documents
            ],
            total=total,
            page=page,
            page_size=page_size,
        )

    except Exception as e:
        logger.error("Failed to list documents: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to retrieve documents",
        )


@router.delete(
    "/documents/{document_id}",
    response_model=DocumentDeleteResponse,
    summary="Delete a knowledge base document",
    description=(
        "Permanently delete a document and all of its associated embeddings (cascade delete).\n\n"
        "Only the owning business (matching `tenant_id`) can delete the document."
    ),
    responses={
        200: {
            "description": "Document deleted",
            "content": {
                "application/json": {
                    "example": {"success": True, "message": "Document deleted successfully"}
                }
            },
        },
        401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
        404: {"model": ErrorResponse, "description": "Document not found"},
    },
)
async def delete_document(
    document_id: UUID,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Delete a knowledge base document and all associated embeddings.

    **Requirements: 19.1**
    """
    service = DocumentService(db)

    try:
        deleted = await service.delete_document(
            document_id=document_id,
            tenant_id=tenant_id,
        )

        if not deleted:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Document not found",
            )

        logger.info("Document deleted: id=%s, tenant_id=%s", document_id, tenant_id)

        return DocumentDeleteResponse(
            success=True,
            message="Document deleted successfully",
        )

    except HTTPException:
        raise
    except Exception as e:
        logger.error("Failed to delete document: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to delete document",
        )


@router.post(
    "/search",
    response_model=KnowledgeSearchResponse,
    summary="Search knowledge base",
    description=(
        "Perform a **RAG (Retrieval-Augmented Generation)** search over the business's "
        "knowledge base using pgvector cosine similarity.\n\n"
        "**Use cases:**\n"
        "- Test what knowledge the AI will retrieve for a given customer question\n"
        "- Validate uploaded documents are searchable\n"
        "- Debug AI responses that don't match expectations\n\n"
        "Returns ranked chunks with similarity scores. An empty result set means no "
        "document chunks exceeded the configured similarity threshold.\n\n"
        "The `formatted_context` field is the exact string injected into the AI prompt."
    ),
    responses={
        200: {
            "description": "Ranked search results with formatted context",
            "content": {
                "application/json": {
                    "example": {
                        "query": "What teeth whitening options do you offer?",
                        "total_results": 2,
                        "results": [
                            {
                                "document_id": "doc00000-e89b-12d3-a456-426614174000",
                                "document_title": "Service Menu 2024",
                                "chunk_text": "Teeth whitening services: in-office Zoom whitening ($299), take-home kit ($149).",
                                "similarity_score": 0.92,
                                "chunk_index": 3,
                            }
                        ],
                        "formatted_context": "From 'Service Menu 2024':\nTeeth whitening services...",
                    }
                }
            },
        },
        401: {"model": ErrorResponse, "description": "Missing or invalid Bearer token"},
        500: {"model": ErrorResponse, "description": "Embedding generation or search failed"},
    },
)
async def search_knowledge(
    request: KnowledgeSearchRequest,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
):
    """
    Search the knowledge base using vector similarity (RAG retrieval).

    Always scoped to the authenticated tenant's documents.

    **Requirements: 5.3, 5.4, 5.5, 5.6, 5.7**
    """
    retriever = RetrieverService()

    try:
        results = await retriever.retrieve(
            db=db,
            tenant_id=tenant_id,
            query=request.query,
            top_k=request.top_k,
            similarity_threshold=request.similarity_threshold,
        )

        formatted_context = await retriever.format_context_for_ai(results)

        result_items = [
            SearchResultItem(**result.to_dict()) for result in results
        ]

        logger.info(
            "Knowledge search: tenant_id=%s, query_len=%d, results=%d",
            tenant_id, len(request.query), len(results),
        )

        return KnowledgeSearchResponse(
            results=result_items,
            query=request.query,
            total_results=len(results),
            formatted_context=formatted_context,
        )

    except EmbeddingGenerationError as e:
        logger.error("Failed to generate query embedding: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to process search query. Please try again.",
        )
    except Exception as e:
        logger.error("Unexpected error during knowledge search: %s", e)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to perform knowledge search",
        )
