"""Concurrent purchase requests never overspend — on real PostgreSQL.

POST /agent-api/requests serialises requests with SELECT ... FOR UPDATE on the
Agent and Account rows. SQLite (unit tests) ignores FOR UPDATE, so this module
is the only place the guarantee is exercised. Runs only when TEST_POSTGRES_URL
(postgresql+asyncpg://...) is set; the schema in that database is dropped and
recreated for every test.

Redis is the dict mock from tests/conftest.py: each command runs without an
await inside, so it is atomic like real Redis, but has no network latency.
"""

import asyncio
import os
from collections import Counter
from decimal import Decimal

import pytest
from sqlalchemy import JSON, DateTime, func, make_url, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.database import get_db
from app.main import app
from app.models import Account, Agent, Base, BudgetRule, PurchaseRequest
from tests.conftest import _TZDateTime, make_jwt

PG_URL = os.environ.get("TEST_POSTGRES_URL")
if not PG_URL:
    pytest.skip("TEST_POSTGRES_URL is not set", allow_module_level=True)
if "test" not in (make_url(PG_URL).database or ""):
    # drop_all below would wipe a real database
    raise pytest.UsageError("TEST_POSTGRES_URL must name a database containing 'test'")

AUTO = {"enabled": True, "max_amount": 500, "categories": ["groceries"]}


@pytest.fixture
async def db_engine():
    """Overrides the SQLite engine of tests/conftest.py, so `db`, `account`
    and `agent` from there work on PostgreSQL."""
    # tests/conftest.py swaps JSONB -> JSON and timestamptz -> naive DateTime
    # for SQLite at import time; restore the Postgres types for this test only.
    swapped = {}
    for table in Base.metadata.tables.values():
        for col in table.columns:
            if type(col.type) is JSON:
                swapped[col], col.type = col.type, JSONB()
            elif isinstance(col.type, _TZDateTime):
                swapped[col], col.type = col.type, DateTime(timezone=True)

    engine = create_async_engine(PG_URL, pool_size=25, max_overflow=0)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()
    for col, sqlite_type in swapped.items():
        col.type = sqlite_type


@pytest.fixture
async def pg_client(client, db_engine):
    """`client` from tests/conftest.py (Redis mock, no notifications), but each
    request gets its own session and therefore its own pooled connection."""
    factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)

    async def _session_per_request():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _session_per_request
    return client


async def _fire(client, tokens: list[str], amount: int = 10) -> Counter:
    """Send one purchase request per token, all at once; count the statuses."""
    responses = await asyncio.gather(
        *(
            client.post(
                "/api/v1/agent-api/requests",
                headers={"Authorization": f"Bearer {token}"},
                json={
                    "amount": amount,
                    "category": "groceries",
                    "merchant_name": "Shop",
                },
            )
            for token in tokens
        )
    )
    errors = [r.text for r in responses if r.status_code != 201]
    assert not errors, errors
    return Counter(r.json()["status"] for r in responses)


async def _sum_requests(db, status: str, agent_ids: list[str]) -> tuple[int, Decimal]:
    count, total = (
        await db.execute(
            select(
                func.count(), func.coalesce(func.sum(PurchaseRequest.amount), 0)
            ).where(
                PurchaseRequest.status == status,
                PurchaseRequest.agent_id.in_(agent_ids),
            )
        )
    ).one()
    return count, Decimal(total)


