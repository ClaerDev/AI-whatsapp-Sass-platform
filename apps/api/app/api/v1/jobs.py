"""Background job status API endpoints.

Exposes job status information sourced from the ARQ Redis store so that
clients can poll the progress of long-running background jobs (e.g. document
embedding generation).

Requirements: 19.5, 19.6
"""

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_current_tenant_id, get_db
from app.schemas.jobs import JobStatus

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/jobs", tags=["jobs"])


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


async def _get_job_status_from_redis(redis_pool, job_id: str) -> JobStatus:
    """
    Query ARQ Redis for the status of a job by its job ID.

    Maps ARQ's internal status values to the platform's canonical set:
    ``queued``, ``in_progress``, ``complete``, ``failed``, ``not_found``.

    Args:
        redis_pool: An open ``ArqRedis`` connection pool (may be ``None``).
        job_id:     The ARQ job ID string.

    Returns:
        ``JobStatus`` populated from Redis.  Returns ``not_found`` status
        when the pool is unavailable, the job does not exist, or the result
        TTL has expired.
    """
    if redis_pool is None:
        return JobStatus(job_id=job_id, status="not_found")

    try:
        from arq.jobs import Job

        job = Job(job_id, redis_pool)
        info = await job.info()

        if info is None:
            return JobStatus(job_id=job_id, status="not_found")

        # Normalise ARQ's internal status enum to our string set.
        # ARQ statuses: deferred, queued, in_progress, complete, not_found
        raw_status = info.status.value if hasattr(info.status, "value") else str(info.status)
        status_map: dict[str, str] = {
            "deferred": "queued",
            "queued": "queued",
            "in_progress": "in_progress",
            "complete": "complete",
            "not_found": "not_found",
        }
        mapped_status = status_map.get(raw_status, "queued")

        # Attempt a non-blocking result fetch for completed/failed jobs so we
        # can surface error details.
        result_value = None
        error_detail = None
        if mapped_status in ("complete", "failed"):
            try:
                result_value = await job.result(timeout=0.1, poll_delay=0.05)
            except Exception as result_exc:
                error_detail = str(result_exc)

        return JobStatus(
            job_id=job_id,
            status=mapped_status,
            function=info.function,
            enqueue_time=info.enqueue_time,
            start_time=getattr(info, "start_time", None),
            finish_time=getattr(info, "finish_time", None),
            result=result_value if isinstance(result_value, dict) else None,
            error=error_detail,
        )

    except Exception as exc:
        logger.warning(
            "Failed to retrieve job info from Redis for job_id=%s: %s", job_id, exc
        )
        return JobStatus(job_id=job_id, status="not_found")


def _db_status_to_job_status(processing_status: str) -> str:
    """Map a KnowledgeDocument processing_status to a job status string."""
    mapping: dict[str, str] = {
        "pending": "queued",
        "processing": "in_progress",
        "completed": "complete",
        "failed": "failed",
    }
    return mapping.get(processing_status, "not_found")


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------


@router.get(
    "/document/{document_id}",
    response_model=JobStatus,
    summary="Get embedding job status for a knowledge document",
)
async def get_document_job_status(
    document_id: UUID,
    request: Request,
    tenant_id: UUID = Depends(get_current_tenant_id),
    db: AsyncSession = Depends(get_db),
) -> JobStatus:
    """
    Retrieve the embedding job status for a specific knowledge document.

    First queries the database for the document's ``processing_status``
    (authoritative source of truth, tenant-isolated).  Then performs a
    best-effort ARQ Redis lookup using the document ID as the job ID key
    to enrich the response with timing information if available.

    If the document does not exist or belongs to a different tenant, returns
    404.  If Redis is unavailable, the response is based solely on the DB
    ``processing_status`` field.

    **Requirements: 19.5, 19.6**

    Args:
        document_id: UUID of the ``KnowledgeDocument``.
        request:     FastAPI request (used to access ``app.state.redis_pool``).
        tenant_id:   Authenticated tenant ID — enforces data isolation.
        db:          Database session.

    Returns:
        ``JobStatus`` reflecting the document's current processing state.
    """
    from app.services.knowledge_base.document_service import DocumentService

    service = DocumentService(db)
    document = await service.get_document_by_id(
        document_id=document_id, tenant_id=tenant_id
    )

    if document is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Document not found",
        )

    db_mapped_status = _db_status_to_job_status(document.processing_status)

    # Use the document UUID string as a best-effort ARQ job ID.
    # ARQ uses the job_id provided at enqueue time (which defaults to a
    # UUID-based string).  We attempt the lookup but fall back gracefully.
    job_id_str = str(document_id)
    redis_pool = getattr(request.app.state, "redis_pool", None)
    redis_status = await _get_job_status_from_redis(redis_pool, job_id_str)

    # Prefer DB status as the authoritative state; enrich with Redis timing
    # if the Redis entry exists and agrees on completion.
    if redis_status.status != "not_found":
        enriched = JobStatus(
            job_id=job_id_str,
            status=db_mapped_status,
            function=redis_status.function,
            enqueue_time=redis_status.enqueue_time,
            start_time=redis_status.start_time,
            finish_time=redis_status.finish_time,
            result=redis_status.result,
            error=redis_status.error,
        )
    else:
        enriched = JobStatus(job_id=job_id_str, status=db_mapped_status)

    # Requirement 19.5: log permanent failures for admin notification.
    if enriched.status == "failed":
        logger.error(
            "Permanent embedding job failure detected: document_id=%s, tenant_id=%s",
            document_id,
            tenant_id,
        )

    return enriched


@router.get(
    "/{job_id}",
    response_model=JobStatus,
    summary="Get job status by ARQ job ID",
)
async def get_job_status(
    job_id: str,
    request: Request,
    tenant_id: UUID = Depends(get_current_tenant_id),
) -> JobStatus:
    """
    Retrieve the current status of a background job by its ARQ job ID.

    The ARQ job ID is the string returned by ``redis_pool.enqueue_job()``.
    Job results are retained in Redis for up to 1 hour (``keep_result=3600``
    on ``WorkerSettings``); after that the status will be ``not_found``.

    When a job is permanently failed, the failure is logged at ERROR level
    so that admin alerting pipelines can capture it.

    This route is defined **after** ``/document/{document_id}`` so that
    FastAPI matches the more specific path first.

    **Requirements: 19.5, 19.6**

    Args:
        job_id:    ARQ job ID string.
        request:   FastAPI request (used to access ``app.state.redis_pool``).
        tenant_id: Authenticated tenant ID extracted from JWT (enforces auth).

    Returns:
        ``JobStatus`` with current job state and timing information.
    """
    redis_pool = getattr(request.app.state, "redis_pool", None)

    if redis_pool is None:
        # Redis is not available — return a best-effort not_found rather than 503
        # so UI polling degrades gracefully.
        logger.warning("Redis pool unavailable — returning not_found for job_id=%s", job_id)
        return JobStatus(job_id=job_id, status="not_found")

    job_status = await _get_job_status_from_redis(redis_pool, job_id)

    # Requirement 19.5: log permanent failures for admin notification.
    if job_status.status == "failed":
        logger.error(
            "Permanent job failure detected: job_id=%s, function=%s",
            job_id,
            job_status.function,
        )

    return job_status
