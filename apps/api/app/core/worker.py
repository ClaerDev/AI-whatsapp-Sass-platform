"""
ARQ worker settings and Redis pool factory.

This module is the single source of truth for:
- Creating an ARQ Redis connection pool (used by the API to enqueue jobs)
- Defining WorkerSettings consumed by the ARQ worker process

Requirements: 19.1, 19.2, 19.3, 19.4
"""

import logging
from typing import Any

from arq import create_pool
from arq.connections import ArqRedis, RedisSettings
from arq.cron import cron

from app.core.config import settings
from app.services.knowledge_base.background_jobs import process_document_embeddings_job
from app.services.jobs.appointment_reminder import send_appointment_reminders_job
from app.services.jobs.conversation_archival import archive_idle_conversations_job

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Redis pool factory
# ---------------------------------------------------------------------------


async def get_redis_pool() -> ArqRedis:
    """
    Create and return an ARQ Redis connection pool.

    Called during application startup (lifespan) and stored on
    ``app.state.redis_pool`` for use by API route handlers that need to
    enqueue background jobs.

    Returns:
        ArqRedis: An open ARQ Redis pool ready for ``enqueue_job`` calls.
    """
    redis_settings = RedisSettings.from_dsn(settings.REDIS_URL)
    pool: ArqRedis = await create_pool(redis_settings)
    logger.info("ARQ Redis pool created", extra={"redis_url": settings.REDIS_URL})
    return pool


# ---------------------------------------------------------------------------
# Worker lifecycle hooks
# ---------------------------------------------------------------------------


async def on_startup(ctx: dict[str, Any]) -> None:
    """
    Worker startup hook — initialise shared resources.

    ARQ passes a mutable ``ctx`` dict to every job function.  Resources
    placed here (e.g. a database session factory) are available to all
    jobs without recreating them on every invocation.

    Requirements: 19.3
    """
    from app.db.session import AsyncSessionLocal  # local import avoids circular deps

    ctx["session_factory"] = AsyncSessionLocal
    logger.info("ARQ worker started — database session factory registered")


async def on_shutdown(ctx: dict[str, Any]) -> None:
    """
    Worker shutdown hook — release shared resources.

    Called once when the worker process receives a termination signal.
    Closes the database engine pool cleanly so no connections are leaked.

    Requirements: 19.3
    """
    from app.db.session import close_db  # local import avoids circular deps

    try:
        await close_db()
        logger.info("ARQ worker shutdown — database connection pool closed")
    except Exception as exc:
        logger.warning("Error closing database pool during worker shutdown: %s", exc)


# ---------------------------------------------------------------------------
# WorkerSettings
# ---------------------------------------------------------------------------


class WorkerSettings:
    """
    ARQ worker configuration.

    The ARQ worker process is started by pointing ``arq`` at this class::

        arq app.core.worker.WorkerSettings

    Or programmatically via ``worker_main.py``.

    Attributes:
        functions:   Job functions that the worker will execute.  Populated
                     incrementally by task 28.2; the list starts empty so
                     the worker can be booted before all jobs are defined.
        redis_settings: Connection details read from ``settings.REDIS_URL``.
        queue_name:  ARQ queue name — must match the name used when calling
                     ``redis_pool.enqueue_job()``.
        max_jobs:    Maximum number of jobs to run concurrently per worker
                     process.  Keep low to avoid overwhelming downstream
                     services (OpenAI, DB) during spikes.
        on_startup:  Coroutine run once when the worker process starts.
        on_shutdown: Coroutine run once when the worker process stops.
        job_timeout: Seconds before a running job is considered hung and
                     cancelled.  Long enough for a full embedding run on a
                     large document.
        keep_result: Seconds to retain job results in Redis for status
                     queries.  Task 28.3 will expose these via the API.
        max_tries:   Maximum number of times ARQ will attempt a job before
                     marking it as permanently failed (maps to
                     ``settings.JOB_MAX_RETRIES``).
        retry_jobs:  Allow ARQ to re-queue failed jobs automatically.
    """

    # All registered ARQ job functions.
    # - process_document_embeddings_job: generates vector embeddings for knowledge documents
    # - send_appointment_reminders_job: sends WhatsApp reminders for upcoming appointments
    # - archive_idle_conversations_job: archives conversations that have exceeded the idle timeout
    functions: list = [
        process_document_embeddings_job,
        send_appointment_reminders_job,
        archive_idle_conversations_job,
    ]

    # Cron jobs — scheduled tasks that ARQ runs automatically.
    # send_appointment_reminders_job: runs at 8am, 12pm, and 4pm daily so
    #   reminders go out ahead of same-day and next-day appointments.
    # archive_idle_conversations_job: runs at 2am daily during low-traffic hours.
    cron_jobs = [
        cron(send_appointment_reminders_job, hour={8, 12, 16}, minute=0),
        cron(archive_idle_conversations_job, hour=2, minute=0),
    ]

    redis_settings: RedisSettings = RedisSettings.from_dsn(settings.REDIS_URL)

    # Queue name used by both the worker and the API when enqueueing jobs.
    queue_name: str = "arq:default"

    # Run at most 10 concurrent jobs per worker process.
    max_jobs: int = 10

    on_startup = staticmethod(on_startup)
    on_shutdown = staticmethod(on_shutdown)

    # 10-minute hard timeout per job — covers large document embedding runs.
    job_timeout: int = 600

    # Keep job results for 1 hour so status endpoints can query them.
    keep_result: int = 3600

    # Honour the configured retry limit.
    max_tries: int = settings.JOB_MAX_RETRIES

    # Enable ARQ's built-in retry mechanism for failed jobs.
    retry_jobs: bool = True
