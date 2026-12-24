import Link from "next/link";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { ApiEndpoints } from "@/components/api-endpoints";
import { PublicNav } from "@/components/public-nav";
import { PlaygroundSection } from "@/components/playground-link";
import { PublicFooter } from "@/components/public-footer";

export default function DevelopersPage() {
  return (
    <div className="min-h-screen bg-background">
      <PublicNav />

      <div className="mx-auto max-w-4xl px-4 py-12">
        <h1 className="text-3xl font-bold">Developer Documentation</h1>
        <p className="mt-2 text-muted-foreground">
          Integrate LetAgentPay with your AI agents in minutes.
        </p>

        {/* Quick Start */}
        <section className="mt-12">
          <h2 className="text-2xl font-bold">Quick Start</h2>
          <ol className="mt-4 list-inside list-decimal space-y-3 text-base">
            <li>
              <Link href="/auth/signin" className="underline">
                Sign up
              </Link>{" "}
              with your email (magic link, no password)
            </li>
            <li>
              Create an agent in the dashboard and get your Bearer token (
              <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                agt_...
              </code>
              )
            </li>
            <li>Choose your integration method below and start sending requests</li>
          </ol>
          <PlaygroundSection />
        </section>

        {/* Authentication */}
        <section className="mt-12">
          <h2 className="text-2xl font-bold">Authentication</h2>
          <p className="mt-2 text-base text-muted-foreground">
            All Agent API endpoints use Bearer token authentication:
          </p>
          <pre className="mt-3 overflow-x-auto rounded-lg bg-muted p-4 text-sm">
            <code>Authorization: Bearer agt_your_token_here</code>
          </pre>
        </section>

        {/* Integration Methods */}
        <section className="mt-12">
          <h2 className="text-2xl font-bold">Integration</h2>
          <Tabs defaultValue="sdk" className="mt-4">
            <TabsList>
              <TabsTrigger value="sdk">Python SDK</TabsTrigger>
              <TabsTrigger value="mcp">MCP Server</TabsTrigger>
              <TabsTrigger value="rest">REST API</TabsTrigger>
              <TabsTrigger value="x402">x402</TabsTrigger>
            </TabsList>

            <TabsContent value="sdk" className="mt-4 space-y-4">
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`pip install letagentpay`}</code>
              </pre>
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`import time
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
    print(f"Rejected: {result.policy_check}")`}</code>
              </pre>

              <h3 className="font-semibold">Decorator Pattern</h3>
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`from letagentpay import LetAgentPay, guard

client = LetAgentPay(token="agt_your_token")

# Runs only if auto-approved; otherwise raises LetAgentPayError.
# The amount comes from the first argument (or pass amount= to @guard).
@guard(client=client, category="groceries")
def buy_groceries(amount: float, items: list[str]) -> dict:
    return {"items": items, "total": amount}`}</code>
              </pre>
            </TabsContent>

            <TabsContent value="mcp" className="mt-4 space-y-4">
              <h3 className="font-semibold">Claude Desktop</h3>
              <p className="text-base text-muted-foreground">
                Add to{" "}
                <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                  claude_desktop_config.json
                </code>
                :
              </p>
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_your_token"
      }
    }
  }
}`}</code>
              </pre>

              <h3 className="font-semibold">Cursor</h3>
              <p className="text-base text-muted-foreground">
                Add to{" "}
                <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
                  .cursor/mcp.json
                </code>
                :
              </p>
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`{
  "mcpServers": {
    "letagentpay": {
      "command": "npx",
      "args": ["-y", "letagentpay-mcp"],
      "env": {
        "LETAGENTPAY_TOKEN": "agt_your_token"
      }
    }
  }
}`}</code>
              </pre>

              <p className="text-base text-muted-foreground">
                Available tools:{" "}
                <code className="text-xs">request_purchase</code>,{" "}
                <code className="text-xs">my_requests</code>,{" "}
                <code className="text-xs">list_requests</code>,{" "}
                <code className="text-xs">confirm_purchase</code>,{" "}
                <code className="text-xs">check_budget</code>,{" "}
                <code className="text-xs">list_categories</code>,{" "}
                <code className="text-xs">x402_authorize</code>,{" "}
                <code className="text-xs">x402_report</code>,{" "}
                <code className="text-xs">x402_budget</code>
              </p>
            </TabsContent>

            <TabsContent value="rest" className="mt-4 space-y-4">
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`# Create purchase request
curl -X POST https://letagentpay.com/api/v1/agent-api/requests \\
  -H "Authorization: Bearer agt_your_token" \\
  -H "Content-Type: application/json" \\
  -d '{"amount": 49.99, "category": "groceries", "merchant_name": "Whole Foods"}'

