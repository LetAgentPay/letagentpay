import asyncio
import logging
from datetime import timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import joinedload

from app.database import async_session
from app.models import (
    Agent,
    NotificationLog,
    PurchaseRequest,
    VerificationToken,
)
from app.redis import get_redis
from app.services.request_actions import expire_purchase_request
from app.utils import utcnow

logger = logging.getLogger(__name__)

EXPIRY_CHECK_INTERVAL = 60  # seconds
MAX_BACKOFF = 300  # 5 minutes
NOTIFICATION_LOG_RETENTION_DAYS = 30
_log_cleanup_counter = 0


async def expire_pending_requests_loop() -> None:
    """Background task that marks expired pending requests."""
    global _log_cleanup_counter
    backoff = EXPIRY_CHECK_INTERVAL
    while True:
        try:
            await _expire_batch()
            await _cleanup_expired_tokens()
            # Run notification log cleanup once per day (~1440 iterations at 60s)
            _log_cleanup_counter += 1
            if _log_cleanup_counter >= 1440:
                _log_cleanup_counter = 0
                await _cleanup_notification_log()
            backoff = EXPIRY_CHECK_INTERVAL  # reset on success
        except Exception:
            logger.exception("Error in expiry task")
            backoff = min(backoff * 2, MAX_BACKOFF)
        await asyncio.sleep(backoff)


async def _expire_batch() -> int:
    """Expire all pending requests past their expires_at and release holds."""
    async with async_session() as db:
        result = await db.execute(
            select(PurchaseRequest)
            .options(joinedload(PurchaseRequest.agent).joinedload(Agent.account))
            .where(
                PurchaseRequest.status == "pending",
                PurchaseRequest.expires_at < utcnow(),
            )
        )
        redis = get_redis()
        count = 0
        # Each expiry is its own conditional UPDATE: a request approved,
        # rejected or expired concurrently is skipped, its hold not released.
        for req in result.unique().scalars().all():
            if await expire_purchase_request(db, redis, req):
                count += 1
        if count:
            logger.info("Expired %d pending requests, released holds", count)
        return count


async def _cleanup_expired_tokens() -> int:
    """Remove expired verification tokens. Returns count."""
    async with async_session() as db:
        now = utcnow()
        result = await db.execute(
            delete(VerificationToken).where(VerificationToken.expires_at < now)
        )
        count = result.rowcount  # type: ignore[attr-defined]
        if count:
            await db.commit()
            logger.info("Cleaned up %d expired verification tokens", count)
        return count


async def _cleanup_notification_log() -> int:
    """Remove notification log entries older than retention period. Returns count."""
    async with async_session() as db:
        cutoff = utcnow() - timedelta(days=NOTIFICATION_LOG_RETENTION_DAYS)
        result = await db.execute(
            delete(NotificationLog).where(NotificationLog.created_at < cutoff)
        )
        count = result.rowcount  # type: ignore[attr-defined]
        if count:
            await db.commit()
            logger.info("Cleaned up %d old notification log entries", count)
        return count
