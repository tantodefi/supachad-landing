#!/usr/bin/env python3
# SPDX-FileCopyrightText: Copyright (c) 2026 NVIDIA CORPORATION & AFFILIATES. All rights reserved.
# SPDX-License-Identifier: Apache-2.0
#
# READ-ONLY check of the Square PRODUCTION account before (and right after)
# switching the Worker live. It only lists and reads; it never creates, changes
# or charges anything, and it prints no token or key.
#
#   1. the account and its country/currency
#   2. locations: the one in api/wrangler.toml exists, is ACTIVE, CAD, can take cards
#   3. the premium plan variation in api/wrangler.toml: monthly, same price + currency
#   4. a webhook subscription to https://supachad.com/api/square/webhook/prod
#      that is enabled and sends every event the Worker handles
#
# Usage: api/scripts/square-prod-preflight.py
#   Token: SQUARE_PRODUCTION_ACCESS_TOKEN from the env or ~/.nemoclaw/credentials.json
#   Exit 0 when everything checks out, 1 otherwise.
import json
import os
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

BASE = "https://connect.squareup.com"
WEBHOOK_URL = "https://supachad.com/api/square/webhook/prod"
EVENTS = {
    "payment.created", "payment.updated", "refund.created", "refund.updated",
    "subscription.created", "subscription.updated", "invoice.payment_made", "invoice.updated",
}
API_DIR = Path(__file__).resolve().parent.parent


def token():
    tok = os.environ.get("SQUARE_PRODUCTION_ACCESS_TOKEN")
    if tok:
        return tok
    try:
        return json.loads((Path.home() / ".nemoclaw/credentials.json").read_text())["SQUARE_PRODUCTION_ACCESS_TOKEN"]
    except (OSError, KeyError, ValueError):
        sys.exit("no SQUARE_PRODUCTION_ACCESS_TOKEN in the env or ~/.nemoclaw/credentials.json")


def toml_var(text, name):
    m = re.search(rf'^\s*{name}\s*=\s*"([^"]*)"', text, re.M)
    return m.group(1) if m else None


TOK = token()


def get(path):
    req = urllib.request.Request(BASE + path, headers={"Authorization": f"Bearer {TOK}", "Square-Version": "2025-01-23"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read())
    except urllib.error.HTTPError as e:
        body = e.read().decode(errors="replace")[:300]
        return {"_error": f"{e.code} {body}"}


problems = []


def check(ok, what, detail=""):
    print(f"{'OK  ' if ok else 'FAIL'} {what}{(' - ' + detail) if detail else ''}")
    if not ok:
        problems.append(what)


toml = (API_DIR / "wrangler.toml").read_text()
want_env = toml_var(toml, "SQUARE_ENV")
want_loc = toml_var(toml, "SQUARE_LOCATION_ID") or ""
want_plan = toml_var(toml, "SQUARE_SUBSCRIPTION_PLAN_ID") or ""
want_cur = toml_var(toml, "SQUARE_CURRENCY") or "CAD"
want_amt = int(toml_var(toml, "SQUARE_SUBSCRIPTION_AMOUNT") or 1500)
check(want_env == "production", "wrangler.toml SQUARE_ENV is production", str(want_env))

me = get("/v2/merchants/me")
m = me.get("merchant") or {}
check(bool(m), "production token works", me.get("_error", ""))
if m:
    print(f"     account: {m.get('business_name')} ({m.get('country')}, {m.get('currency')}, {m.get('status')})")
    check(m.get("status") == "ACTIVE", "account is ACTIVE", str(m.get("status")))
    check(m.get("currency") == want_cur, f"account currency is {want_cur}", str(m.get("currency")))

locs = get("/v2/locations").get("locations", [])
for loc in locs:
    print(f"     location {loc['id']}: {loc.get('name')} {loc.get('status')} {loc.get('currency')} {','.join(loc.get('capabilities', []))}")
placeholder = (not want_loc) or want_loc.startswith("REPLACE_")
check(not placeholder, "wrangler.toml has a real SQUARE_LOCATION_ID", want_loc)
loc = next((x for x in locs if x["id"] == want_loc), None)
if not placeholder:
    check(loc is not None, "SQUARE_LOCATION_ID is a location in this account", want_loc)
if loc:
    check(loc.get("status") == "ACTIVE", "location is ACTIVE", str(loc.get("status")))
    check(loc.get("currency") == want_cur, f"location currency is {want_cur}", str(loc.get("currency")))
    cards = "CREDIT_CARD_PROCESSING" in loc.get("capabilities", [])
    check(cards, "location can take card payments", "" if cards else "finish Square account activation (identity + bank)")

if not want_plan or want_plan.startswith("REPLACE_"):
    check(False, "wrangler.toml has a real SQUARE_SUBSCRIPTION_PLAN_ID", want_plan)
else:
    obj = get(f"/v2/catalog/object/{want_plan}").get("object") or {}
    d = obj.get("subscription_plan_variation_data") or {}
    check(obj.get("type") == "SUBSCRIPTION_PLAN_VARIATION", "plan variation exists", want_plan)
    if d:
        ph = (d.get("phases") or [{}])[0]
        price = (ph.get("pricing") or {}).get("price_money") or ph.get("recurring_price_money") or {}
        check(ph.get("cadence") == "MONTHLY", "plan is monthly", str(ph.get("cadence")))
        check(price.get("amount") == want_amt and price.get("currency") == want_cur,
              f"plan price is {want_amt} {want_cur} (SQUARE_SUBSCRIPTION_AMOUNT)", json.dumps(price))

subs = get("/v2/webhooks/subscriptions")
if "_error" in subs:
    check(False, "webhook subscriptions readable", subs["_error"])
else:
    hit = [s for s in subs.get("subscriptions", []) if s.get("notification_url") == WEBHOOK_URL]
    check(len(hit) == 1, f"one webhook subscription to {WEBHOOK_URL}", f"found {len(hit)}")
    if hit:
        s = hit[0]
        check(s.get("enabled") is True, "webhook subscription is enabled")
        missing = sorted(EVENTS - set(s.get("event_types", [])))
        check(not missing, "webhook sends every event the Worker handles", ", ".join(missing))

print()
print("READY" if not problems else f"NOT READY: {len(problems)} problem(s)")
sys.exit(0 if not problems else 1)
