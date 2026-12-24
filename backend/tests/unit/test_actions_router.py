"""Tests for action tokens router (HTML responses)."""

import json

from app.services.action_tokens import _PREFIX

URL = "/api/v1/requests/action"


def _put_token(mock_redis, account, req, action, token, paired="act_paired"):
    mock_redis._store[f"{_PREFIX}{token}"] = json.dumps(
        {
            "account_id": account.id,
            "request_id": req.id,
            "action": action,
            "paired_key": f"{_PREFIX}{paired}",
        }
    )


class TestActionConfirmationPage:
    """GET /api/v1/requests/action?token=... only shows a confirmation page.

    Mail scanners and link previews open every link in an email, so GET
    must never approve or reject.
    """

    async def test_get_does_not_change_request(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(mock_redis, account, pending_request, "approve", "act_approve")

        resp = await client.get(URL, params={"token": "act_approve"})

        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        await db.refresh(pending_request)
        assert pending_request.status == "pending"
        assert f"{_PREFIX}act_approve" in mock_redis._store

    async def test_get_shows_summary_and_post_buttons(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(
            mock_redis, account, pending_request, "approve", "act_approve", "act_rej"
        )

        resp = await client.get(URL, params={"token": "act_approve"})

        assert "Test Agent" in resp.text
        assert "1500.00" in resp.text
        assert "Weekly groceries" in resp.text
        assert 'method="post"' in resp.text
        assert 'value="act_approve">Approve' in resp.text
        assert 'value="act_rej">Reject' in resp.text

    async def test_get_with_reject_link_offers_both_actions(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(
            mock_redis, account, pending_request, "reject", "act_rej", "act_approve"
        )

        resp = await client.get(URL, params={"token": "act_rej"})

        assert 'value="act_approve">Approve' in resp.text
        assert 'value="act_rej">Reject' in resp.text

    async def test_get_escapes_request_fields(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        pending_request.description = '<script>alert("x")</script>'
        await db.commit()
        _put_token(mock_redis, account, pending_request, "approve", "act_xss")

        resp = await client.get(URL, params={"token": "act_xss"})

        assert "<script>" not in resp.text

    async def test_invalid_token_returns_400_html(self, client, db, mock_redis):
        resp = await client.get(URL, params={"token": "act_nonexistent"})

        assert resp.status_code == 400
        assert "text/html" in resp.headers["content-type"]
        assert "&#10007;" in resp.text  # cross icon
        assert "invalid or has already been used" in resp.text

    async def test_expired_request_returns_400_html(
        self, client, db, mock_redis, expired_request, agent, account
    ):
        _put_token(mock_redis, account, expired_request, "approve", "act_expired")

        resp = await client.get(URL, params={"token": "act_expired"})

        assert resp.status_code == 400
        assert "expired" in resp.text
        assert 'method="post"' not in resp.text

    async def test_already_approved_returns_400_html(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        pending_request.status = "approved"
        await db.commit()
        _put_token(mock_redis, account, pending_request, "approve", "act_double")

        resp = await client.get(URL, params={"token": "act_double"})

        assert resp.status_code == 400
        assert "already been approved" in resp.text

    async def test_missing_token_param_returns_422(self, client):
        resp = await client.get(URL)
        assert resp.status_code == 422

    async def test_html_does_not_contain_raw_user_input(self, client, db, mock_redis):
        """Verify that the token value is not reflected in HTML (XSS prevention)."""
        xss_token = '<script>alert("xss")</script>'
        resp = await client.get(URL, params={"token": xss_token})

        assert "<script>" not in resp.text


class TestActionTokenPost:
    """POST /api/v1/requests/action with the token from the link executes it."""

    async def test_approve_returns_html_success(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(mock_redis, account, pending_request, "approve", "act_approve")

        resp = await client.post(URL, data={"token": "act_approve"})

        assert resp.status_code == 200
        assert "text/html" in resp.headers["content-type"]
        assert "Request Approved" in resp.text
        assert "&#10003;" in resp.text  # checkmark icon
        await db.refresh(pending_request)
        assert pending_request.status == "approved"

    async def test_reject_returns_html_success(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(mock_redis, account, pending_request, "reject", "act_reject")

        resp = await client.post(URL, data={"token": "act_reject"})

        assert resp.status_code == 200
        assert "Request Rejected" in resp.text
        await db.refresh(pending_request)
        assert pending_request.status == "rejected"

    async def test_repeated_post_is_noop(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(
            mock_redis, account, pending_request, "approve", "act_approve", "act_rej"
        )
        _put_token(
            mock_redis, account, pending_request, "reject", "act_rej", "act_approve"
        )

        first = await client.post(URL, data={"token": "act_approve"})
        again = await client.post(URL, data={"token": "act_approve"})
        other = await client.post(URL, data={"token": "act_rej"})

        assert first.status_code == 200
        for resp in (again, other):
            assert resp.status_code == 400
            assert "invalid or has already been used" in resp.text
        await db.refresh(pending_request)
        assert pending_request.status == "approved"

    async def test_token_in_query_string_is_ignored(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(mock_redis, account, pending_request, "approve", "act_approve")

        resp = await client.post(URL, params={"token": "act_approve"})

        assert resp.status_code == 422
        await db.refresh(pending_request)
        assert pending_request.status == "pending"

    async def test_invalid_token_returns_400_html(self, client, db, mock_redis):
        resp = await client.post(URL, data={"token": "act_nonexistent"})

        assert resp.status_code == 400
        assert "Action Failed" in resp.text
        assert "invalid or has already been used" in resp.text

    async def test_dashboard_link_present(
        self, client, db, mock_redis, pending_request, agent, account
    ):
        _put_token(mock_redis, account, pending_request, "approve", "act_link")

        resp = await client.post(URL, data={"token": "act_link"})

        assert "/dashboard" in resp.text
        assert "Open Dashboard" in resp.text
