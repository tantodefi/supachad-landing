#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# Square SANDBOX checks for plans, receipts and cancellation, straight against
# the Square API. It refuses to run against production.
#
#   square-sandbox-check.py plans     the subscription plan in wrangler.toml exists, is
#                                     active, monthly, and charges SQUARE_SUBSCRIPTION_AMOUNT
#   square-sandbox-check.py receipt   a test card payment completes with a receipt, then is
#                                     refunded in full
#   square-sandbox-check.py all
#
# Subscribe and cancel are covered by api/test/run-sandbox-e2e.sh (local Worker).
#
# Safe against the live Worker: the payment is not made through our checkout
# (no `sqorder:` mapping), so the Worker files it as an orphan and grants
# nothing: no account, credit, access grant or email results.
# Token: SQUARE_SANDBOX_ACCESS_TOKEN in ~/.nemoclaw/credentials.json, never printed.
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request
import uuid

BASE = "https://connect.squareupsandbox.com"
VERSION = "2025-01-23"
HERE = pathlib.Path(__file__).resolve().parent
TOML = (HERE.parent / "wrangler.toml").read_text()


def toml(key):
    m = re.search(rf'^{key}\s*=\s*"([^"]*)"', TOML, re.M)
    return m.group(1) if m else ""


if toml("SQUARE_ENV") != "sandbox":
    sys.exit("refusing: wrangler.toml SQUARE_ENV is not sandbox")
TOKEN = json.loads((pathlib.Path.home() / ".nemoclaw/credentials.json").read_text()).get("SQUARE_SANDBOX_ACCESS_TOKEN", "")
if not TOKEN:
    sys.exit("SQUARE_SANDBOX_ACCESS_TOKEN missing from ~/.nemoclaw/credentials.json")
LOCATION, PLAN = toml("SQUARE_LOCATION_ID"), toml("SQUARE_SUBSCRIPTION_PLAN_ID")
CURRENCY, AMOUNT = toml("SQUARE_CURRENCY"), int(toml("SQUARE_SUBSCRIPTION_AMOUNT") or 0)


def api(method, path, body=None):
    req = urllib.request.Request(
        BASE + path,
        method=method,
        data=json.dumps(body).encode() if body is not None else None,
        headers={"Authorization": f"Bearer {TOKEN}", "Square-Version": VERSION, "Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"{}")
    except urllib.error.HTTPError as e:
        errs = json.loads(e.read() or b"{}").get("errors", [])
        raise SystemExit(f"{method} {path}: HTTP {e.code} {[x.get('code') for x in errs]}") from None


results = []


def check(name, cond, detail=""):
    results.append(bool(cond))
    print(f"  {'✓' if cond else '✗'} {name}{(' — ' + detail) if detail else ''}")


def plans():
    print("plans")
    var = api("GET", f"/v2/catalog/object/{PLAN}").get("object", {})
    check("plan variation exists", var.get("type") == "SUBSCRIPTION_PLAN_VARIATION", var.get("type", "missing"))
    data = var.get("subscription_plan_variation_data", {})
    phases = data.get("phases", [])
    last = phases[-1] if phases else {}
    pricing = last.get("pricing", {})
    price = pricing.get("price_money") or pricing.get("price") or last.get("recurring_price_money") or {}
    check("not deleted", not var.get("is_deleted"))
    check("monthly", last.get("cadence") == "MONTHLY", last.get("cadence", "?"))
    check(f"charges {AMOUNT / 100:.2f} {CURRENCY}", price.get("amount") == AMOUNT and price.get("currency") == CURRENCY,
          f"{price.get('amount')} {price.get('currency')}")
    plan = api("GET", f"/v2/catalog/object/{data.get('subscription_plan_id')}").get("object", {})
    check("parent plan exists", plan.get("type") == "SUBSCRIPTION_PLAN", plan.get("subscription_plan_data", {}).get("name", ""))


def receipt():
    print("receipt")
    pay = api("POST", "/v2/payments", {
        "idempotency_key": str(uuid.uuid4()), "source_id": "cnon:card-nonce-ok", "location_id": LOCATION,
        "amount_money": {"amount": 100, "currency": CURRENCY}, "note": "sandbox receipt check",
    })["payment"]
    check("test payment completed", pay.get("status") == "COMPLETED", pay.get("status"))
    check("receipt number", bool(pay.get("receipt_number")))
    check("receipt URL", str(pay.get("receipt_url", "")).startswith("https://"))
    # Square's sandbox never serves /receipt/preview pages (404 even for old
    # payments), so the page itself is checked on the first production payment.
    print("  · receipt page: not served by the Square sandbox; check it on the first production payment")
    ref = api("POST", "/v2/refunds", {
        "idempotency_key": str(uuid.uuid4()), "payment_id": pay["id"],
        "amount_money": {"amount": 100, "currency": CURRENCY}, "reason": "sandbox receipt check",
    })["refund"]
    check("refunded in full", ref.get("status") in ("PENDING", "COMPLETED"), ref.get("status"))


steps = {"plans": [plans], "receipt": [receipt], "all": [plans, receipt]}
if len(sys.argv) != 2 or sys.argv[1] not in steps:
    sys.exit(__doc__ or "usage: square-sandbox-check.py plans|receipt|cancel|all")
for f in steps[sys.argv[1]]:
    f()
print(f"{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)
