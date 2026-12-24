import asyncio
import json
import logging
import re

from pywebpush import WebPushException, webpush
from requests import RequestException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from urllib3.exceptions import LocationParseError
from urllib3.util import parse_url

from app.config import settings
from app.models import PushSubscription

logger = logging.getLogger(__name__)

# pywebpush does not pass `response=` to WebPushException,
# so e.response is always None.  Parse status from the message instead.
_STATUS_RE = re.compile(r"Push failed:\s*(\d{3})\s")

# Browser push services. A closed list on purpose: an IP-based check would not
# survive DNS rebinding, and any other host turns webpush into an SSRF.
_PUSH_HOST_SUFFIXES = (
    ".push.services.mozilla.com",
    ".push.apple.com",
    ".notify.windows.com",
)


def is_allowed_push_endpoint(url: str) -> bool:
    # Parse the way requests/urllib3 will connect: urlsplit disagrees on input
    # like "https://evil.com\@fcm.googleapis.com/". Odd characters are
    # rejected outright so the two parsers have nothing to disagree about.
    if not url or any(c == "\\" or c.isspace() or ord(c) < 32 for c in url):
        return False
    try:
        parts = parse_url(url)
    except LocationParseError:
        return False
    host = (parts.host or "").lower()
    return (
        parts.scheme == "https"
        and parts.auth is None
        and parts.port in (None, 443)
        and (host == "fcm.googleapis.com" or host.endswith(_PUSH_HOST_SUFFIXES))
    )


async def send_push_to_account(
    db: AsyncSession,
    account_id: str,
    title: str,
    body: str,
    data: dict | None = None,
) -> int:
    """Send Web Push notification to all subscriptions of an account.

    Returns number of successfully delivered notifications.
    """
    result = await db.execute(
        select(PushSubscription).where(PushSubscription.account_id == account_id)
    )
    subscriptions = result.scalars().all()

    if not subscriptions or not settings.vapid_private_key:
        logger.warning(
            "Push skipped for account %s: subs=%d, vapid_key=%s",
            account_id,
            len(subscriptions) if subscriptions else 0,
            bool(settings.vapid_private_key),
        )
        return 0

    payload = json.dumps({"title": title, "body": body, "data": data or {}})
    delivered = 0

    for sub in subscriptions:
        if not is_allowed_push_endpoint(sub.endpoint):
            logger.warning(
                "Push skipped for subscription %s: endpoint not allowed", sub.id
            )
            continue
        subscription_info = {
            "endpoint": sub.endpoint,
            "keys": {"p256dh": sub.p256dh, "auth": sub.auth},
        }
        try:
            # webpush is blocking and waits forever without a timeout
            await asyncio.to_thread(
                webpush,
                subscription_info=subscription_info,
                data=payload,
                vapid_private_key=settings.vapid_private_key,
                vapid_claims={
                    "sub": f"mailto:{settings.vapid_contact_email}",
                },
                timeout=10,
            )
            delivered += 1
        except WebPushException as e:
            status = None
            if e.response and hasattr(e.response, "status_code"):
                status = e.response.status_code
            else:
                m = _STATUS_RE.search(str(e))
                if m:
                    status = int(m.group(1))

            if status in (404, 410):
                await db.delete(sub)
                await db.commit()
                logger.info("Removed expired push subscription %s", sub.id)
            else:
                logger.warning("Push failed for subscription %s: %s", sub.id, e)
        except RequestException as e:  # timeout, connection refused
            logger.warning("Push failed for subscription %s: %s", sub.id, e)

    return delivered
