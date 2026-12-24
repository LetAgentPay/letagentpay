# letagentpay-mcp

MCP server for [LetAgentPay](https://letagentpay.com) — AI agent spending policy middleware. Works with Claude Desktop, Claude Code, Cursor, OpenClaw, and any MCP-compatible client.

## Setup

Add to your MCP client config:

```json
{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_xxx"
      }
    }
  }
}
```

Get your agent token at [letagentpay.com](https://letagentpay.com) or from your self-hosted instance.

### Self-hosted

```json
{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_xxx",
        "LETAGENTPAY_API_URL": "http://localhost:8000/api/v1"
      }
    }
  }
}
```

## Tools

### Fiat Purchases

| Tool | Description |
|------|-------------|
| `request_purchase` | Submit a purchase request for policy evaluation |
| `check_budget` | View current budget, spent, held, and remaining |
| `list_categories` | List account's custom purchase categories |
| `my_requests` | Check status of a specific purchase request |
| `list_requests` | List purchase requests with optional status filter |
| `confirm_purchase` | Confirm purchase completion (or failure) |

### x402 Crypto-Micropayments (experimental)

| Tool | Description |
|------|-------------|
| `x402_authorize` | Ask for authorization before an on-chain USDC payment |
| `x402_report` | Report a completed transaction (tx_hash for audit) |
| `x402_budget` | View x402 budget, allowed chains, wallets |

Purchase requests go through 9 deterministic policy checks: agent status, velocity (requests/minute, /hour — runaway-loop guard), category, per-request limit, schedule, daily/weekly/monthly limits, total budget. x402 authorizations run a smaller set: agent status, allowed chains (Base and Base Sepolia), category, per-request and daily/weekly/monthly limits, total budget, and stablecoin depeg protection. x402 amounts are reported by the agent and not verified on-chain.

## Environment Variables

| Variable | Required | Default |
|----------|----------|---------|
| `LETAGENTPAY_TOKEN` | Yes | — |
| `LETAGENTPAY_API_URL` | No | `https://api.letagentpay.com/api/v1` |

## SDKs

For programmatic integration without MCP:

- **Python**: `pip install letagentpay`
- **TypeScript**: `npm install letagentpay`

## Links

- [LetAgentPay](https://letagentpay.com)
- [GitHub](https://github.com/LetAgentPay/letagentpay)
- [OpenClaw Skill](https://github.com/LetAgentPay/letagentpay-openclaw)

## License

MIT