# Check status
curl https://letagentpay.com/api/v1/agent-api/requests/{request_id} \\
  -H "Authorization: Bearer agt_your_token"

# Confirm purchase
curl -X POST https://letagentpay.com/api/v1/agent-api/requests/{request_id}/confirm \\
  -H "Authorization: Bearer agt_your_token" \\
  -H "Content-Type: application/json" \\
  -d '{"success": true, "actual_amount": 47.50}'

# Get budget
curl https://letagentpay.com/api/v1/agent-api/budget \\
  -H "Authorization: Bearer agt_your_token"`}</code>
              </pre>
            </TabsContent>

            <TabsContent value="x402" className="mt-4 space-y-4">
              <p className="text-base text-muted-foreground">
                For on-chain crypto-micropayments (USDC on Base), agents use the x402 API.
                LetAgentPay authorizes — the agent pays from its own wallet. Experimental: x402 skips
                velocity, schedule, account rules, and manual approval, and amounts are reported by the
                agent, not verified on-chain.
              </p>
              <pre className="overflow-x-auto rounded-lg bg-muted p-4 text-sm">
                <code>{`from letagentpay import LetAgentPay

client = LetAgentPay(token="agt_your_token")

# Agent gets HTTP 402 from a resource — ask LAP for authorization
auth = client.x402.authorize(
    amount_usd=0.05,
    asset="USDC",
    network="eip155:84532",      # Base Sepolia
    pay_to="0xMerchant...",
    resource_url="https://api.example.com/data",
    category="api",
)

if auth.authorized:
    # Agent signs tx with its OWN wallet, then reports
    client.x402.report(
        authorization_id=auth.authorization_id,
        tx_hash="0xabc123...",
    )
