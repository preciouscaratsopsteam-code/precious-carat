#!/usr/bin/env python3
"""Send an OpenAI Ads Conversions API "order_created" for every GoKwik order, with a weighted value.

Orders are placed inside GoKwik's checkout, where the OpenAI pixel does not run, so no
order_created reaches OpenAI Ads from the browser. This job reads new orders from the Admin API
and posts each one to the Conversions API, then tags the order `oai-capi-sent`.

The value tells OpenAI what an order is worth to us: a fully prepaid order (UPI, card, Snapmint)
is sent at its total, an order with cash still to collect on delivery (COD, partial COD) at
OPENAI_COD_VALUE_WEIGHT (0.7) of it. Which order is which is decided by the same rule as the
Meta Purchase (payment_kind in ../meta-capi/meta_capi_sync.py); only the weight differs.

It runs inside the Meta purchase workflow (.github/workflows/meta-capi.yml), which looks for new
orders every few minutes. Nothing is sent until the repository variable OPENAI_CAPI_START holds
the switch-on time and the secret OPENAI_CAPI_KEY holds the conversion key: README.md.
Standard library only.

  openai_capi_sync.py check                    Shopify access + the OpenAI key (a made-up event,
                                               validate_only: nothing is stored)
  openai_capi_sync.py sync [--dry-run] [--validate] [--verbose] [--since ISO] [--show]
                                               send orders placed after the switch-on time
  openai_capi_sync.py send --order "#1164" [--dry-run] [--validate] [--show] [--force]
                                               send one order (verification)

--dry-run builds the events and counts them; nothing leaves this machine. --validate posts each
event with validate_only: OpenAI checks it and stores nothing, and the order is not tagged.

Credentials (environment, or .env at the repo root): SHOPIFY_SHOP, SHOPIFY_CLIENT_ID +
SHOPIFY_CLIENT_SECRET (as for the Meta job), OPENAI_CAPI_KEY (Ads Manager > Conversions >
Conversion keys). OPENAI_PIXEL_ID overrides the pixel below.
"""
import argparse
import datetime as dt
import ipaddress
import json
import os
import re
import string
import sys
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "meta-capi"))
import meta_capi_sync as base  # noqa: E402  Shopify access and the payment rule: one copy for both ad platforms

ENDPOINT = "https://bzr.openai.com/v1/events"
PIXEL_ID = "KsuZ4be3mKakGLLBexox2n"          # the pixel layout/theme.liquid loads; public by nature
TAG = "oai-capi-sent"
SOURCE = "preciouscarats-order-sync"         # integration_source: shown per event in Ads Manager
# OpenAI's edge answers 403 "error code: 1010" to Python-urllib's own user agent
USER_AGENT = "preciouscarats-order-sync/1.0 (+https://www.preciouscarats.com)"
COD_VALUE_WEIGHT = 0.7                       # share of a COD / partial-COD total sent as the value; OPENAI_COD_VALUE_WEIGHT overrides
# OpenAI rejects a timestamp older than 7 days; stop a little short of that
MAX_AGE = dt.timedelta(days=7) - dt.timedelta(minutes=30)
MAX_LIST = 3                                 # more than three values in one user list is an HTTP 400


# ----------------------------------------------------------------- payload
def norm_name(raw):
    """Lowercase, no whitespace, no ASCII punctuation; other characters stay (O'Connor -> oconnor, José -> josé)."""
    s = re.sub(r"\s+", "", (raw or "").lower())
    return s.translate(str.maketrans("", "", string.punctuation))


def uniq(values):
    out = []
    for v in values:
        if v and v not in out:
            out.append(v)
    return out[:MAX_LIST]


def valid_ip(raw):
    """One valid IPv4 / IPv6 address or nothing: a bad value would get the whole event refused."""
    first = (raw or "").split(",")[0].strip()
    try:
        return str(ipaddress.ip_address(first))
    except ValueError:
        return ""


