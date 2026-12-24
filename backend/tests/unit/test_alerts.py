"""Tests for Telegram monitoring alerts (health, auth, unhandled exceptions)."""

import time
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import settings
from app.main import _check_health_alerts
from tests.conftest import make_jwt


def _mock_healthy_session():
    """Create a mock async_session that simulates successful DB connection."""
    mock_db = AsyncMock()
    mock_db.execute = AsyncMock()
    mock_ctx = AsyncMock()
    mock_ctx.__aenter__ = AsyncMock(return_value=mock_db)
    mock_ctx.__aexit__ = AsyncMock(return_value=False)
    mock_factory = MagicMock(return_value=mock_ctx)
    return mock_factory


def _mock_failing_session():
    """Create a mock async_session that simulates DB connection failure."""
    mock_ctx = AsyncMock()
    mock_ctx.__aenter__ = AsyncMock(side_effect=ConnectionError("connection refused"))
    mock_ctx.__aexit__ = AsyncMock(return_value=False)
    mock_factory = MagicMock(return_value=mock_ctx)
    return mock_factory


class TestHealthEndpoint:
    """Test that /health endpoint correctly detects service status."""

    async def test_healthy_returns_ok(self, client):
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_healthy_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"
        mock_check.assert_called_once()
        assert mock_check.call_args[0][0]["postgres"] == "ok"

    async def test_postgres_failure_returns_503(self, client):
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_failing_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 503
        assert resp.json()["checks"]["postgres"].startswith("error:")
        mock_check.assert_called_once()
        assert mock_check.call_args[0][0]["postgres"].startswith("error:")

    async def test_redis_failure_returns_503(self, client, mock_redis):
        mock_redis.ping = AsyncMock(side_effect=ConnectionError("refused"))
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_healthy_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 503
        assert resp.json()["checks"]["redis"].startswith("error:")

    async def test_both_down_returns_503(self, client, mock_redis):
        mock_redis.ping = AsyncMock(side_effect=ConnectionError("down"))
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_failing_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 503
        checks = mock_check.call_args[0][0]
        assert checks["postgres"].startswith("error:")
        assert checks["redis"].startswith("error:")

    async def test_redis_memory_warning_alerts_but_stays_healthy(
        self, client, mock_redis
    ):
        mock_redis.info = AsyncMock(
            return_value={"used_memory": 120 * 2**20, "maxmemory": 128 * 2**20}
        )
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_healthy_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 200
        assert "used 120 of 128 MB" in mock_check.call_args[0][0]["redis_memory"]

    async def test_redis_info_failure_keeps_health_ok(self, client, mock_redis):
        mock_redis.info = AsyncMock(side_effect=Exception("unknown command 'INFO'"))
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_healthy_session()),
        ):
            resp = await client.get("/health")

        assert resp.status_code == 200
        assert mock_check.call_args[0][0]["redis"] == "ok"

    async def test_no_redis_memory_warning_below_threshold(self, client, mock_redis):
        mock_redis.info = AsyncMock(
            return_value={"used_memory": 50 * 2**20, "maxmemory": 128 * 2**20}
        )
        mock_check = AsyncMock()
        with (
            patch("app.main._check_health_alerts", mock_check),
            patch("app.database.async_session", _mock_healthy_session()),
        ):
            await client.get("/health")

        assert "redis_memory" not in mock_check.call_args[0][0]


class TestHealthAlerts:
    """Test _check_health_alerts logic directly (no HTTP)."""

    async def test_sends_alert_on_failure(self):
        mock_alert = AsyncMock()
        with patch("app.main._send_health_alert", mock_alert):
            await _check_health_alerts(
                {"postgres": "error: connection refused"},
                cooldown={},
            )
        mock_alert.assert_called_once()
        assert "postgres" in mock_alert.call_args[0][0].lower()

    async def test_no_alert_when_healthy(self):
        mock_alert = AsyncMock()
        with patch("app.main._send_health_alert", mock_alert):
            await _check_health_alerts(
                {"postgres": "ok", "redis": "ok"},
                cooldown={},
            )
        mock_alert.assert_not_called()

    async def test_cooldown_prevents_repeated_alerts(self):
        mock_alert = AsyncMock()
        cooldown = {"redis": time.monotonic()}
        with patch("app.main._send_health_alert", mock_alert):
            await _check_health_alerts(
                {"redis": "error: down"},
                cooldown=cooldown,
            )
        mock_alert.assert_not_called()

    async def test_cooldown_allows_alert_after_interval(self):
        mock_alert = AsyncMock()
        cooldown = {"redis": time.monotonic() - 360}
        with patch("app.main._send_health_alert", mock_alert):
            await _check_health_alerts(
                {"redis": "error: down"},
                cooldown=cooldown,
            )
        mock_alert.assert_called_once()

    async def test_both_services_down_sends_two_alerts(self):
        mock_alert = AsyncMock()
        with patch("app.main._send_health_alert", mock_alert):
            await _check_health_alerts(
                {"postgres": "error: refused", "redis": "error: down"},
                cooldown={},
            )
        assert mock_alert.call_count == 2
        alert_texts = [call[0][0].lower() for call in mock_alert.call_args_list]
        assert any("postgres" in t for t in alert_texts)
        assert any("redis" in t for t in alert_texts)