else:
    print(f"Declined: {auth.reason}")
    # DAILY_BUDGET_EXCEEDED, CATEGORY_NOT_ALLOWED, CHAIN_NOT_ALLOWED...`}</code>
              </pre>
              <p className="text-sm text-muted-foreground">
                x402 endpoints: <code className="text-xs">POST /x402/authorize</code>,{" "}
                <code className="text-xs">POST /x402/report</code>,{" "}
                <code className="text-xs">GET /x402/budget</code>,{" "}
                <code className="text-xs">POST /x402/wallets</code>.{" "}
                MCP tools: <code className="text-xs">x402_authorize</code>,{" "}
                <code className="text-xs">x402_report</code>,{" "}
                <code className="text-xs">x402_budget</code>.
              </p>
            </TabsContent>
          </Tabs>
        </section>

        {/* Framework Integrations */}
        <section className="mt-12">
          <h2 className="text-2xl font-bold">Framework Integrations</h2>
          <p className="mt-2 text-base text-muted-foreground">
            LetAgentPay works with popular AI agent frameworks. Each integration
            wraps the Python SDK as a native tool for the framework.
          </p>
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            <div className="rounded-lg border p-4">
              <h3 className="font-semibold">LangChain</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                Custom <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs">BaseTool</code> for
                any LangChain agent. Copy it from the example — there&apos;s no separate package.
              </p>
              <pre className="mt-2 overflow-x-auto rounded bg-muted p-3 text-xs">
                <code>{`class LetAgentPayTool(BaseTool):
    name: str = "request_purchase"

    def _run(self, amount, category, ...):
        return client.request_purchase(...)`}</code>
              </pre>
              <a
                href="https://github.com/LetAgentPay/letagentpay/blob/main/examples/langchain_tool.py"
                className="mt-2 inline-block text-xs text-primary underline"
                target="_blank"
                rel="noopener noreferrer"
              >
                Full example
              </a>
            </div>
            <div className="rounded-lg border p-4">
              <h3 className="font-semibold">OpenAI Agents SDK</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                Function tool with <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs">@function_tool</code>.
              </p>
              <pre className="mt-2 overflow-x-auto rounded bg-muted p-3 text-xs">
                <code>{`@function_tool
def request_purchase(amount, category, ...):
    return client.request_purchase(...)`}</code>
              </pre>
              <a
                href="https://github.com/LetAgentPay/letagentpay/blob/main/examples/openai_agents.py"
                className="mt-2 inline-block text-xs text-primary underline"
                target="_blank"
                rel="noopener noreferrer"
              >
                Full example
              </a>
            </div>
            <div className="rounded-lg border p-4">
              <h3 className="font-semibold">CrewAI</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                CrewAI tool with <code className="rounded bg-muted px-1 py-0.5 font-mono text-xs">@tool</code> decorator.
              </p>
              <pre className="mt-2 overflow-x-auto rounded bg-muted p-3 text-xs">
                <code>{`@tool("Request Purchase")
def request_purchase(amount, category, ...):
    return client.request_purchase(...)`}</code>
              </pre>
              <a
                href="https://github.com/LetAgentPay/letagentpay/blob/main/examples/crewai_agent.py"
                className="mt-2 inline-block text-xs text-primary underline"
                target="_blank"
                rel="noopener noreferrer"
              >
                Full example
              </a>
            </div>
            <div className="rounded-lg border p-4">
              <h3 className="font-semibold">Claude MCP</h3>
              <p className="mt-1 text-sm text-muted-foreground">
                Zero-code integration via MCP server.
              </p>
              <pre className="mt-2 overflow-x-auto rounded bg-muted p-3 text-xs">
                <code>{`"letagentpay": {
  "command": "npx",
  "args": ["-y", "letagentpay-mcp"],
  "env": {"LETAGENTPAY_TOKEN": "agt_..."}
}`}</code>
              </pre>
              <a
                href="https://github.com/LetAgentPay/letagentpay/blob/main/docs/mcp_server.md"
                className="mt-2 inline-block text-xs text-primary underline"
                target="_blank"
                rel="noopener noreferrer"
              >
                Full guide
              </a>
            </div>
          </div>
        </section>

        {/* API Reference */}
        <section className="mt-12">
          <div className="flex items-baseline justify-between gap-4">
            <h2 className="text-2xl font-bold">API Reference</h2>
            <a
              href="/openapi.yaml"
              className="text-sm text-primary underline hover:no-underline"
            >
              OpenAPI spec
            </a>
          </div>
          <p className="mt-2 text-base text-muted-foreground">
            Base URL:{" "}
            <code className="rounded bg-muted px-1.5 py-0.5 font-mono text-xs">
              https://letagentpay.com/api/v1/agent-api
            </code>
          </p>
          <div className="mt-4">
            <ApiEndpoints />
          </div>
        </section>

        {/* Request Lifecycle */}
        <section className="mt-12">
          <h2 className="text-2xl font-bold">Request Lifecycle</h2>
          <ol className="mt-4 list-inside list-decimal space-y-2 text-base text-muted-foreground">
            <li>Agent sends POST /requests with amount, category, description</li>
            <li>
              Policy engine runs 9 checks: status, velocity, category, per-request
              limit, schedule, daily/weekly/monthly limits, budget; then account
              budget rules
            </li>
            <li>
              All checks pass + auto-approve criteria met → <strong>auto_approved</strong>
            </li>
            <li>
              All checks pass, no auto-approve → <strong>pending</strong> (human reviews)
            </li>
            <li>
              Any check fails → <strong>rejected</strong> (with detailed explanation)
            </li>
            <li>Pending requests expire if not reviewed in time (30 minutes by default, set per account)</li>
            <li>After approval, agent confirms with POST /requests/{"{id}"}/confirm</li>
          </ol>
        </section>

        {/* Machine-readable links */}
        <section className="mt-12 border-t pt-8">
          <h2 className="text-lg font-semibold">Machine-Readable Resources</h2>
          <ul className="mt-3 space-y-1 text-sm">
            <li>
              <a
                href="/llms.txt"
                className="text-primary underline hover:no-underline"
              >
                /llms.txt
              </a>{" "}
              — Brief overview for LLMs
            </li>
            <li>
              <a
                href="/llms-full.txt"
                className="text-primary underline hover:no-underline"
              >
                /llms-full.txt
              </a>{" "}
              — Full API reference for LLMs
            </li>
            <li>
              <a
                href="/openapi.yaml"
                className="text-primary underline hover:no-underline"
              >
                /openapi.yaml
              </a>{" "}
              — OpenAPI 3.1 specification
            </li>
          </ul>
        </section>
      </div>

      <PublicFooter />
    </div>
  );
}
