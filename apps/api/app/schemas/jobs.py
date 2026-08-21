"""Pydantic schemas for background job status endpoints"""

from datetime import datetime
from typing import Any, Optional

from pydantic import BaseModel


class JobStatus(BaseModel):
    """Schema for a single background job status response.

    Fields reflect the information available from the ARQ job store in Redis.
    When the job is not tracked by ARQ (e.g. it ran via the asyncio fallback
    or the result TTL has expired) the status is ``not_found`` and most
    optional fields will be ``None``.

    Requirements: 19.5, 19.6
    """

    job_id: str
    status: str  # "queued" | "in_progress" | "complete" | "failed" | "not_found"
    function: Optional[str] = None
    enqueue_time: Optional[datetime] = None
    start_time: Optional[datetime] = None
    finish_time: Optional[datetime] = None
    result: Optional[Any] = None
    error: Optional[str] = None


class JobListResponse(BaseModel):
    """Schema for a collection of job status responses.

    Used when returning multiple job statuses in a single response.
    """

    jobs: list[JobStatus]
    total: int