def click_id(order):
    """The ChatGPT ad click (oppref). The theme copies the pixel's cookie onto the cart; GoKwik's
    Buy Now skips the cart, so the page address GoKwik recorded is the second place to look."""
    saved = base.attr(order, "_oaiq_oppref")
    if saved:
        return saved
    query = urllib.parse.urlsplit(base.attr(order, "full_url")).query
    return (urllib.parse.parse_qs(query).get("oppref") or [""])[0].strip()


def cod_weight():
    raw = base.env("OPENAI_COD_VALUE_WEIGHT")
    if not raw:
        return COD_VALUE_WEIGHT
    try:
        weight = float(raw)
    except ValueError:
        sys.exit(f"OPENAI_COD_VALUE_WEIGHT must be a number, got {raw!r}")
    if not 0 < weight <= 1:
        sys.exit(f"OPENAI_COD_VALUE_WEIGHT must be above 0 and at most 1, got {raw!r}")
    return weight


def minor(amount):
    """Rupees -> paise: OpenAI takes whole minor units."""
    return int(round(float(amount or 0) * 100))


def build_event(order, weight=COD_VALUE_WEIGHT):
    created = dt.datetime.fromisoformat(order["createdAt"].replace("Z", "+00:00"))
    ship = order.get("shippingAddress") or {}
    bill = order.get("billingAddress") or {}
    cust = order.get("customer") or {}
    country = (ship.get("countryCodeV2") or bill.get("countryCodeV2") or "IN").upper()
    currency = order.get("currencyCode") or "INR"

    emails = uniq((e or "").strip().lower() for e in (order.get("email"), cust.get("email")))
    phones = uniq(base.norm_phone(p, country.lower())
                  for p in (order.get("phone"), ship.get("phone"), bill.get("phone"), cust.get("phone")))
    first = norm_name(cust.get("firstName") or ship.get("firstName"))
    last = norm_name(cust.get("lastName") or ship.get("lastName"))
    city = (ship.get("city") or bill.get("city") or "").strip()[:128]
    region = (ship.get("province") or bill.get("province") or "").strip()[:128]
    postal = re.sub(r"[^A-Za-z0-9 \-]", "", ship.get("zip") or bill.get("zip") or "").strip()[:32]
    ip = valid_ip(base.attr(order, "customer_ip"))
    agent = base.attr(order, "user_agent")
    browser_ref = base.attr(order, "_oaiq_obref")
    oppref = click_id(order)

    # Hashed after normalising the way OpenAI's Conversions API page says; places go unhashed.
    user = {}
    if emails: user["emails_sha256"] = [base.sha(e) for e in emails]
    if phones: user["phone_numbers_sha256"] = [base.sha(p) for p in phones]
    if cust.get("legacyResourceId"): user["external_ids_sha256"] = [base.sha(str(cust["legacyResourceId"]).strip())]
    if first: user["first_names_sha256"] = [base.sha(first)]
    if last: user["last_names_sha256"] = [base.sha(last)]
    if city: user["cities"] = [city]
    if region: user["regions"] = [region]
    if postal: user["postal_codes"] = [postal]
    user["countries"] = [country]
    if ip: user["ip_address"] = ip
    if agent: user["user_agent"] = agent
    if browser_ref: user["obref"] = browser_ref

    contents = []
    for li in (order.get("lineItems") or {}).get("nodes") or []:
        if any(a["key"] == "_fee_line" for a in li.get("customAttributes") or []):
            continue
        # The product feed and the pixel's contents_viewed both key an item on its SKU.
        variant_id = (li.get("variant") or {}).get("legacyResourceId")
        unit = ((li.get("discountedUnitPriceSet") or li.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount")
        contents.append({
            "id": li.get("sku") or (str(variant_id) if variant_id else (li.get("title") or "unknown")),
            "name": li.get("title") or "",
            "content_type": "product",
            "quantity": int(li.get("quantity") or 1),
            "amount": minor(unit),              # what the buyer was charged per unit: never weighted
            "currency": currency,
        })

    event = {
        # The same id on every attempt: OpenAI keeps the first event with it and ignores the rest.
        "id": f"order_{order['legacyResourceId']}",
        "type": "order_created",
        "timestamp_ms": int(created.timestamp()) * 1000,
        "action_source": "web",
        "source_url": base.page_url(base.attr(order, "full_url")),
        "user": user,
        "data": {
            "type": "contents",
            # Weighted order total, in paise.
            "amount": minor(float(order["totalPriceSet"]["shopMoney"]["amount"]) * base.value_weight(order, weight)),
            "currency": currency,
            "contents": contents,
        },
    }
    if oppref:
        event["oppref"] = oppref
    return event


def eligible(order, now):
    created = dt.datetime.fromisoformat(order["createdAt"].replace("Z", "+00:00"))
    if order.get("test"): return "test order"
    if order.get("sourceName") != base.GOKWIK_APP_ID: return "not a GoKwik order"
    if float(order["totalPriceSet"]["shopMoney"]["amount"]) <= 0: return "zero total"
    if order.get("cancelledAt"): return "cancelled"
    if TAG in (order.get("tags") or []): return "already sent"
    # GoKwik's payment attributes and tags may arrive just after the order: same wait as the Meta job.
    if now - created < dt.timedelta(seconds=base.SETTLE_SECONDS): return "placed in the last 2 minutes"
    if now - created > MAX_AGE: return "older than 7 days"
    return None


# ------------------------------------------------------------------- OpenAI
def openai_send(event, validate=False):
    """(status, body). 2xx means OpenAI took the event (or, with validate, would have)."""
    key = base.env("OPENAI_CAPI_KEY")
    if not key:
        sys.exit("OPENAI_CAPI_KEY missing (Ads Manager > Conversions > Conversion keys)")
    pixel = base.env("OPENAI_PIXEL_ID") or PIXEL_ID
    payload = {"validate_only": bool(validate), "integration_source": SOURCE, "events": [event]}
    req = urllib.request.Request(f"{ENDPOINT}?pid={urllib.parse.quote(pixel)}", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "User-Agent": USER_AGENT})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except (urllib.error.URLError, TimeoutError) as e:      # not sent, not tagged: the next look tries again
        return 0, str(e)


def accepted(status, body):
    if not 200 <= status < 300:
        return False
    try:
        return json.loads(body).get("accepted_events", 1) > 0       # {"accepted_events": 1} when the body says
    except (ValueError, AttributeError, TypeError):
        return True


def tag_order(order_gid):
    d = base.shopify("mutation($id: ID!, $tags: [String!]!) { tagsAdd(id: $id, tags: $tags) { userErrors { message } } }",
                     {"id": order_gid, "tags": [TAG]})
    errs = d["tagsAdd"]["userErrors"]
    if errs:
        raise RuntimeError("tagsAdd: " + json.dumps(errs))


# ----------------------------------------------------------------- commands
def log(msg):
    base.log("openai: " + msg)


def process(orders, args, now, weight):
    """Send what is eligible. Order numbers, amounts and OpenAI's answers are only printed with
    --verbose: this repository is public, and so are its Actions logs."""
    totals = dict(sent=0, would_send=0, validated=0, skipped=0, failed=0)
    kinds, reasons = {}, {}
    for o in orders:
        why = eligible(o, now)
        if why:
            totals["skipped"] += 1
            reasons[why] = reasons.get(why, 0) + 1
            if args.verbose:
                log(f"skip {o['name']}: {why}")
            continue
        kind = base.payment_kind(o)
        ev = build_event(o, weight)
        total = float(o["totalPriceSet"]["shopMoney"]["amount"])
        desc = (f"{o['name']} {base.KIND_LABEL[kind]} total ₹{total:.0f} sent as ₹{ev['data']['amount'] / 100:.0f} "
                f"items={len(ev['data']['contents'])} match={','.join(k for k in ev['user'] if k != 'countries')}"
                f"{' click-id' if ev.get('oppref') else ''}")
        if args.show:
            print(json.dumps(ev, indent=2, ensure_ascii=False))
        if args.dry_run and not args.validate:
            totals["would_send"] += 1
            kinds[kind] = kinds.get(kind, 0) + 1
            if args.verbose:
                log(f"DRY-RUN would send {desc}")
            continue
        status, body = openai_send(ev, validate=args.validate)
        if not accepted(status, body):
            totals["failed"] += 1
            # status 0: OpenAI was not reached, and the reason is ours to print
            log(f"FAILED{' ' + o['name'] if args.verbose else ''}: HTTP {status}"
                + (f" {body[:400]}" if args.verbose or status == 0 else " (run it with verbose to see OpenAI's answer)"))
            continue
        kinds[kind] = kinds.get(kind, 0) + 1
        if args.validate:
            totals["validated"] += 1
            if args.verbose:
                log(f"OpenAI would accept {desc}")
            continue
        totals["sent"] += 1
        if args.verbose:
            log(f"sent {desc} -> {body[:120]}")
        try:
            tag_order(o["id"])
        except Exception as e:      # untagged: the next look sends it again and OpenAI ignores the repeat
            totals["failed"] += 1
            log(f"sent, but the order could not be tagged{' (' + o['name'] + ')' if args.verbose else ''}: {e}")
    return totals, kinds, reasons


def summary(n, totals, kinds, reasons, weight):
    def split(d, label=lambda k: k):
        return ", ".join(f"{label(k)} {v}" for k, v in sorted(d.items()))
    line = (f"done: {n} orders checked, sent {totals['sent']}, would send {totals['would_send']}, "
            f"validated {totals['validated']}, skipped {totals['skipped']}, failed {totals['failed']}")
    if kinds:
        line += f"; by payment: {split(kinds, base.KIND_LABEL.get)}"
    if reasons:
        line += f"; skipped: {split(reasons)}"
    return line + f"; COD and partial COD at {weight:g} of the total, prepaid in full"


def cmd_sync(args):
    now = dt.datetime.now(dt.timezone.utc)
    weight = cod_weight()
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    preview = args.dry_run or args.validate
    # The oai-capi-sent tag is the record of what has gone out; OPENAI_CAPI_START is the switch.
    start = base.env("OPENAI_CAPI_START")
    if not preview:
        if not start:
            log("not switched on: OPENAI_CAPI_START is not set, nothing sent (README.md, 'Switching it on')")
            return 0
        if not base.env("OPENAI_CAPI_KEY"):
            log("switched on, but the secret OPENAI_CAPI_KEY is missing: nothing sent")
            return 1
    oldest = now - MAX_AGE                                  # nothing older can be sent anyway
    floor = max(base.parse_time(start), oldest) if start else oldest
    if args.since and preview:
        since_dt = base.parse_time(args.since)              # a preview may look at any window
    else:
        since_dt = max(base.parse_time(args.since), floor) if args.since else floor
    orders = base.fetch_orders(f"created_at:>='{since_dt.strftime(stamp)}' -tag:{TAG}")
    totals, kinds, reasons = process(orders, args, now, weight)
    log(f"since {since_dt.strftime(stamp)}, " + summary(len(orders), totals, kinds, reasons, weight))
    return 1 if totals["failed"] else 0


def cmd_send(args):
    now = dt.datetime.now(dt.timezone.utc)
    weight = cod_weight()
    args.verbose = True                     # one named order, asked for by hand
    name = args.order if args.order.startswith("#") else "#" + args.order
    orders = [o for o in base.fetch_orders(f"name:{name}") if o["name"] == name]
    if not orders:
        sys.exit(f"order {name} not found")
    if args.force:
        orders[0]["tags"] = [t for t in orders[0].get("tags") or [] if t != TAG]
    totals, kinds, reasons = process(orders, args, now, weight)
    return 1 if totals["failed"] or not (totals["sent"] or totals["validated"] or totals["would_send"]) else 0


def sample_order(now):
    """A made-up order for `check`, shaped like the ones GoKwik leaves in Shopify."""
    return {
        "id": "gid://shopify/Order/1", "legacyResourceId": "1", "name": "#0", "test": False,
        "sourceName": base.GOKWIK_APP_ID, "createdAt": (now - dt.timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "cancelledAt": None, "email": "check@example.com", "phone": "9800000000", "currencyCode": "INR", "tags": ["COD", "GoKwik"],
        "displayFinancialStatus": "PENDING", "paymentGatewayNames": [],
        "totalPriceSet": {"shopMoney": {"amount": "10000.0", "currencyCode": "INR"}},
        "customAttributes": [{"key": "Payment_Method", "value": "Cash on Delivery"}, {"key": "customer_ip", "value": "203.0.113.7"},
                             {"key": "user_agent", "value": "Mozilla/5.0"}, {"key": "full_url", "value": "https://www.preciouscarats.com/products/check"}],
        "shippingAddress": {"firstName": "Check", "lastName": "Only", "phone": None, "city": "Jaipur", "province": "Rajasthan",
                            "zip": "302001", "countryCodeV2": "IN"},
        "billingAddress": None, "customer": {"legacyResourceId": "1", "email": None, "phone": None, "firstName": "Check", "lastName": "Only"},
        "lineItems": {"nodes": [{"sku": "CHECK-1", "title": "Check item", "quantity": 1, "variant": {"legacyResourceId": "1"},
                                 "originalUnitPriceSet": {"shopMoney": {"amount": "10000.0"}},
                                 "discountedUnitPriceSet": {"shopMoney": {"amount": "10000.0"}}, "customAttributes": []}]},
    }


def cmd_check(args):
    """Nothing here is about a real order, so OpenAI's answer can be printed in a public log."""
    ok = True
    d = base.shopify("{ currentAppInstallation { accessScopes { handle } } }")
    scopes = {a["handle"] for a in d["currentAppInstallation"]["accessScopes"]}
    if "read_orders" in scopes and "write_orders" in scopes:
        print("shopify: orders can be read and tagged")
    else:
        ok = False
        print("shopify: MISSING read_orders / write_orders")
    if not base.env("OPENAI_CAPI_KEY"):
        print("openai: the secret OPENAI_CAPI_KEY is not set (Ads Manager > Conversions > Conversion keys)")
        return 1
    status, body = openai_send(build_event(sample_order(dt.datetime.now(dt.timezone.utc)), cod_weight()), validate=True)
    if accepted(status, body):
        print(f"openai: key and event accepted (validate_only, nothing stored): HTTP {status} {body[:200]}")
    else:
        ok = False
        print(f"openai: HTTP {status} {body[:400]}")
    print("openai: switch-on time (OPENAI_CAPI_START) is", base.env("OPENAI_CAPI_START") or "not set: real runs send nothing")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--since", help="ISO time; a real run never goes back past the switch-on time")
    s.add_argument("--dry-run", action="store_true", help="count what would be sent; nothing is sent or tagged")
    s.add_argument("--validate", action="store_true", help="have OpenAI check each event (validate_only); nothing is stored or tagged")
    s.add_argument("--verbose", action="store_true", help="print order numbers, values and OpenAI's answers (the Actions log is public)")
    s.add_argument("--show", action="store_true", help="print each payload (never on GitHub)")
    s.set_defaults(fn=cmd_sync)
    o = sub.add_parser("send")
    o.add_argument("--order", required=True, help='order name, e.g. "#1164"')
    o.add_argument("--dry-run", action="store_true")
    o.add_argument("--validate", action="store_true")
    o.add_argument("--show", action="store_true")
    o.add_argument("--force", action="store_true", help="send even if already tagged")
    o.set_defaults(fn=cmd_send)
    c = sub.add_parser("check"); c.set_defaults(fn=cmd_check)
    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
