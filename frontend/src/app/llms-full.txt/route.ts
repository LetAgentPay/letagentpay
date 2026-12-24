export function GET() {
  const siteUrl = process.env.NEXT_PUBLIC_SITE_URL || "https://letagentpay.com";

  const content = `# LetAgentPay — Full API Reference

> AI agent spending management platform — policy middleware between AI agents and payments.

LetAgentPay lets humans define spending policies (budgets, category limits, schedules) for their AI agents. Agents send purchase requests via API; the platform validates them against policies and returns approve/reject decisions in real time.

## Quick Start

1. Sign up at ${siteUrl}/auth/signin
2. Create an agent in the dashboard → get a Bearer token (\`agt_...\`)
3. Send purchase requests from your agent code

## Authentication

All Agent API endpoints use Bearer token authentication:

\`\`\`
Authorization: Bearer agt_your_token_here
\`\`\`

Tokens are generated when you create an agent in the dashboard.

## Base URL

\`\`\`
${siteUrl}/api/v1/agent-api
\`\`\`

## API Endpoints

### POST /requests — Create Purchase Request

Submit a purchase request for policy evaluation.

**Request:**
\`\`\`json
{
  "amount": 49.99,
  "currency": "USD",
  "category": "groceries",
  "merchant_name": "Whole Foods",
  "description": "Weekly groceries",
  "agent_comment": "Needed for meal prep this week"
}
\`\`\`

**Response (201):**
\`\`\`json
{
  "request_id": "uuid",
  "status": "auto_approved | pending | rejected",
  "currency": "USD",
  "policy_check": {
    "passed": true,
    "checks": [
      {"rule": "status", "result": "pass", "detail": "Agent is active"},
      {"rule": "category", "result": "pass", "detail": "groceries in allowed list"},
      {"rule": "budget", "result": "pass", "detail": "9950.01 remaining >= 49.99"}
    ]
  },
  "auto_approved": true,
  "budget_remaining": 9950.01,
  "expires_at": null
}
\`\`\`

**Categories:** Per-account custom categories. Use \`GET /categories\` to list valid categories for your agent. Default categories can be imported via the dashboard.

> Unknown categories are automatically mapped to the closest match. If no match is found, the request is processed as "other" and the account owner is notified to review. The original category text is preserved in the \`original_category\` field of the response.

### GET /requests/{request_id} — Check Request Status

Poll for status updates on a pending request.

**Response:**
\`\`\`json
{
  "request_id": "uuid",
  "status": "pending | approved | auto_approved | rejected | expired | completed | failed",
  "amount": 49.99,
  "category": "groceries",
  "created_at": "2026-03-18T12:00:00",
  "reviewed_at": "2026-03-18T12:05:00"
}
\`\`\`

### POST /requests/{request_id}/confirm — Confirm Purchase

After a request is approved, confirm the actual purchase result.

**Request:**
\`\`\`json
{
  "success": true,
  "actual_amount": 47.50,
  "receipt_url": "https://example.com/receipt/123"
}
\`\`\`

Data the agent reports never lowers spending automatically. \`success: true\` with \`actual_amount\` at or below the approved amount → \`completed\`, spend stays at the approved amount (the owner can refund the difference in the dashboard). \`actual_amount\` above the approved amount → the higher amount counts. \`success: false\` → \`failed\`, spend is not returned until the owner refunds it. A request can be confirmed once; a repeated call returns 400.

### GET /budget — Get Agent Budget

**Response:**
\`\`\`json
{
  "budget": 10000.00,
  "spent": 49.99,
  "held": 25.00,
  "remaining": 9925.01,
  "currency": "USD"
}
\`\`\`

\`held\` — funds reserved by pending requests awaiting human approval. These are subtracted from \`remaining\` to prevent over-commitment.

### GET /policy — Get Agent Policy

Returns \`{"policy": {...}}\` — the JSON policy configured for this agent.

### GET /categories — List Valid Categories

Returns \`{"categories": [...]}\` — all valid category strings.

## Request Lifecycle

1. Agent sends \`POST /requests\` with amount, category, description
2. Policy engine runs 9 standard checks (ASPS v1.1): status, velocity (requests_per_minute / requests_per_hour), category, per-request limit, schedule, daily/weekly/monthly limits, budget; then account-level budget rules
3. If all checks pass AND auto-approve criteria met → \`auto_approved\` (immediate)
4. If all checks pass but no auto-approve → \`pending\` (human reviews in dashboard)
5. If any check fails → \`rejected\` (with detailed policy_check explaining why)
6. For pending requests: funds are held (reserved) immediately. Human approves/rejects within configurable timeout (default 30 min, or expires). On expiry/reject, held funds are released
7. After approval: agent calls \`POST /requests/{id}/confirm\` with the actual result (once). A failure or a lower amount stays counted until the owner refunds it in the dashboard

## Python SDK

\`\`\`bash
pip install letagentpay
\`\`\`

\`\`\`python
import time
from letagentpay import LetAgentPay

client = LetAgentPay(token="agt_your_token")

# Submit a purchase request
result = client.request_purchase(
    amount=49.99,
    category="groceries",
    merchant_name="Whole Foods",
    description="Weekly groceries",
)

if result.status == "auto_approved":
    # Proceed with purchase
    client.confirm_purchase(result.request_id, success=True, actual_amount=47.50)
elif result.status == "pending":
    # No built-in wait: poll until a human decides or the request expires
    status = client.check_request(result.request_id)
    while status.status == "pending":
        time.sleep(10)
        status = client.check_request(result.request_id)
    if status.status == "approved":
        client.confirm_purchase(result.request_id, success=True)
elif result.status == "rejected":
    print(f"Rejected: {result.policy_check}")
\`\`\`

Client methods: \`request_purchase\`, \`check_request\`, \`confirm_purchase\`, \`check_budget\`, \`get_policy\`, \`list_categories\`, \`my_requests\`. The token can also come from the \`LETAGENTPAY_TOKEN\` env var.

### Decorator Pattern

\`\`\`python
from letagentpay import LetAgentPay, guard

client = LetAgentPay(token="agt_your_token")

# The amount comes from the first argument (or pass amount= to @guard)
@guard(client=client, category="groceries")
def buy_groceries(amount: float, items: list[str]) -> dict:
    \"\"\"Runs only if the request is auto-approved; otherwise raises LetAgentPayError.\"\"\"
    return {"items": items, "total": amount}
\`\`\`

## TypeScript SDK

\`\`\`bash
npm install letagentpay
\`\`\`

\`\`\`typescript
import { LetAgentPay } from "letagentpay";

const client = new LetAgentPay({ token: "agt_your_token" });

const result = await client.requestPurchase({
  amount: 49.99,
  category: "groceries",
  merchantName: "Whole Foods",
  description: "Weekly groceries",
});

if (result.status === "auto_approved") {
  await client.confirmPurchase(result.requestId, { success: true, actualAmount: 47.50 });
} else if (result.status === "pending") {
  console.log("Waiting for approval...");
}

const budget = await client.checkBudget();
console.log(\`Remaining: $\${budget.remaining}\`);
\`\`\`

### guard() Wrapper

\`\`\`typescript
import { guard } from "letagentpay";

const buyGroceries = guard(
  async (items: string[], total: number) => ({ items, total }),
  { token: "agt_your_token", category: "groceries" }
);
// Automatically checks policy before execution
\`\`\`

## MCP Server

For Claude Desktop, add to \`claude_desktop_config.json\`:

\`\`\`json
{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_your_token"
      }
    }
  }
}
\`\`\`

For Cursor, add to \`.cursor/mcp.json\`:

\`\`\`json
{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_your_token"
      }
    }
  }
}
\`\`\`

Available MCP tools: \`request_purchase\`, \`check_budget\`, \`list_categories\`, \`my_requests\` (status of one request by ID), \`list_requests\`, \`confirm_purchase\`, \`x402_authorize\`, \`x402_report\`, \`x402_budget\`.

## REST API (curl)

\`\`\`bash
# Create purchase request
curl -X POST ${siteUrl}/api/v1/agent-api/requests \\
  -H "Authorization: Bearer agt_your_token" \\
  -H "Content-Type: application/json" \\
  -d '{"amount": 49.99, "category": "groceries", "merchant_name": "Whole Foods"}'

# List requests (with optional status filter)
curl "${siteUrl}/api/v1/agent-api/requests?status=pending&limit=20" \\
  -H "Authorization: Bearer agt_your_token"

# Check single request status
curl ${siteUrl}/api/v1/agent-api/requests/{request_id} \\
  -H "Authorization: Bearer agt_your_token"

# Confirm purchase
curl -X POST ${siteUrl}/api/v1/agent-api/requests/{request_id}/confirm \\
  -H "Authorization: Bearer agt_your_token" \\
  -H "Content-Type: application/json" \\
  -d '{"success": true, "actual_amount": 47.50}'

# Get budget
curl ${siteUrl}/api/v1/agent-api/budget \\
  -H "Authorization: Bearer agt_your_token"
\`\`\`

## Framework Integrations

LetAgentPay integrates with popular AI agent frameworks via thin wrappers around the Python SDK:

- **LangChain** — custom BaseTool, works with any LangChain agent (see examples/langchain_tool.py)
- **OpenAI Agents SDK** — @function_tool decorator (see examples/openai_agents.py)
- **CrewAI** — CrewAI @tool decorator, supports multi-agent crews with separate budgets (see examples/crewai_agent.py)
- **Claude MCP** — zero-code integration via MCP server (see above)
- **Vercel AI SDK** — \`npm install @letagentpay/ai\` with ready-made tools for generateText/streamText
- **Google ADK** — plain Python function tools, works with Agent class (see examples/google_adk_agent.py)
- **Stripe** — governance middleware before Stripe payments (see examples/stripe_governance.py and examples/stripe_governance.ts)

Each integration follows the same pattern: wrap \`client.request_purchase()\` as a native tool for the framework.

## x402 Payment Authorization

Experimental. Agents ask LAP for authorization before making on-chain x402 payments, then report the tx hash. LAP doesn't sign or send transactions.

- Checks: agent status, allowed chains, category, per-request limit, daily/weekly/monthly limits, total budget, stablecoin depeg.
- Not applied to x402: velocity, schedule, account-level budget rules, manual approval. Every authorization that passes is \`auto_approved\`.
- Amount, recipient, network, and tx_hash are reported by the agent. LAP doesn't verify them on-chain.
- x402 settings (\`allowed_chains\`, \`allowed_domains\`, \`blocked_domains\`, \`max_per_request\`) can't be saved through the policy API yet, so defaults apply: Base and Base Sepolia, any domain.

### Base URL

\`\`\`
${siteUrl}/api/v1/x402
\`\`\`

### POST /authorize — Request Payment Authorization

Agent receives HTTP 402 from a resource and asks LAP: "can I pay?"

**Request:**
\`\`\`json
{
  "payment_requirements": {
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "50000",
    "asset": "USDC",
    "pay_to": "0xRecipient...",
    "resource": "https://api.example.com/data"
  },
  "max_amount_usd": 0.05,
  "category": "api"
}
\`\`\`

**Response (authorized):**
\`\`\`json
{
  "authorized": true,
  "authorization_id": "uuid",
  "expires_at": "2026-04-13T12:01:00Z",
  "remaining_daily_budget": 49.95,
  "remaining_monthly_budget": 499.95
}
\`\`\`

**Response (declined):**
\`\`\`json
{
  "authorized": false,
  "reason": "DAILY_BUDGET_EXCEEDED"
}
\`\`\`

Decline reasons: CHAIN_NOT_ALLOWED, DOMAIN_BLOCKED, DOMAIN_NOT_ALLOWED, CATEGORY_NOT_ALLOWED, CATEGORY_BLOCKED, AMOUNT_EXCEEDS_PER_REQUEST_LIMIT, DAILY_BUDGET_EXCEEDED, WEEKLY_BUDGET_EXCEEDED, MONTHLY_BUDGET_EXCEEDED, BUDGET_EXCEEDED, STABLECOIN_DEPEG.

### POST /report — Report Completed Transaction

After paying, agent reports tx_hash for audit.

**Request:**
\`\`\`json
{
  "authorization_id": "uuid",
  "tx_hash": "0xabc123...",
  "actual_amount_usd": 0.05
}
\`\`\`

### GET /budget — x402 Budget State

Returns x402-specific budget info including wallet addresses and allowed chains/domains.

### POST /wallets — Register Wallet

Register an agent wallet address (reference only — LAP never holds keys).

**Request:**
\`\`\`json
{
  "wallet_address": "0x1234...",
  "chain": "base",
  "wallet_provider": "coinbase"
}
\`\`\`

### POST /wallets/create — Auto-Create Wallet via CDP

Creates a wallet on Base Sepolia (testnet) in LetAgentPay's Coinbase Developer Platform project and registers it. The keys are controlled by that CDP project, not by the agent, and there is no endpoint to sign with the wallet. Requires CDP credentials on the server.

### x402 Flow

1. Agent receives HTTP 402 from resource server
2. Agent calls \`POST /x402/authorize\` — LAP checks policy → authorized/declined
3. Agent signs tx with own wallet → pays → gets resource
4. Agent calls \`POST /x402/report\` with tx_hash for audit

### Python SDK (x402)

\`\`\`python
from letagentpay import LetAgentPay

client = LetAgentPay(token="agt_your_token")

auth = client.x402.authorize(
    amount_usd=0.05,
    asset="USDC",
    network="eip155:84532",
    pay_to="0xRecipient",
    resource_url="https://api.example.com/data",
)

if auth.authorized:
    # Agent signs and pays with own wallet...
    client.x402.report(auth.authorization_id, tx_hash="0xabc123...")
\`\`\`

## Error Handling

| Status | Meaning |
|--------|---------|
| 400 | Invalid input (wrong category, currency mismatch) |
| 401 | Missing or invalid bearer token |
| 403 | Agent paused, all agents paused by account owner, or account blocked |
| 404 | Request not found |
| 422 | Validation error (missing fields, invalid types) |

## Account-Level Budget Rules

In addition to per-agent policies, account owners can set account-wide budget rules that apply across all agents:

- **Daily/Weekly/Monthly limits** — cap total spending across all agents
- **Temporal rules** — "total $100 during this 10-hour flight"
- **Day-of-week rules** — different limits for weekdays vs weekends
- **Priority system** — higher priority rules override lower ones

Even if an agent's own policy allows a purchase, it can still be rejected by account-level budget rules.

## Notifications

When a purchase request goes to \`pending\`, the account owner is notified via all configured channels:

- **Email** — notification with a link to a confirmation page with Approve / Reject buttons
- **Telegram** — bot message with inline Approve / Reject buttons
- **Browser Push** — native push notification for real-time alerts

Channels are configured in the dashboard under **Settings → Notifications**. Telegram is connected via a deep-link from the settings page.
`;

  return new Response(content, {
    headers: {
      "Content-Type": "text/plain; charset=utf-8",
      "Cache-Control": "public, max-age=3600",
    },
  });
}
