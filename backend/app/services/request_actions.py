"""Shared status transitions of purchase requests.

Called from:
- routers/requests.py (dashboard approve/reject/refund)
- routers/agent_api.py (lazy expiry, confirm)
- services/action_tokens.py (email/telegram one-click approve/reject)
- services/expiry.py (background expiry)

Every request passed in must have agent and agent.account eagerly loaded.

approve/reject: the caller locks the row (FOR UPDATE) and checks
status == "pending" and ownership. Expire, confirm and refund go through
update_request_if, so a repeated or concurrent call cannot apply twice.
"""

from decimal import Decimal
from typing import Any

import redis.asyncio as aioredis
from sqlalchemy import ColumnElement, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, Agent, PurchaseRequest
from app.services.auto_replenish import maybe_auto_replenish
from app.services.realtime import publish_event
from app.services.spending import (
    add_account_spent,
    add_spent,
    adjust_account_spent,
    adjust_spent,
    remove_account_held,
    remove_held,
)
from app.utils import clamp_zero, utcnow


async def update_request_if(
    db: AsyncSession,
    req: PurchaseRequest,
    *where: ColumnElement[bool],
    **values: Any,
) -> bool:
    """One conditional UPDATE of a purchase request; does not commit.

    Sets `values` only while the row still matches `where`. Returns True if
    this call changed the row; otherwise reloads req.status and returns False.
    """
    result = await db.execute(
        update(PurchaseRequest)
        .where(PurchaseRequest.id == req.id, *where)
        .values(**values)
        .returning(PurchaseRequest.id)
        .execution_options(synchronize_session="fetch")
    )
    if result.scalar_one_or_none() is None:
        await db.refresh(req, ["status"])
        return False
    return True


async def change_spent(
    db: AsyncSession, redis: aioredis.Redis, req: PurchaseRequest, delta: Decimal
) -> None:
    """Move agent and account spent by delta in DB (commits), then in Redis."""
    account = req.agent.account
    await db.execute(
        update(Agent)
        .where(Agent.id == req.agent_id)
        .values(spent=clamp_zero(Agent.spent + delta))
    )
    await db.execute(
        update(Account)
        .where(Account.id == account.id)
        .values(account_spent=clamp_zero(Account.account_spent + delta))
    )
    await db.commit()
    currency = req.currency or account.currency
    await adjust_spent(redis, req.agent_id, delta, currency, account.timezone)
    await adjust_account_spent(redis, account.id, delta, currency, account.timezone)


async def expire_purchase_request(
    db: AsyncSession, redis: aioredis.Redis, req: PurchaseRequest
) -> bool:
    """pending -> expired and release the hold. Commits if it changed the row.

    Returns False and releases nothing if the request is no longer pending
    (already expired, approved or rejected by a concurrent caller).
    """
    if not await update_request_if(
        db, req, PurchaseRequest.status == "pending", status="expired"
    ):
        return False
    account = req.agent.account
    await db.execute(
        update(Agent)
        .where(Agent.id == req.agent_id)
        .values(held=clamp_zero(Agent.held - req.amount))
    )
    await db.execute(
        update(Account)
        .where(Account.id == account.id)
        .values(account_held=clamp_zero(Account.account_held - req.amount))
    )
    await db.commit()

    currency = req.currency or account.currency
    await remove_held(redis, req.agent_id, req.amount, currency, account.timezone)
    await remove_account_held(redis, account.id, req.amount, currency, account.timezone)
    await publish_event(
        redis,
        req.agent_id,
        "request_updated",
        {"request_id": req.id, "status": "expired"},
    )
    return True


def refundable_amount(req: PurchaseRequest) -> Decimal | None:
    """Spend the agent reported as not made, which only the owner can return.

    Agent-reported data never lowers spent automatically: a failed purchase
    or a lower actual amount stays counted until the owner refunds it.
    """
    if req.refunded_amount is not None:
        return None
    if req.status == "failed":
        return req.amount
    # x402 /report applies a lower actual amount itself
    if (
        req.status == "completed"
        and req.settlement_method != "x402"
        and req.actual_amount is not None
        and req.actual_amount < req.amount
    ):
        return req.amount - req.actual_amount
    return None


async def refund_purchase_request(
    db: AsyncSession, redis: aioredis.Redis, req: PurchaseRequest
) -> bool:
    """Owner returns the refundable amount to the budget, once. Commits."""
    amount = refundable_amount(req)
    if amount is None or not await update_request_if(
        db,
        req,
        PurchaseRequest.status == req.status,
        PurchaseRequest.refunded_amount.is_(None),
        refunded_amount=amount,
    ):
        return False
    await change_spent(db, redis, req, -amount)
    await publish_event(
        redis,
        req.agent_id,
        "request_updated",
        {"request_id": req.id, "status": req.status},
    )
    return True


async def approve_purchase_request(
    db: AsyncSession,
    redis: aioredis.Redis,
    req: PurchaseRequest,
    account_id: str,
) -> None:
    """Convert hold to spent. Commits the transaction.

    Caller must have locked the request row via FOR UPDATE.
    """
    req_currency = req.currency or req.agent.account.currency
    tz = req.agent.account.timezone

    # DB: convert hold → spent
    req.status = "approved"
    req.reviewed_at = utcnow()
    await db.execute(
        update(Agent)
        .where(Agent.id == req.agent_id)
        .values(
            spent=Agent.spent + req.amount,
            held=clamp_zero(Agent.held - req.amount),
        )
    )
    await db.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(
            account_spent=Account.account_spent + req.amount,
            account_held=clamp_zero(Account.account_held - req.amount),
        )
    )
    await maybe_auto_replenish(req.agent, db)
    await db.commit()
    await db.refresh(req.agent)

    # Redis: add spent, remove hold
    await add_spent(redis, req.agent_id, req.amount, req_currency, tz)
    await add_account_spent(redis, account_id, req.amount, req_currency, tz)
    await remove_held(redis, req.agent_id, req.amount, req_currency, tz)
    await remove_account_held(redis, account_id, req.amount, req_currency, tz)

    # Realtime events
    await publish_event(
        redis,
        req.agent_id,
        "request_updated",
        {"request_id": req.id, "status": "approved"},
    )
    await publish_event(
        redis,
        req.agent_id,
        "budget_updated",
        {"budget": str(req.agent.budget), "spent": str(req.agent.spent)},
    )


async def reject_purchase_request(
    db: AsyncSession,
    redis: aioredis.Redis,
    req: PurchaseRequest,
    account_id: str,
) -> None:
    """Release hold. Commits the transaction.

    Caller must have locked the request row via FOR UPDATE.
    """
    req_currency = req.currency or req.agent.account.currency
    tz = req.agent.account.timezone

    # DB: release hold
    req.status = "rejected"
    req.reviewed_at = utcnow()
    await db.execute(
        update(Agent)
        .where(Agent.id == req.agent_id)
        .values(held=clamp_zero(Agent.held - req.amount))
    )
    await db.execute(
        update(Account)
        .where(Account.id == account_id)
        .values(account_held=clamp_zero(Account.account_held - req.amount))
    )
    await db.commit()

    # Redis: release hold
    await remove_held(redis, req.agent_id, req.amount, req_currency, tz)
    await remove_account_held(redis, account_id, req.amount, req_currency, tz)

    # Realtime event
    await publish_event(
        redis,
        req.agent_id,
        "request_updated",
        {"request_id": req.id, "status": "rejected"},
    )
