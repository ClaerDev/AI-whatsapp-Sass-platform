"""
Background job processing for knowledge base operations.

This module provides:
- ``process_document_embeddings_job`` — ARQ job function that generates and
  stores embeddings for an uploaded document.
- ``schedule_embedding_generation`` — helper called by the API to enqueue
  the job via ARQ (with a graceful asyncio fallback if Redis is unavailable).

ARQ job functions always receive a ``ctx`` dict as their first positional
argument.  The ``ctx`` dict is populated by the worker's ``on_startup`` hook
(see ``app.core.worker``) and may contain shared resources such as a database
session factory.

Requirements: 19.1, 19.3
"""

import asyncio
import logging
import uuid
from typing import Any

from app.db.session import AsyncSessionLocal
from app.services.knowledge_base.document_processor import DocumentProcessor
from app.services.knowledge_base.document_service import DocumentService
from app.services.knowledge_base.embedder import EmbedderService, EmbeddingGenerationError

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# ARQ job function
# ---------------------------------------------------------------------------


async def process_document_embeddings_job(
    ctx: dict[str, Any],
    document_id: uuid.UUID,
) -> dict[str, Any]:
    """
    ARQ job: generate and store embeddings for a knowledge document.

    This function is executed by the ARQ worker process.  It is also the
    function that was previously called directly via ``asyncio.create_task``
    in the old stub — the logic is unchanged, only the signature has been
    updated to include the ``ctx`` argument required by ARQ.

    The job:
    1. Loads the document from the database.
    2. Chunks the document text using ``DocumentProcessor``.
    3. Generates embeddings via ``EmbedderService``.
    4. Stores embeddings in the vector store.
    5. Updates the document's ``processing_status`` to ``completed`` or
       ``failed``.

    Args:
        ctx:         ARQ worker context dict.  May contain a
                     ``session_factory`` key populated by the worker's
                     ``on_startup`` hook; falls back to ``AsyncSessionLocal``
                     if not present.
        document_id: UUID of the ``KnowledgeDocument`` to process.

    Returns:
        A summary dict with ``document_id``, ``chunk_count``, and ``status``
        so the result can be stored in Redis and later queried (task 28.3).
    """
    logger.info("Starting embedding generation for document %s", document_id)

    # Use the session factory from the worker context when available so that
    # tests and the worker share the same configuration path.
    session_factory = ctx.get("session_factory", AsyncSessionLocal)

    async with session_factory() as db:
        try:
            doc_service = DocumentService(db)
            doc_processor = DocumentProcessor()

            # Mark document as processing
            document = await doc_service.update_document_status(
                document_id=document_id, status="processing"
            )

            if not document:
                logger.error("Document %s not found — aborting job", document_id)
                return {"document_id": str(document_id), "status": "not_found"}

            # Chunk the document text
            chunks = await doc_processor.chunk_document(document)

            if not chunks:
                logger.warning("No chunks generated for document %s", document_id)
                await doc_service.update_document_status(
                    document_id=document_id, status="completed", chunk_count=0
                )
                return {
                    "document_id": str(document_id),
                    "chunk_count": 0,
                    "status": "completed",
                }

            # Generate and store embeddings
            try:
                embedder = EmbedderService()
                embeddings = await embedder.generate_embeddings_for_document(
                    db=db, document=document, chunks=chunks
                )
                logger.info(
                    "Generated %d embeddings for document %s",
                    len(embeddings),
                    document_id,
                )
            except EmbeddingGenerationError as exc:
                logger.error(
                    "Embedding generation failed for document %s: %s", document_id, exc
                )
                await doc_service.update_document_status(
                    document_id=document_id, status="failed"
                )
                # Re-raise so ARQ can apply its retry / failure logic
                raise

            # Mark document as completed
            await doc_service.update_document_status(
                document_id=document_id,
                status="completed",
                chunk_count=len(chunks),
            )

            logger.info("Embedding generation completed for document %s", document_id)
            return {
                "document_id": str(document_id),
                "chunk_count": len(chunks),
                "status": "completed",
            }

        except EmbeddingGenerationError:
            # Already handled above — re-raise for ARQ
            raise

        except Exception as exc:
            logger.error(
                "Unexpected error processing embeddings for document %s: %s",
                document_id,
                exc,
            )
            # Best-effort status update using a fresh session so we don't
            # depend on the potentially broken session above.
            try:
                async with session_factory() as recovery_db:
                    recovery_service = DocumentService(recovery_db)
                    await recovery_service.update_document_status(
                        document_id=document_id, status="failed"
                    )
            except Exception as update_exc:
                logger.error(
                    "Failed to mark document %s as failed: %s", document_id, update_exc
                )
            raise


# ---------------------------------------------------------------------------
# Scheduling helper
# ---------------------------------------------------------------------------


async def schedule_embedding_generation(
    document_id: uuid.UUID,
    redis_pool=None,  # arq.connections.ArqRedis | None
) -> None:
    """
    Enqueue an embedding generation job via ARQ.

    Preferred path: uses the ARQ Redis pool to enqueue
    ``process_document_embeddings_job`` so the job is executed by the worker
    process (durable, retryable, observable).

    Fallback path: if ``redis_pool`` is ``None`` or enqueueing fails, the
    job is scheduled as an in-process ``asyncio`` task.  This maintains
    backward compatibility during local development without Redis and gives a
    safety net if the pool is temporarily unavailable.

    Args:
        document_id: UUID of the document whose embeddings need generating.
        redis_pool:  An open ``ArqRedis`` pool obtained from
                     ``app.core.worker.get_redis_pool()``.  Pass
                     ``request.app.state.redis_pool`` from an API route.
                     If ``None``, the asyncio fallback is used immediately.
    """
    if redis_pool is not None:
        try:
            job = await redis_pool.enqueue_job(
                "process_document_embeddings_job",
                document_id,
            )
            logger.info(
                "Queued embedding job via ARQ for document %s (job_id=%s)",
                document_id,
                job.job_id if job else "unknown",
            )
            return
        except Exception as exc:
            logger.warning(
                "Failed to enqueue ARQ job for document %s: %s — falling back to "
                "asyncio.create_task",
                document_id,
                exc,
            )

    # Asyncio fallback — runs in the same process as the API server.
    # Suitable for development/testing; not recommended for production because
    # the job is lost if the process restarts before it completes.
    logger.warning(
        "Using asyncio.create_task fallback for document %s embedding — "
        "Redis pool unavailable",
        document_id,
    )
    try:
        asyncio.create_task(
            process_document_embeddings_job(ctx={}, document_id=document_id)
        )
        logger.info("Fallback asyncio task created for document %s", document_id)
    except Exception as exc:
        logger.error(
            "Failed to create asyncio fallback task for document %s: %s",
            document_id,
            exc,
        )
