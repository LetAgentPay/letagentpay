"""Tests for push notification service."""

import asyncio
import time
from unittest.mock import MagicMock, patch

import pytest

from app.services.push import is_allowed_push_endpoint, send_push_to_account


class TestSendPushToAccount:
    @patch("app.services.push.settings")
    async def test_no_subscriptions(self, mock_settings, db, account):
        mock_settings.vapid_private_key = "test-key"
        result = await send_push_to_account(db, account.id, "Title", "Body")
        assert result == 0

    @patch("app.services.push.settings")
    async def test_no_vapid_key(self, mock_settings, db, account):
        mock_settings.vapid_private_key = ""
        result = await send_push_to_account(db, account.id, "Title", "Body")
        assert result == 0

    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_successful_delivery(self, mock_webpush, mock_settings, db, account):
        mock_settings.vapid_private_key = "test-key"
        mock_settings.vapid_contact_email = "test@example.com"

        from app.models import PushSubscription

        sub = PushSubscription(
            account_id=account.id,
            endpoint="https://fcm.googleapis.com/sub/1",
            p256dh="test-p256dh",
            auth="test-auth",
        )
        db.add(sub)
        await db.commit()

        result = await send_push_to_account(db, account.id, "Title", "Body")
        assert result == 1
        mock_webpush.assert_called_once()

    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_expired_subscription_removed(
        self, mock_webpush, mock_settings, db, account
    ):
        from pywebpush import WebPushException

        mock_settings.vapid_private_key = "test-key"
        mock_settings.vapid_contact_email = "test@example.com"

        response_mock = MagicMock()
        response_mock.status_code = 410
        mock_webpush.side_effect = WebPushException("Gone", response=response_mock)

        from app.models import PushSubscription

        sub = PushSubscription(
            account_id=account.id,
            endpoint="https://fcm.googleapis.com/sub/expired",
            p256dh="test-p256dh",
            auth="test-auth",
        )
        db.add(sub)
        await db.commit()

        result = await send_push_to_account(db, account.id, "Title", "Body")
        assert result == 0

        from sqlalchemy import select

        check = await db.execute(
            select(PushSubscription).where(
                PushSubscription.endpoint == "https://fcm.googleapis.com/sub/expired"
            )
        )
        assert check.scalar_one_or_none() is None


def _add_sub(db, account_id, endpoint):
    from app.models import PushSubscription

    db.add(
        PushSubscription(account_id=account_id, endpoint=endpoint, p256dh="p", auth="a")
    )


class TestIsAllowedPushEndpoint:
    @pytest.mark.parametrize(
        "url",
        [
            "https://fcm.googleapis.com/fcm/send/x",
            "https://updates.push.services.mozilla.com/wpush/v2/x",
            "https://web.push.apple.com/x",
            "https://wns2-par02p.notify.windows.com/w/x",
            "https://FCM.googleapis.com/x",
        ],
    )
    def test_allowed(self, url):
        assert is_allowed_push_endpoint(url)

    @pytest.mark.parametrize(
        "url",
        [
            "http://fcm.googleapis.com/x",
            "https://redis:6379/",
            "https://169.254.169.254/",
            "https://fcm.googleapis.com.evil.com/x",
            "https://fcm.googleapis.com@evil.com/x",
            "https://fcm.googleapis.com:8443/x",
            "",
            "https://evil.com\\@fcm.googleapis.com/x",
            "https://user@fcm.googleapis.com/x",
            "https://fcm.googleapis.com /x",
            "https://fcm.googleapis.com/x\n",
        ],
    )
    def test_denied(self, url):
        assert not is_allowed_push_endpoint(url)


class TestSendPushSafety:
    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_skips_disallowed_endpoint(
        self, mock_webpush, mock_settings, db, account
    ):
        mock_settings.vapid_private_key = "test-key"
        _add_sub(db, account.id, "https://evil.example/x")
        await db.commit()

        assert await send_push_to_account(db, account.id, "T", "B") == 0
        mock_webpush.assert_not_called()

    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_webpush_has_timeout(self, mock_webpush, mock_settings, db, account):
        mock_settings.vapid_private_key = "test-key"
        mock_settings.vapid_contact_email = "test@example.com"
        _add_sub(db, account.id, "https://fcm.googleapis.com/fcm/send/t")
        await db.commit()

        await send_push_to_account(db, account.id, "T", "B")
        assert mock_webpush.call_args.kwargs["timeout"] == 10

    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_webpush_does_not_block_event_loop(
        self, mock_webpush, mock_settings, db, account
    ):
        mock_settings.vapid_private_key = "test-key"
        mock_settings.vapid_contact_email = "test@example.com"
        mock_webpush.side_effect = lambda **kwargs: time.sleep(0.3)
        _add_sub(db, account.id, "https://fcm.googleapis.com/fcm/send/slow")
        await db.commit()

        events: list[str] = []

        async def push():
            await send_push_to_account(db, account.id, "T", "B")
            events.append("push")

        async def other():
            await asyncio.sleep(0.05)
            events.append("other")

        await asyncio.gather(push(), other())
        assert events == ["other", "push"]

    @patch("app.services.push.settings")
    @patch("app.services.push.webpush")
    async def test_timeout_is_not_raised(
        self, mock_webpush, mock_settings, db, account
    ):
        from requests import Timeout

        mock_settings.vapid_private_key = "test-key"
        mock_settings.vapid_contact_email = "test@example.com"
        mock_webpush.side_effect = Timeout("read timed out")
        _add_sub(db, account.id, "https://fcm.googleapis.com/fcm/send/t")
        await db.commit()

        assert await send_push_to_account(db, account.id, "T", "B") == 0
