"""
Appointment reminder background job.

Queries upcoming appointments and sends WhatsApp reminder messages to customers
within the configured reminder window (default: 24 hours before the appointment).

Uses ARQ for job execution and supports exponential backoff on failure.

Requirements: 19.2, 19.4
"""

import logging
import uuid
from datetime import datetime, timezone, timedelta, timezone
from typing import Any

from arq import Retry
from sqlalchemy import and_, select

from app.core.config import settings
from app.db.session import AsyncSessionLocal
from app.models.appointment import Appointment
from app.services.whatsapp.client import WhatsAppAPIError, WhatsAppClient

logger = logging.getLogger(__name__)


def _build_reminder_message(appointment: Appointment) -> str:
    """
    Build a WhatsApp reminder message for an appointment.

    Args:
        appointment: The appointment to build the reminder for.

    Returns:
        Formatted reminder message string.
    """
    start_local = appointment.start_time.strftime("%A, %B %d at %I:%M %p")
    service_line = f" for {appointment.service_type}" if appointment.service_type else ""
    return (
        f"Hi {appointment.customer_name}, this is a reminder that you have an appointment"
        f"{service_line} scheduled for {start_local}. "
        "If you need to reschedule or cancel, please contact us."
    )


async def send_appointment_reminders_job(ctx: dict[str, Any]) -> dict[str, Any]:
    """
    ARQ job: send WhatsApp reminders for upcoming appointments.

    Runs on a cron schedule (e.g., 8am, 12pm, 4pm).  For each execution it:

    1. Queries all appointments with ``status IN ('pending', 'confirmed')`` whose
       ``start_time`` falls within the next ``APPOINTMENT_REMINDER_HOURS_BEFORE``
       hours (exclusive of the past — only future appointments are targeted).
    2. For each appointment sends a WhatsApp text message to
       ``appointment.customer_phone`` via ``WhatsAppClient``.
    3. Tracks per-appointment success / failure and aggregates totals.

    Deduplication note: the Appointment model does not have a ``reminder_sent``
    flag, so this job is idempotent only within a single run window.  If the
    same appointment falls inside the reminder window across two consecutive
    cron executions, it will receive a second message.  This is acceptable at
    the current product stage — a ``reminder_sent_at`` column can be added in a
    future migration to enforce exactly-once delivery.

    Exponential backoff: on unexpected failure the job raises ``arq.jobs.Retry``
    with a delay of ``JOB_RETRY_DELAY_SECONDS * 2^(attempt-1)`` so that ARQ will
    re-queue it with increasing back-off.

    Args:
        ctx: ARQ worker context.  May contain ``session_factory`` set by the
             worker's ``on_startup`` hook; falls back to ``AsyncSessionLocal``.

    Returns:
        Summary dict with ``reminders_sent``, ``errors``, and ``status``.

    Requirements: 19.2, 19.4
    """
    logger.info("Starting appointment reminders job")

    session_factory = ctx.get("session_factory", AsyncSessionLocal)
    reminders_sent = 0
    errors = 0

    try:
        now = datetime.now(timezone.utc).replace(tzinfo=None)
        reminder_cutoff = now + timedelta(hours=settings.APPOINTMENT_REMINDER_HOURS_BEFORE)

        async with session_factory() as db:
            # Query upcoming appointments in the reminder window
            result = await db.execute(
                select(Appointment).where(
                    and_(
                        Appointment.status.in_(["pending", "confirmed"]),
                        Appointment.start_time > now,
                        Appointment.start_time <= reminder_cutoff,
                    )
                )
            )
            appointments = list(result.scalars().all())

        logger.info(
            "Found %d appointment(s) in the reminder window (%s → %s)",
            len(appointments),
            now.isoformat(),
            reminder_cutoff.isoformat(),
        )

        # Send a WhatsApp reminder for each appointment in its own session
        # so that a single failure does not roll back the entire batch.
        for appointment in appointments:
            try:
                message_text = _build_reminder_message(appointment)

                async with session_factory() as db:
                    async with WhatsAppClient() as wa_client:
                        await wa_client.send_text_message(
                            db=db,
                            tenant_id=appointment.tenant_id,
                            to_phone_number=appointment.customer_phone,
                            text=message_text,
                        )

                reminders_sent += 1
                logger.info(
                    "Sent reminder for appointment %s to %s (tenant=%s)",
                    appointment.id,
                    appointment.customer_phone,
                    appointment.tenant_id,
                )

            except WhatsAppAPIError as exc:
                errors += 1
                logger.error(
                    "WhatsApp error sending reminder for appointment %s "
                    "(tenant=%s, phone=%s): %s",
                    appointment.id,
                    appointment.tenant_id,
                    appointment.customer_phone,
                    exc,
                )
            except Exception as exc:  # noqa: BLE001
                errors += 1
                logger.error(
                    "Unexpected error sending reminder for appointment %s: %s",
                    appointment.id,
                    exc,
                )

        logger.info(
            "Appointment reminders job completed: sent=%d, errors=%d",
            reminders_sent,
            errors,
        )
        return {"reminders_sent": reminders_sent, "errors": errors, "status": "completed"}

    except Exception as exc:
        attempt = ctx.get("job_try", 1)
        delay = settings.JOB_RETRY_DELAY_SECONDS * (2 ** (attempt - 1))
        logger.error(
            "Appointment reminders job failed (attempt %d), retrying in %ds: %s",
            attempt,
            delay,
            exc,
        )
        raise Retry(defer=delay)

