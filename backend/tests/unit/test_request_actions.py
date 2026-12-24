"""Tests for shared status transitions in request_actions service."""

from datetime import timedelta
from decimal import Decimal
from unittest.mock import AsyncMock, patch

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import joinedload

from app.models import Account, Agent, PurchaseRequest
from app.services.request_actions import (
    approve_purchase_request,
    expire_purchase_request,
    refund_purchase_request,
    reject_purchase_request,
)
from app.services.spending import (
    add_account_held,
    add_account_spent,
    add_held,
    add_spent,
    get_account_daily_held,
    get_account_daily_spent,
    get_daily_held,
    get_daily_spent,
)
from app.utils import utcnow


class TestApprovePurchaseRequest:
    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_sets_status_approved(
        self,
        _mock_replenish,
        _mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        await db.refresh(pending_request)
        assert pending_request.status == "approved"
        assert pending_request.reviewed_at is not None

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_converts_hold_to_spent_in_db(
        self,
        _mock_replenish,
        _mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        original_spent = agent.spent
        original_held = agent.held

        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        result = await db.execute(select(Agent).where(Agent.id == agent.id))
        refreshed_agent = result.scalar_one()
        assert refreshed_agent.spent == original_spent + pending_request.amount
        assert refreshed_agent.held == max(
            original_held - pending_request.amount, Decimal("0.00")
        )

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_updates_account_spent(
        self,
        _mock_replenish,
        _mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        original_account_spent = account.account_spent
        original_account_held = account.account_held

        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        result = await db.execute(select(Account).where(Account.id == account.id))
        refreshed_account = result.scalar_one()
        assert (
            refreshed_account.account_spent
            == original_account_spent + pending_request.amount
        )
        assert refreshed_account.account_held == max(
            original_account_held - pending_request.amount, Decimal("0.00")
        )

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_adds_spent_to_redis(
        self,
        _mock_replenish,
        _mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        # add_spent and add_account_spent each call incrby 3 times (daily, weekly, monthly)
        incrby_calls = mock_redis.incrby.call_args_list
        # At least 6 incrby calls: 3 for agent spent + 3 for account spent
        assert len(incrby_calls) >= 6
        # Verify the amount in subunits (1500.00 * 100 = 150000)
        expected_cents = 150000
        spent_amounts = [call.args[1] for call in incrby_calls]
        assert spent_amounts.count(expected_cents) >= 6

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_removes_held_from_redis(
        self,
        _mock_replenish,
        _mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        # remove_held and remove_account_held use _safe_decrby (Lua eval) 3+3 times
        eval_calls = mock_redis.eval.call_args_list
        # Filter decrby-floor calls: script contains DECRBY, key, amount
        decrby_floor_calls = [c for c in eval_calls if "DECRBY" in str(c.args[0])]
        assert len(decrby_floor_calls) >= 6
        expected_cents = 150000
        held_amounts = [c.args[3] for c in decrby_floor_calls]
        assert held_amounts.count(expected_cents) >= 6

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_publishes_request_updated_event(
        self,
        _mock_replenish,
        mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        call_args_list = mock_publish.call_args_list
        request_updated_calls = [
            c for c in call_args_list if c.args[2] == "request_updated"
        ]
        assert len(request_updated_calls) == 1
        payload = request_updated_calls[0].args[3]
        assert payload["request_id"] == pending_request.id
        assert payload["status"] == "approved"

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    @patch("app.services.request_actions.maybe_auto_replenish", new_callable=AsyncMock)
    async def test_publishes_budget_updated_event(
        self,
        _mock_replenish,
        mock_publish,
        db,
        mock_redis,
        agent,
        account,
        pending_request,
    ):
        await approve_purchase_request(db, mock_redis, pending_request, account.id)

        call_args_list = mock_publish.call_args_list
        budget_updated_calls = [
            c for c in call_args_list if c.args[2] == "budget_updated"
        ]
        assert len(budget_updated_calls) == 1
        payload = budget_updated_calls[0].args[3]
        assert "budget" in payload
        assert "spent" in payload


class TestRejectPurchaseRequest:
    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    async def test_sets_status_rejected(
        self, _mock_publish, db, mock_redis, agent, account, pending_request
    ):
        await reject_purchase_request(db, mock_redis, pending_request, account.id)

        await db.refresh(pending_request)
        assert pending_request.status == "rejected"
        assert pending_request.reviewed_at is not None

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    async def test_releases_hold_from_agent(
        self, _mock_publish, db, mock_redis, agent, account, pending_request
    ):
        original_held = agent.held

        await reject_purchase_request(db, mock_redis, pending_request, account.id)

        result = await db.execute(select(Agent).where(Agent.id == agent.id))
        refreshed_agent = result.scalar_one()
        assert refreshed_agent.held == max(
            original_held - pending_request.amount, Decimal("0.00")
        )

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    async def test_releases_hold_from_account(
        self, _mock_publish, db, mock_redis, agent, account, pending_request
    ):
        original_account_held = account.account_held

        await reject_purchase_request(db, mock_redis, pending_request, account.id)

        result = await db.execute(select(Account).where(Account.id == account.id))
        refreshed_account = result.scalar_one()
        assert refreshed_account.account_held == max(
            original_account_held - pending_request.amount, Decimal("0.00")
        )

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    async def test_removes_held_from_redis(
        self, _mock_publish, db, mock_redis, agent, account, pending_request
    ):
        await reject_purchase_request(db, mock_redis, pending_request, account.id)

        # remove_held + remove_account_held use _safe_decrby (Lua eval) 3+3 times
        eval_calls = mock_redis.eval.call_args_list
        decrby_floor_calls = [c for c in eval_calls if "DECRBY" in str(c.args[0])]
        assert len(decrby_floor_calls) >= 6
        expected_cents = 150000
        held_amounts = [c.args[3] for c in decrby_floor_calls]
        assert held_amounts.count(expected_cents) >= 6

    @patch("app.services.request_actions.publish_event", new_callable=AsyncMock)
    async def test_publishes_request_updated_event(
        self, mock_publish, db, mock_redis, agent, account, pending_request
    ):
        await reject_purchase_request(db, mock_redis, pending_request, account.id)

        assert mock_publish.call_count == 1
        call = mock_publish.call_args
        assert call.args[2] == "request_updated"
        payload = call.args[3]
        assert payload["request_id"] == pending_request.id
        assert payload["status"] == "rejected"


async def _load(session: AsyncSession, req_id: str) -> PurchaseRequest:
    result = await session.execute(
        select(PurchaseRequest)
        .options(joinedload(PurchaseRequest.agent).joinedload(Agent.account))
        .where(PurchaseRequest.id == req_id)
    )
    return result.scalar_one()


async def _add_request(db, redis, agent, account, status, expires_in, **fields):
    """A request of 100 whose hold (pending) or spend is set in DB and Redis."""
    req = PurchaseRequest(
        agent_id=agent.id,
        amount=Decimal("100.00"),
        category="groceries",
        status=status,
        policy_check={"passed": True, "checks": []},
        expires_at=utcnow() + timedelta(minutes=expires_in),
        **fields,
    )
    db.add(req)
    cur, tz = account.currency, account.timezone
    if status == "pending":
        agent.held += req.amount
        account.account_held += req.amount
        await add_held(redis, agent.id, req.amount, cur, tz)
        await add_account_held(redis, account.id, req.amount, cur, tz)
    else:
        agent.spent += req.amount
        account.account_spent += req.amount
        await add_spent(redis, agent.id, req.amount, cur, tz)
        await add_account_spent(redis, account.id, req.amount, cur, tz)
    await db.commit()
    return req


class TestExpirePurchaseRequest:
    """Every pending -> expired is one conditional UPDATE: the hold is
    released only by the call that changed the row."""

    async def _assert_held(self, db, redis, agent, account, amount):
        await db.refresh(agent)
        await db.refresh(account)
        cur, tz = account.currency, account.timezone
        assert agent.held == amount
        assert account.account_held == amount
        assert await get_daily_held(redis, agent.id, cur, tz) == amount
        assert await get_account_daily_held(redis, account.id, cur, tz) == amount

    async def test_concurrent_expiry_releases_hold_once(
        self, db_engine, db, mock_redis, agent, account
    ):
        # A second pending request keeps a hold, so a double release would
        # show up instead of being clamped at zero
        req = await _add_request(db, mock_redis, agent, account, "pending", -5)
        await _add_request(db, mock_redis, agent, account, "pending", 30)

        sessions = async_sessionmaker(db_engine, expire_on_commit=False)
        async with sessions() as s1, sessions() as s2:
            # Both workers (loop, lazy GET) read the request while pending
            stale1 = await _load(s1, req.id)
            stale2 = await _load(s2, req.id)
            assert await expire_purchase_request(s1, mock_redis, stale1) is True
            assert await expire_purchase_request(s2, mock_redis, stale2) is False
            assert stale2.status == "expired"

        await self._assert_held(db, mock_redis, agent, account, Decimal("100.00"))

    async def test_expiry_after_approve_changes_nothing(
        self, db_engine, db, mock_redis, agent, account
    ):
        req = await _add_request(db, mock_redis, agent, account, "pending", -5)
        await _add_request(db, mock_redis, agent, account, "pending", 30)

        sessions = async_sessionmaker(db_engine, expire_on_commit=False)
        async with sessions() as s1, sessions() as s2:
            stale = await _load(s2, req.id)
            await approve_purchase_request(
                s1, mock_redis, await _load(s1, req.id), account.id
            )
            assert await expire_purchase_request(s2, mock_redis, stale) is False

        await db.refresh(req)
        assert req.status == "approved"
        await self._assert_held(db, mock_redis, agent, account, Decimal("100.00"))
        assert agent.spent == Decimal("100.00")


class TestRefundPurchaseRequest:
    """The owner returns agent-reported unspent money once."""

    async def _assert_spent(self, db, redis, agent, account, amount):
        await db.refresh(agent)
        await db.refresh(account)
        cur, tz = account.currency, account.timezone
        assert agent.spent == amount
        assert account.account_spent == amount
        assert await get_daily_spent(redis, agent.id, cur, tz) == amount
        assert await get_account_daily_spent(redis, account.id, cur, tz) == amount

    async def test_failed_refunds_full_amount_once(
        self, db_engine, db, mock_redis, agent, account
    ):
        req = await _add_request(db, mock_redis, agent, account, "failed", 30)
        await _add_request(db, mock_redis, agent, account, "approved", 30)

        sessions = async_sessionmaker(db_engine, expire_on_commit=False)
        async with sessions() as s1, sessions() as s2:
            stale1 = await _load(s1, req.id)
            stale2 = await _load(s2, req.id)
            assert await refund_purchase_request(s1, mock_redis, stale1) is True
            assert await refund_purchase_request(s2, mock_redis, stale2) is False

        await db.refresh(req)
        assert req.refunded_amount == Decimal("100.00")
        assert req.counted_amount == Decimal("0.00")
        await self._assert_spent(db, mock_redis, agent, account, Decimal("100.00"))

    async def test_lower_actual_refunds_difference(
        self, db, mock_redis, agent, account
    ):
        req = await _add_request(
            db,
            mock_redis,
            agent,
            account,
            "completed",
            30,
            actual_amount=Decimal("60.00"),
        )
        assert req.counted_amount == Decimal("100.00")

        assert await refund_purchase_request(db, mock_redis, await _load(db, req.id))

        assert req.refunded_amount == Decimal("40.00")
        assert req.counted_amount == Decimal("60.00")
        await self._assert_spent(db, mock_redis, agent, account, Decimal("60.00"))

    async def test_nothing_to_refund(self, db, mock_redis, agent, account):
        approved = await _add_request(db, mock_redis, agent, account, "approved", 30)
        exact = await _add_request(
            db,
            mock_redis,
            agent,
            account,
            "completed",
            30,
            actual_amount=Decimal("100.00"),
        )
        # x402 /report already applied the lower amount itself
        x402 = await _add_request(
            db,
            mock_redis,
            agent,
            account,
            "completed",
            30,
            actual_amount=Decimal("10.00"),
            settlement_method="x402",
        )
        for req in (approved, exact, x402):
            assert not await refund_purchase_request(
                db, mock_redis, await _load(db, req.id)
            )
        await self._assert_spent(db, mock_redis, agent, account, Decimal("300.00"))
