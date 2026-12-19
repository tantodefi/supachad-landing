<!--
  SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
  SPDX-License-Identifier: Apache-2.0
-->
# Switching Square from sandbox to production

This branch already sets `SQUARE_ENV = "production"` in `api/wrangler.toml` and includes the
fix that stops sandbox webhooks from granting real access. Until the steps below are done,
`/api/square/checkout` answers `503 square_not_configured`, so an early deploy takes no
money it can't credit. Nothing here is live until the Worker is deployed.

Steps marked **(owner)** are done by the Square account owner. The rest can be done by
whoever runs the deploy, once the owner says go.

## 1. Square account (owner)

1. Square Dashboard: the account is fully activated for card payments in Canada
   (identity verified, bank account linked for payouts), currency CAD.
2. developer.squareup.com → the Supachad app → **Production** → Credentials: copy the
   **Production access token**. Put it in two places, without pasting it into any chat:
   - on the Mac, `~/.nemoclaw/credentials.json` as `SQUARE_PRODUCTION_ACCESS_TOKEN`
     (used by the preflight and plan scripts);
   - Cloudflare: `cd api && npx wrangler secret put SQUARE_ACCESS_TOKEN` (replaces the
     sandbox token on the live Worker; do this at deploy time, step 4).
3. Same app → **Production** → Webhooks → Add subscription:
   - URL `https://supachad.com/api/square/webhook/prod` (exactly; Square won't reuse the
     sandbox URL)
   - API version `2025-01-23`
   - events `payment.created`, `payment.updated`, `refund.created`, `refund.updated`,
     `subscription.created`, `subscription.updated`, `invoice.payment_made`, `invoice.updated`
   - copy its **signature key** → `npx wrangler secret put SQUARE_WEBHOOK_SIGNATURE_KEY_PROD`

## 2. Production ids (read-only, then one catalog write)

1. `api/scripts/square-prod-preflight.py` lists the production locations (read-only).
   Put the main location's id in `SQUARE_LOCATION_ID`.
2. `api/scripts/square-subscription-plan.sh production 1500 CAD` creates (or finds) the
   "Chad Premium" $15 CAD monthly plan **in the live Square catalog** and prints its
   variation id → `SQUARE_SUBSCRIPTION_PLAN_ID`. This writes to the owner's account, so
   run it only on their yes.
3. Run the preflight again: it must end with `READY`.

## 3. Before deploying

- `node --test api/test/*.test.mjs` passes.
- `api/test/run-sandbox-e2e.sh` still runs against sandbox (it overrides the env locally).
- `api/scripts/test-account.py reset` refuses once the Worker is on production. That is
  on purpose: it would delete live records.

## 4. Deploy (owner's go)

Merge into `main`, then `cd api && npx wrangler deploy` and set the two secrets from
step 1 if they aren't set yet. `npx wrangler secret list` shows names only; it must list
`SQUARE_ACCESS_TOKEN` and `SQUARE_WEBHOOK_SIGNATURE_KEY_PROD`.

## 5. First real payment and refund (owner pays)

1. supachad.com → Get started → **Credits** (1,000 for $5 CAD) with a plus-alias of an
   inbox the owner reads, e.g. `you+live1@…`, and the owner's own card.
2. Within ~10 s: "Welcome to Chad" email; `GET /api/credits/<email>` (with the
   `X-Admin-Secret` header) shows 1,000 credits, the D1 `square_payments` table has one
   `paid` row, and sign-in at chad.supachad.com works.
3. Square Dashboard → Transactions → that payment → **Refund** in full.
4. Within ~10 s the row is `refunded` and the 1,000 credits are gone.
5. If a payment shows in Square but nothing was credited: the webhook URL or signature key
   doesn't match (Square → Webhooks → the subscription's event logs show the 400), or the
   order mapping expired (KV `sqorphan:<payment id>` is kept for a manual look).
6. Premium (optional): subscribe with another alias, check "Welcome to Chad Premium",
   then cancel the subscription and refund its first invoice in the Square Dashboard.

## Rolling back to sandbox

Set `SQUARE_ENV = "sandbox"`, the sandbox location and plan ids (noted in
`api/wrangler.toml`), `wrangler secret put SQUARE_ACCESS_TOKEN` with the sandbox token, and
redeploy. Production webhooks can stay subscribed; with a sandbox token they find no
matching orders.
