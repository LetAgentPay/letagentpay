import Link from "next/link";
import type { Metadata } from "next";
import { PublicNav } from "@/components/public-nav";
import { PublicFooter } from "@/components/public-footer";

export const metadata: Metadata = {
  title: "Spending policies for x402 agent wallets — LetAgentPay",
  description:
    "Experimental x402 authorization API: your agent asks LetAgentPay before it pays in USDC. Category and spending limits, agent budget, depeg check.",
};

export default function X402Page() {
  return (
    <div className="min-h-screen bg-background">
      <PublicNav />

      {/* Hero */}
      <section className="mx-auto max-w-4xl px-4 py-20 text-center">
        <p className="text-sm font-medium uppercase tracking-wider text-primary">
          x402 · USDC · Experimental
        </p>
        <h1 className="mt-3 text-4xl font-bold tracking-tight sm:text-5xl">
          Your agent has a wallet on x402.
          <br />
          <span className="text-muted-foreground">Who decides when it opens?</span>
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-lg text-muted-foreground">
          x402 gives agents the ability to pay servers directly with USDC.
          LetAgentPay adds a policy check the agent calls before it pays —
          categories, per-request and daily/weekly/monthly limits, depeg
          protection. Experimental: amounts are reported by the agent and not
          verified on-chain.
        </p>
        <div className="mt-10 flex flex-col items-center justify-center gap-4 sm:flex-row">
          <Link
            href="/auth/signin"
            className="rounded-md bg-primary px-6 py-3 text-sm font-medium text-primary-foreground hover:bg-primary/90"
          >
            Create Free Account
          </Link>
          <Link
            href="/developers"
            className="rounded-md border px-6 py-3 text-sm font-medium hover:bg-muted"
          >
            See x402 API
          </Link>
        </div>
        <p className="mt-6 text-xs text-muted-foreground">
          Basescan tx links · Agent-reported amounts · Test on Base Sepolia
        </p>
      </section>

      {/* Flow */}
      <section className="border-t bg-muted/50">
        <div className="mx-auto max-w-4xl px-4 py-20">
          <h2 className="text-center text-2xl font-bold sm:text-3xl">
            How a governed x402 payment flows
          </h2>
          <div className="mt-12 grid gap-6 sm:grid-cols-4">
            {[
              {
                step: "1",
                title: "Server returns 402",
                desc: "Resource server replies with 402 Payment Required and a price quote in USDC.",
              },
              {
                step: "2",
                title: "Authorize via LAP",
                desc: "Agent calls /x402/authorize with amount, network, recipient, and resource URL. LAP checks category, limits, budget, depeg.",
              },
              {
                step: "3",
                title: "Settle on-chain",
                desc: "On approval, the agent settles USDC on Base. Server verifies tx and returns the resource.",
              },
              {
                step: "4",
                title: "Report and reconcile",
                desc: "Agent reports tx_hash and, optionally, the actual amount. LAP records both as reported — nothing is checked on-chain.",
              },
            ].map((item) => (
              <div key={item.step} className="space-y-2">
                <div className="flex h-8 w-8 items-center justify-center rounded-full bg-primary text-sm font-bold text-primary-foreground">
                  {item.step}
                </div>
                <h3 className="font-semibold">{item.title}</h3>
                <p className="text-base text-muted-foreground">{item.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* Code */}
      <section className="border-t">
        <div className="mx-auto max-w-4xl px-4 py-20">
          <h2 className="text-center text-2xl font-bold sm:text-3xl">
            Two API calls, one policy
          </h2>
          <div className="mt-12 grid gap-6 lg:grid-cols-2">
            <div className="rounded-lg border bg-background p-6">
              <h3 className="font-semibold">Authorize before paying</h3>
              <pre className="mt-3 overflow-x-auto rounded bg-muted p-4 text-xs">
                <code>{`from letagentpay import LetAgentPay

client = LetAgentPay(token="agt_...")

auth = client.x402.authorize(
    amount_usd=0.50,
    asset="USDC",
    network="eip155:84532",  # Base Sepolia
    pay_to="0xRecipient...",
    resource_url="https://api.example.com/premium",
    category="api",
)

if auth.authorized:
    # settle on-chain with the agent's own wallet
    tx_hash = wallet.send_usdc(
        to="0xRecipient...",
        amount="0.50",
    )
    client.x402.report(
        authorization_id=auth.authorization_id,
        tx_hash=tx_hash,
    )
else:
    print(auth.reason)  # e.g. DAILY_BUDGET_EXCEEDED`}</code>
              </pre>
            </div>
            <div className="rounded-lg border bg-background p-6">
              <h3 className="font-semibold">Policy in plain English</h3>
              <pre className="mt-3 overflow-x-auto rounded bg-muted p-4 text-xs">
                <code>{`Only allow the "api" category.

Max $0.10 per request, $5 per day.`}</code>
              </pre>
              <p className="mt-3 text-xs text-muted-foreground">
                Claude converts this to enforceable JSON policy with
                preview and confirmation before save. The depeg check is
                built in. Chain and domain allowlists can&apos;t be configured
                yet.
              </p>
            </div>
          </div>
        </div>
      </section>

      {/* Why this and not just a wallet limit */}
      <section className="border-t bg-muted/50">
        <div className="mx-auto max-w-4xl px-4 py-20">
          <h2 className="text-center text-2xl font-bold sm:text-3xl">
            What you get on top of raw x402
          </h2>
          <div className="mt-12 grid gap-8 sm:grid-cols-2">
            {[
              {
                title: "Category and spending limits",
                desc: "Allowed and blocked categories, per-request limit, daily/weekly/monthly caps, and the agent's total budget.",
              },
              {
                title: "Depeg detection",
                desc: "Live exchange rate (Coinbase + CoinGecko). Stablecoin off peg by >1% blocks the authorization.",
              },
              {
                title: "Reported settlements",
                desc: "The agent reports tx_hash and the actual amount; the budget follows the reported amount. One tx_hash closes one authorization.",
              },
              {
                title: "Not the full engine yet",
                desc: "x402 skips velocity, schedule, account rules, and manual approval: every authorization that passes is auto-approved.",
              },
            ].map((item) => (
              <div key={item.title} className="space-y-2">
                <h3 className="font-semibold">{item.title}</h3>
                <p className="text-base text-muted-foreground">{item.desc}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      {/* CTA */}
      <section className="border-t">
        <div className="mx-auto max-w-4xl px-4 py-20 text-center">
          <h2 className="text-2xl font-bold sm:text-3xl">
            Ready to govern your x402 agent?
          </h2>
          <p className="mt-3 text-muted-foreground">
            Free during early access. Magic-link signup, no credit card. Test
            on Base Sepolia.
          </p>
          <div className="mt-8 flex flex-col items-center justify-center gap-4 sm:flex-row">
            <Link
              href="/auth/signin"
              className="rounded-md bg-primary px-8 py-3 text-sm font-medium text-primary-foreground hover:bg-primary/90"
            >
              Create Free Account
            </Link>
            <Link
              href="/developers"
              className="rounded-md border px-8 py-3 text-sm font-medium hover:bg-muted"
            >
              x402 API Reference
            </Link>
          </div>
        </div>
      </section>

      <PublicFooter />
    </div>
  );
}
