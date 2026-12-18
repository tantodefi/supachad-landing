// SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
// SPDX-License-Identifier: Apache-2.0
//
// Square webhooks: the deployed Worker ignores sandbox events unless
// SQUARE_SANDBOX_WEBHOOKS=accept (set only by the local e2e). No network.
// Run: node --test api/test/
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import { createHmac } from "node:crypto";
import worker from "../worker.js";

class FakeKV {
  constructor() { this.m = new Map(); this.writes = 0; }
  async get(k) { return this.m.has(k) ? this.m.get(k) : null; }
  async put(k, v) { this.writes++; this.m.set(k, v); }
  async delete(k) { this.m.delete(k); }
  async list() { return { keys: [], list_complete: true }; }
}

const SANDBOX_KEY = "sandbox-key", PROD_KEY = "prod-key";
let env, fetches;
beforeEach(() => {
  fetches = [];
  env = { INVITES: new FakeKV(), SQUARE_WEBHOOK_SIGNATURE_KEY: SANDBOX_KEY, SQUARE_WEBHOOK_SIGNATURE_KEY_PROD: PROD_KEY };
  globalThis.fetch = async (u) => { fetches.push(String(u)); return new Response("{}"); };
});

const sign = (key, url, raw) => createHmac("sha256", key).update(url + raw).digest("base64");
async function hook(path, evt, key) {
  const url = `https://supachad.com${path}`, raw = JSON.stringify(evt);
  const r = await worker.fetch(new Request(url, {
    method: "POST", body: raw,
    headers: { "content-type": "application/json", "x-square-hmacsha256-signature": sign(key, url, raw) },
  }), env, { waitUntil() {} });
  return { status: r.status, body: await r.json() };
}
const paid = { type: "payment.updated", data: { object: { payment: { id: "p1", status: "COMPLETED", order_id: "o1" } } } };
const sub = { type: "subscription.created", data: { object: { subscription: { id: "s1" } } } };

test("a signed sandbox payment is acknowledged and changes nothing", async () => {
  const r = await hook("/api/square/webhook", paid, SANDBOX_KEY);
  assert.equal(r.status, 200);
  assert.deepEqual(r.body, { ok: true, ignored: "sandbox:payment.updated" });
  assert.equal(env.INVITES.writes, 0);
  assert.deepEqual(fetches, []);
});

test("a sandbox subscription does not reach Square or grant premium", async () => {
  const r = await hook("/api/square/webhook", sub, SANDBOX_KEY);
  assert.equal(r.body.ignored, "sandbox:subscription.created");
  assert.deepEqual(fetches, []);
  assert.equal(env.INVITES.writes, 0);
});

test("a bad sandbox signature is still rejected", async () => {
  const r = await hook("/api/square/webhook", paid, "wrong");
  assert.equal(r.status, 400);
  assert.equal(r.body.error, "bad_signature");
});

test("SQUARE_SANDBOX_WEBHOOKS=accept lets the local e2e handle sandbox events", async () => {
  env.SQUARE_SANDBOX_WEBHOOKS = "accept";
  const r = await hook("/api/square/webhook", { type: "payment.updated", data: { object: { payment: { status: "PENDING" } } } }, SANDBOX_KEY);
  assert.deepEqual(r.body, { ok: true, ignored: "payment.updated:PENDING" });
});

test("production events are still handled", async () => {
  const r = await hook("/api/square/webhook/prod", { type: "payment.updated", data: { object: { payment: { status: "PENDING" } } } }, PROD_KEY);
  assert.equal(r.status, 200);
  assert.deepEqual(r.body, { ok: true, ignored: "payment.updated:PENDING" });
});
