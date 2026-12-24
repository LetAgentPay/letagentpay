# Agent API Reference

The Agent API is used by AI agents to interact with the LetAgentPay platform.

## Authentication

All requests require a Bearer token in the header:

```
Authorization: Bearer agt_xxxxxxxxxxxxx
```

The token is shown once — when the agent is created or its token is regenerated; only its hash is stored. A lost token can't be recovered, only regenerated.

## Base URL

```
https://api.letagentpay.com/api/v1/agent-api
```

For local development: `http://localhost:8000/api/v1/agent-api`

---

## Endpoints

### POST /requests — Create a purchase request

**Body (JSON):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `amount` | number | yes | Purchase amount (> 0) |
| `category` | string | yes | Category (see GET /categories) |
| `merchant_name` | string | no | Store/service name |
| `description` | string | no | Purchase description |
| `agent_comment` | string | no | Agent's comment for the human reviewer (up to 2000 characters) |

**Response (201):**

```json
{
  "request_id": "uuid",
  "status": "pending | auto_approved | rejected",
  "policy_check": {
    "passed": true,
    "checks": [
      {"rule": "status", "result": "pass", "detail": "..."},
      {"rule": "velocity_limit", "result": "pass", "detail": "3/5 this minute"},
      {"rule": "category", "result": "pass", "detail": "..."},
      {"rule": "per_request_limit", "result": "pass", "detail": "..."}
    ]
  },
  "auto_approved": true,
  "budget_remaining": "9500.00",
  "expires_at": null
}
```

**Velocity throttling.** When the agent's policy sets `requests_per_minute` or `requests_per_hour` and the limit is exceeded, the response has `status: "rejected"` and `policy_check.checks` includes `velocity_limit` with `result: "fail"`. Subsequent rejected requests within the same window do **not** create new audit records — the response carries the same `request_id` as the first rejection in the window, protecting the audit log from runaway-loop spam. See [ASPS spec § 9.1](agent_spending_policy_spec.md#91-suppression-of-repeated-velocity-rejections).

**Idempotency-Key.** The optional header protects against duplicates on retries. The first request with a key creates the purchase request, and its response is kept for 24 hours: a retry with the same key returns the same response (same `request_id`) and creates nothing. While the first request is still being processed, a concurrent request with the same key gets `409` — retry it later. If the request fails (4xx/5xx), the key is released and can be sent again. Keys are scoped to the agent.

**Examples:**

<details>
<summary>curl</summary>

```bash
curl -X POST https://api.letagentpay.com/api/v1/agent-api/requests \
  -H "Authorization: Bearer agt_your_token_here" \
  -H "Content-Type: application/json" \
  -d '{
    "amount": 25.00,
    "category": "groceries",
    "merchant_name": "SuperMart",
    "description": "Weekly groceries",
    "agent_comment": "Needed for meal prep this week"
  }'
```

</details>

<details>
<summary>Python</summary>

```python
import requests

resp = requests.post(
    "https://api.letagentpay.com/api/v1/agent-api/requests",
    headers={"Authorization": "Bearer agt_your_token_here"},
    json={
        "amount": 25.00,
        "category": "groceries",
        "merchant_name": "SuperMart",
        "description": "Weekly groceries",
        "agent_comment": "Needed for meal prep this week",
    },
)
data = resp.json()
print(f"Status: {data['status']}, ID: {data['request_id']}")
```

</details>

<details>
<summary>JavaScript</summary>

```javascript
const resp = await fetch(
  "https://api.letagentpay.com/api/v1/agent-api/requests",
  {
    method: "POST",
    headers: {
      Authorization: "Bearer agt_your_token_here",
      "Content-Type": "application/json",
    },
    body: JSON.stringify({
      amount: 25.0,
      category: "groceries",
      merchant_name: "SuperMart",
      description: "Weekly groceries",
      agent_comment: "Needed for meal prep this week",
    }),
  }
);
const data = await resp.json();
```

</details>

**Notifications:** If the request goes to `pending`, the account owner is notified via all configured channels (Web Push, Email, Telegram). The owner can approve or reject directly from the notification.

---

### GET /requests/{request_id} — Check request status

**Response (200):**

```json
{
  "request_id": "uuid",
  "status": "pending | approved | auto_approved | rejected | expired | completed | failed",
  "amount": "25.00",
  "category": "groceries",
  "created_at": "2026-03-18T12:00:00",
  "reviewed_at": "2026-03-18T12:05:00"
}
```

---

### POST /requests/{request_id}/confirm — Confirm a purchase

Called by the agent after the purchase has been approved (status `approved` or `auto_approved`).

**Body (JSON):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `success` | boolean | yes | Was the purchase completed successfully? |
| `actual_amount` | number | no | Actual amount (if different from the requested amount) |
| `receipt_url` | string | no | Link to the receipt or confirmation |

**Response (200):**

```json
{
  "request_id": "uuid",
  "status": "completed",
  "actual_amount": "23.50"
}
```

Data reported by the agent never decreases spending automatically:

| What the agent sends | Status | What happens to `spent` |
|---|---|---|
| `success: true`, no `actual_amount` or `actual_amount` not above the approved amount | `completed` | Stays at the approved amount. `actual_amount` is stored; the owner can return the difference with the Refund button in the dashboard |
| `success: true`, `actual_amount` above the approved amount | `completed` | Grows by the difference: the higher amount counts. The owner sees the actual amount in the dashboard |
| `success: false` | `failed` | Unchanged. The owner returns the money with the Refund button in the dashboard |