class TestAuthAlerts:
    async def test_invalid_jwt_sends_alert(self, client):
        client.cookies.set("access_token", "invalid.jwt.token")

        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await client.get("/api/v1/me")

        assert resp.status_code == 401
        mock_alert.assert_called_once()
        assert "Invalid JWT" in mock_alert.call_args[0][0]
        client.cookies.clear()

    async def test_missing_account_sends_alert(self, client):
        token = make_jwt("nonexistent-account-id")
        client.cookies.set("access_token", token)

        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await client.get("/api/v1/me")

        assert resp.status_code == 401
        mock_alert.assert_called_once()
        assert "missing account" in mock_alert.call_args[0][0]
        client.cookies.clear()

    async def test_invalid_agent_token_sends_alert(self, client):
        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await client.post(
                "/api/v1/agent-api/requests",
                headers={"Authorization": "Bearer agt_invalid_token_12345"},
                json={
                    "amount": 100,
                    "currency": "USD",
                    "category": "test",
                    "description": "test",
                },
            )

        assert resp.status_code == 401
        mock_alert.assert_called_once()
        alert_text = mock_alert.call_args[0][0]
        assert "Invalid agent token" in alert_text
        assert "agt_inva..." in alert_text

    async def test_valid_jwt_does_not_alert(self, auth_client):
        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await auth_client.get("/api/v1/me")

        assert resp.status_code == 200
        mock_alert.assert_not_called()

    async def test_valid_agent_token_does_not_alert(self, client, agent):
        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await client.post(
                "/api/v1/agent-api/requests",
                headers={"Authorization": f"Bearer {agent.token}"},
                json={
                    "amount": 10,
                    "currency": "USD",
                    "category": "groceries",
                    "description": "test",
                },
            )

        assert resp.status_code == 201
        mock_alert.assert_not_called()

    async def test_password_login_failure_sends_alert(self, client):
        with (
            patch.object(settings, "self_hosted", True),
            patch.object(settings, "admin_password", "correct-pass"),
            patch("app.dependencies._fire_auth_alert") as mock_alert,
        ):
            resp = await client.post(
                "/api/v1/auth/login", json={"password": "wrong-pass"}
            )

        assert resp.status_code == 401
        mock_alert.assert_called_once()
        assert "Failed password login" in mock_alert.call_args[0][0]

    async def test_password_login_success_does_not_alert(self, client, db):
        with (
            patch.object(settings, "self_hosted", True),
            patch.object(settings, "admin_password", "correct-pass"),
            patch("app.dependencies._fire_auth_alert") as mock_alert,
        ):
            resp = await client.post(
                "/api/v1/auth/login", json={"password": "correct-pass"}
            )

        assert resp.status_code == 200
        mock_alert.assert_not_called()

    async def test_no_cookie_does_not_alert(self, client):
        """Missing cookie is normal (unauthenticated request), should not alert."""
        with patch("app.dependencies._fire_auth_alert") as mock_alert:
            resp = await client.get("/api/v1/me")

        assert resp.status_code == 401
        mock_alert.assert_not_called()


class TestUnhandledExceptionAlert:
    async def test_unhandled_exception_sends_alert(self, client, account):
        token = make_jwt(account.id, account.email)
        client.cookies.set("access_token", token)

        with (
            patch("app.main._send_health_alert", new_callable=AsyncMock) as mock_alert,
            patch(
                "app.routers.me._account_response",
                side_effect=RuntimeError("unexpected crash"),
            ),
        ):
            resp = await client.get("/api/v1/me")

        assert resp.status_code == 500
        assert resp.json()["detail"] == "Internal server error"
        mock_alert.assert_called_once()
        alert_text = mock_alert.call_args[0][0]
        assert "Unhandled exception" in alert_text
        assert "RuntimeError" in alert_text
        assert "unexpected crash" in alert_text
        client.cookies.clear()

    async def test_repeat_exception_is_throttled(self, client, account):
        """A scanner hammering one broken route must not send an alert per hit."""
        from app.main import _exception_alert_cooldown

        _exception_alert_cooldown.clear()
        token = make_jwt(account.id, account.email)
        client.cookies.set("access_token", token)

        with (
            patch("app.main._send_health_alert", new_callable=AsyncMock) as mock_alert,
            patch(
                "app.routers.me._account_response",
                side_effect=RuntimeError("unexpected crash"),
            ),
        ):
            for _ in range(5):
                resp = await client.get("/api/v1/me")
                assert resp.status_code == 500

        mock_alert.assert_called_once()
        _exception_alert_cooldown.clear()
        client.cookies.clear()