class TestConcurrentPurchases:
    async def test_auto_approve_stops_at_agent_budget(self, pg_client, db, agent):
        agent.budget = Decimal("100")
        agent.policy = {"allowed_categories": ["groceries"], "auto_approve": AUTO}
        await db.commit()

        statuses = await _fire(pg_client, [agent.token] * 20)

        await db.refresh(agent)
        assert statuses == {"auto_approved": 10, "rejected": 10}
        assert agent.spent == Decimal("100.00")
        assert agent.held == 0
        assert await _sum_requests(db, "auto_approved", [agent.id]) == (
            10,
            Decimal("100.00"),
        )

    async def test_pending_holds_stop_at_agent_budget(self, pg_client, db, agent):
        agent.budget = Decimal("100")
        agent.policy = {"allowed_categories": ["groceries"]}  # no auto-approve
        await db.commit()

        statuses = await _fire(pg_client, [agent.token] * 20)

        await db.refresh(agent)
        assert statuses == {"pending": 10, "rejected": 10}
        assert agent.held == Decimal("100.00")
        assert agent.spent == 0
        assert await _sum_requests(db, "pending", [agent.id]) == (10, Decimal("100.00"))

    @pytest.mark.parametrize("limit_type", ["daily", "total"])
    async def test_account_rule_holds_across_agents(
        self, pg_client, db, account, agent, limit_type
    ):
        """daily reads Redis counters, total reads Account.account_spent/held."""
        second = Agent(
            account_id=account.id,
            name="Second Agent",
            budget=Decimal("1000"),
            policy={"allowed_categories": ["groceries"], "auto_approve": AUTO},
        )
        db.add(second)
        db.add(
            BudgetRule(
                account_id=account.id,
                name="Account cap",
                limit_type=limit_type,
                limit_amount=Decimal("100"),
            )
        )
        agent.budget = Decimal("1000")
        agent.policy = second.policy
        await db.commit()

        statuses = await _fire(pg_client, [agent.token, second.token] * 10)

        acct = await db.scalar(
            select(Account)
            .where(Account.id == account.id)
            .execution_options(populate_existing=True)
        )
        await db.refresh(agent)
        await db.refresh(second)
        assert statuses == {"auto_approved": 10, "rejected": 10}
        assert acct.account_spent == Decimal("100.00")
        assert agent.spent + second.spent == Decimal("100.00")
        assert await _sum_requests(db, "auto_approved", [agent.id, second.id]) == (
            10,
            Decimal("100.00"),
        )


class TestConcurrentTransitions:
    """Expire and confirm are one conditional UPDATE each: parallel callers
    apply them once."""

    async def test_parallel_expiry_releases_hold_once(
        self, pg_client, db, account, agent, mock_redis
    ):
        from datetime import timedelta

        from app.services.spending import get_daily_held
        from app.utils import utcnow

        agent.policy = {"allowed_categories": ["groceries"]}  # no auto-approve
        await db.commit()
        assert await _fire(pg_client, [agent.token] * 2) == {"pending": 2}
        req = await db.scalar(
            select(PurchaseRequest).where(PurchaseRequest.agent_id == agent.id)
        )
        req.expires_at = utcnow() - timedelta(minutes=1)
        await db.commit()

        # Lazy expiry on agent GET races approve's expiry on the dashboard
        pg_client.cookies.set("access_token", make_jwt(account.id, account.email))
        auth = {"Authorization": f"Bearer {agent.token}"}
        responses = await asyncio.gather(
            *(
                pg_client.get(f"/api/v1/agent-api/requests/{req.id}", headers=auth)
                for _ in range(6)
            ),
            *(pg_client.post(f"/api/v1/requests/{req.id}/approve") for _ in range(6)),
        )
        pg_client.cookies.clear()

        assert [r.status_code for r in responses] == [200] * 6 + [400] * 6
        await db.refresh(agent)
        await db.refresh(req)
        assert req.status == "expired"
        assert agent.held == Decimal("10.00")
        held = await get_daily_held(
            mock_redis, agent.id, account.currency, account.timezone
        )
        assert held == Decimal("10.00")

    async def test_parallel_confirm_applies_once(self, pg_client, db, agent):
        agent.policy = {"allowed_categories": ["groceries"], "auto_approve": AUTO}
        await db.commit()
        assert await _fire(pg_client, [agent.token]) == {"auto_approved": 1}
        req_id = await db.scalar(
            select(PurchaseRequest.id).where(PurchaseRequest.agent_id == agent.id)
        )

        responses = await asyncio.gather(
            *(
                pg_client.post(
                    f"/api/v1/agent-api/requests/{req_id}/confirm",
                    headers={"Authorization": f"Bearer {agent.token}"},
                    json={"success": True, "actual_amount": "15.00"},
                )
                for _ in range(10)
            )
        )

        assert Counter(r.status_code for r in responses) == {200: 1, 400: 9}
        await db.refresh(agent)
        assert agent.spent == Decimal("15.00")