A request can be confirmed once: the status changes in one conditional UPDATE, and a repeated or concurrent call gets `400` and changes nothing.

---

### GET /budget — Check budget

**Response (200):**

```json
{
  "budget": "10000.00",
  "spent": "500.00",
  "remaining": "9500.00"
}
```

---

### GET /policy — Get the current policy

**Response (200):**

```json
{
  "policy": {
    "daily_limit": 5000,
    "per_request_limit": 2000,
    "requests_per_minute": 5,
    "requests_per_hour": 60,
    "allowed_categories": ["groceries", "food_delivery"],
    "auto_approve": {
      "enabled": true,
      "max_amount": 500,
      "categories": ["groceries"]
    }
  }
}
```

The optional integer fields `requests_per_minute` / `requests_per_hour` cap the number of purchase requests in a calendar window — a runaway-loop guard that limits frequency independently of amount. Full semantics in [ASPS § 3.2.1](agent_spending_policy_spec.md#321-velocity-semantics).

---

### GET /categories — List categories

Requires Bearer token authentication. Returns categories defined for the authenticated agent's account.

Categories are **per-account**, not global. New accounts start with just the `"other"` category. Account owners can import 16 default categories with one click from the dashboard, or create custom categories with optional aliases (synonyms). If a purchase request uses an unknown category, it is resolved to `"other"` and flagged for user review.

**Response (200):**

```json
{
  "categories": [
    "groceries", "food_delivery", "subscriptions", "other"
  ]
}
```

The actual list depends on which categories the account owner has configured.

---

---

## x402 Payment Authorization

Experimental authorization API for x402 crypto-micropayments. The agent asks LAP for authorization before making an on-chain payment, then reports the transaction hash. The amount, recipient and tx hash are reported by the agent; LAP doesn't verify them on-chain. LAP doesn't sign or send transactions.

**Base URL:** `https://api.letagentpay.com/api/v1/x402`

### POST /authorize — Request payment authorization

The agent receives HTTP 402 from a resource and asks LAP: "can I pay?"

**Body (JSON):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `payment_requirements.scheme` | string | yes | Payment scheme (`exact` or `upto`) |
| `payment_requirements.network` | string | yes | CAIP-2 network ID (e.g. `eip155:8453` for Base) |
| `payment_requirements.amount` | string | yes | Amount in smallest units |
| `payment_requirements.asset` | string | yes | Asset symbol (`USDC`, `USDT`) |
| `payment_requirements.pay_to` | string | yes | Recipient address |
| `payment_requirements.resource` | string | no | Resource URL |
| `max_amount_usd` | number | yes | Maximum amount in USD |

**Response (200):**

```json
{
  "authorized": true,
  "authorization_id": "uuid",
  "expires_at": "2026-04-13T12:01:00Z",
  "remaining_daily_budget": 49.95,
  "remaining_monthly_budget": 499.95
}
```

**Decline reasons:** `CHAIN_NOT_ALLOWED`, `DOMAIN_BLOCKED`, `DOMAIN_NOT_ALLOWED`, `AMOUNT_EXCEEDS_PER_REQUEST_LIMIT`, `DAILY_BUDGET_EXCEEDED`, `WEEKLY_BUDGET_EXCEEDED`, `MONTHLY_BUDGET_EXCEEDED`, `BUDGET_EXCEEDED`, `STABLECOIN_DEPEG`.

---

### POST /report — Report completed transaction

After paying, the agent reports the transaction hash for audit logging.

**Body (JSON):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `authorization_id` | string | yes | ID from authorize response |
| `tx_hash` | string | yes | Transaction hash: EVM (`0x` + 64 hex) or Solana signature (87–88 base58 chars). One hash settles one authorization; reuse returns `409` |
| `actual_amount_usd` | number | no | Actual USD amount |
| `resource_url` | string | no | Resource URL accessed |

---

### GET /budget — x402 budget state

Returns x402-specific budget info including wallet addresses, allowed chains, and spending counters.

---

### POST /wallets — Register a wallet

Register a wallet address for x402 payments (reference only — LAP never holds keys).

**Body (JSON):**

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `wallet_address` | string | yes | Wallet address |
| `chain` | string | yes | Chain name (`base`, `base-sepolia`, `ethereum`, `solana`) |
| `wallet_provider` | string | no | Provider name (`coinbase`, `crossmint`, `privy`) |

### GET /wallets — List wallets

Returns all registered wallets for the agent.

---

### x402 Flow

```
1. Agent → GET resource → HTTP 402 + payment requirements
2. Agent → POST /x402/authorize → LAP checks policy → authorized/declined
3. Agent → signs tx with own wallet → pays → gets resource
4. Agent → POST /x402/report → tx_hash for audit
```

---

## Request statuses

| Status | Description |
|--------|-------------|
| `pending` | Awaiting manual approval |
| `approved` | Approved by a human |
| `auto_approved` | Automatically approved by policy |
| `rejected` | Rejected (by policy or by a human) |
| `expired` | Timed out waiting for approval (30 minutes) |
| `completed` | Purchase completed (confirmed by the agent) |
| `failed` | Purchase failed (reported by the agent). The amount stays in spending until the owner returns it |

## Error codes

| Code | Description |
|------|-------------|
| 400 | Invalid category or incorrect request status |
| 401 | Invalid or missing token |
| 403 | Agent is paused |
| 404 | Request not found |
| 409 | A request with this `Idempotency-Key` is still being processed; x402: transaction already reported, `tx_hash` already used, or the authorization is no longer open (for example, confirmed as failed) |
| 422 | Validation error (required fields missing) |
