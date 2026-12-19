// SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
// SPDX-License-Identifier: Apache-2.0
//
// Going live: with SQUARE_ENV=production, checkout stays off (503) until the
// production location, plan and webhook key are all set, so a deploy can never
// take real money that the Worker can't credit. No network.
// Run: node --test api/test/
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker from "../worker.js";

class FakeKV {
  constructor() { this.m = new Map(); }
  async get(k) { return this.m.has(k) ? this.m.get(k) : null; }
  async put(k, v) { this.m.set(k, v); }
  async delete(k) { this.m.delete(k); }
  async list() { return { keys: [], list_complete: true }; }
}

let env, fetches;
beforeEach(() => {
  fetches = [];
  env = {
    INVITES: new FakeKV(),
    SQUARE_ENV: "production",
    SQUARE_ACCESS_TOKEN: "prod-token",
    SQUARE_LOCATION_ID: "LPRODLOCATION",
    SQUARE_SUBSCRIPTION_PLAN_ID: "PRODPLANVARIATION",
    SQUARE_WEBHOOK_SIGNATURE_KEY_PROD: "prod-key",
    SQUARE_CURRENCY: "CAD",
  };
  globalThis.fetch = async (u, o) => {
    fetches.push({ url: String(u), body: o?.body ? JSON.parse(o.body) : null });
    return new Response(JSON.stringify({ payment_link: { url: "https://square.link/u/x", order_id: "o1", id: "pl1" } }));
  };
});

async function checkout(plan = "credits_1k") {
  const r = await worker.fetch(new Request("https://supachad.com/api/square/checkout", {
    method: "POST", headers: { "content-type": "application/json" },
    body: JSON.stringify({ email: "buyer@example.com", plan }),
  }), env, { waitUntil() {} });
  return { status: r.status, body: await r.json() };
}

for (const [what, change] of [
  ["the location is still a placeholder", (e) => { e.SQUARE_LOCATION_ID = "REPLACE_WITH_PRODUCTION_LOCATION_ID"; }],
  ["the plan is still a placeholder", (e) => { e.SQUARE_SUBSCRIPTION_PLAN_ID = "REPLACE_WITH_PRODUCTION_PLAN_VARIATION_ID"; }],
  ["the production webhook key is missing", (e) => { delete e.SQUARE_WEBHOOK_SIGNATURE_KEY_PROD; }],
  ["the access token is missing", (e) => { delete e.SQUARE_ACCESS_TOKEN; }],
]) {
  test(`production checkout is off when ${what}`, async () => {
    change(env);
    const r = await checkout();
    assert.equal(r.status, 503);
    assert.equal(r.body.error, "square_not_configured");
    assert.deepEqual(fetches, []);
  });
}

test("a fully configured production checkout calls live Square", async () => {
  const r = await checkout("credits_1k");
  assert.equal(r.status, 200);
  assert.equal(r.body.url, "https://square.link/u/x");
  assert.equal(fetches.length, 1);
  assert.equal(fetches[0].url, "https://connect.squareup.com/v2/online-checkout/payment-links");
  assert.equal(fetches[0].body.quick_pay.location_id, "LPRODLOCATION");
  assert.deepEqual(fetches[0].body.quick_pay.price_money, { amount: 500, currency: "CAD" });
});

test("premium checkout uses the production plan", async () => {
  const r = await checkout("premium");
  assert.equal(r.status, 200);
  assert.equal(fetches[0].body.checkout_options.subscription_plan_id, "PRODPLANVARIATION");
  assert.equal(fetches[0].body.quick_pay.price_money.amount, 1500);
});

test("sandbox checkout needs no production settings", async () => {
  env = { INVITES: new FakeKV(), SQUARE_ENV: "sandbox", SQUARE_ACCESS_TOKEN: "t", SQUARE_LOCATION_ID: "L87VN9AXAYKQG" };
  const r = await checkout("credits_1k");
  assert.equal(r.status, 200);
  assert.equal(fetches[0].url, "https://connect.squareupsandbox.com/v2/online-checkout/payment-links");
});
