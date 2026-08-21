"""
Conversation archival background job.

Archives conversations that have been idle beyond the configured timeout.
Only ``active`` conversations are archived — conversations waiting for a human
or already resolved are intentionally left untouched.

Uses ARQ for job execution and supports exponential backoff on failure.

Requirements: 12.6, 19.2, 19.4
"""

import logging
from datetime import datetime, timezone, timedelta
from typing import Any

from arq import Retry
from sqlalchemy import and_, or_, select, update

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.conversation import Conversation

logger = logging.getLogger(__name__)

# Maximum number of conversations to archive in a single database transaction.
_BATCH_SIZE = 100


async def archive_idle_conversations_job(ctx: dict[str, Any]) -> dict[str, Any]:
    """
    ARQ job: archive conversations that have exceeded the idle timeout.

    Requirement 12.6: "When a Conversation exceeds a configurable idle timeout,
    THE Platform SHALL mark it as archived."

    A conversation is considered idle when:
    - Its ``status`` is ``active`` (not ``waiting_for_human`` or ``resolved``), AND
    - Either ``last_message_at < (now - CONVERSATION_IDLE_TIMEOUT_HOURS)``
      OR ``last_message_at`` is NULL and
      ``created_at < (now - CONVERSATION_IDLE_TIMEOUT_HOURS)``.

    Idle conversations are processed in batches of ``_BATCH_SIZE`` (100) to
    avoid large transactions and to keep memory usage predictable.

    Exponential backoff: on unexpected failure the job raises
    ``arq.jobs.Retry`` with a delay of
    ``JOB_RETRY_DELAY_SECONDS * 2^(attempt-1)`` so ARQ will re-queue it.

    Args:
        ctx: ARQ worker context.  May contain ``session_factory`` set by the
             worker's ``on_startup`` hook; falls back to ``AsyncSessionLocal``.

    Returns:
        Summary dict with ``archived_count`` and ``status``.

    Requirements: 12.6, 19.2, 19.4
    """
    logger.info("Starting conversation archival job")

    session_factory = ctx.get("session_factory", AsyncSessionLocal)
    archived_count = 0

    try:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        idle_cutoff = now - timedelta(hours=settings.CONVERSATION_IDLE_TIMEOUT_HOURS)

        # Process in batches to avoid large transactions
        while True:
            async with session_factory() as db:
                # Fetch a batch of idle active conversations
                result = await db.execute(
                    select(Conversation.id)
                    .where(
                        and_(
                            Conversation.status == "active",
                            Conversation.archived_at.is_(None),
                            or_(
                                # Has messages but last one was before the cutoff
                                and_(
                                    Conversation.last_message_at.is_not(None),
                                    Conversation.last_message_at < idle_cutoff,
                                ),
                                # Never had a message and was created before the cutoff
                                and_(
                                    Conversation.last_message_at.is_(None),
                                    Conversation.created_at < idle_cutoff,
                                ),
                            ),
                        )
                    )
                    .limit(_BATCH_SIZE)
                )
                batch_ids = [row[0] for row in result.all()]

                if not batch_ids:
                    # No more conversations to archive
                    break

                # Bulk-update the batch
                await db.execute(
                    update(Conversation)
                    .where(Conversation.id.in_(batch_ids))
                    .values(
                        status="archived",
                        archived_at=now,
                    )
                )
                await db.commit()

                archived_count += len(batch_ids)
                logger.info(
                    "Archived batch of %d conversation(s) (total so far: %d)",
                    len(batch_ids),
                    archived_count,
                )

                # If the batch was smaller than the limit we've exhausted the queue
                if len(batch_ids) < _BATCH_SIZE:
                    break

        logger.info(
            "Conversation archival job completed: archived=%d", archived_count
        )
        return {"archived_count": archived_count, "status": "completed"}

    except Exception as exc:
        attempt = ctx.get("job_try", 1)
        delay = settings.JOB_RETRY_DELAY_SECONDS * (2 ** (attempt - 1))
        logger.error(
            "Conversation archival job failed (attempt %d), retrying in %ds: %s",
            attempt,
            delay,
            exc,
        )
        raise Retry(defer=delay)

