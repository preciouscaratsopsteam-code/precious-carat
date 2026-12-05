#!/usr/bin/env python3
"""Send a Meta Conversions API "Purchase" for every GoKwik order, with a weighted value.

The value tells Meta what an order is worth to us. A prepaid order is sent at its full
total; an order with cash on delivery is sent at META_COD_VALUE_WEIGHT (0.5) of its total,
because most COD orders are cancelled or come back (18% of COD order value was delivered,
Oct-Nov 2026). Ad sets that optimise for purchase value then favour prepaid buyers.

This must be the only Purchase Meta receives, or the weighting is lost: GoKwik's own server
Purchase (full value) has to be switched off and the browser one dropped
(snippets/meta-pixel-guard.liquid). Steps: README.md, "Purchase with a weighted value".

The job polls the Admin API for new GoKwik orders, posts each one to Meta with value /
currency / order id / catalogue line items / hashed identity / IP + user agent / fbp / fbc,
then tags the order `meta-capi-sent`. On GitHub Actions (.github/workflows/meta-capi.yml)
a run repeats `sync --no-state` every few minutes, so a Purchase reaches Meta minutes after
the order; nothing is sent until the variable META_CAPI_START holds the switch-on time.
Standard library only.

  meta_capi_sync.py token                      check the Shopify + Meta credentials
  meta_capi_sync.py sync [--dry-run] [--verbose] [--since ISO] [--test-code TEST…]
                                               send orders created after the switch-on time
  meta_capi_sync.py send --order "#1068" [--dry-run] [--test-code TEST…]
                                               send one order (verification)

Credentials (environment, or .env at the repo root): SHOPIFY_SHOP, SHOPIFY_CLIENT_ID +
SHOPIFY_CLIENT_SECRET (client-credentials grant, app "preciouscarats": read_orders /
write_orders), META_PIXEL_ID, META_CAPI_TOKEN. Local runs keep a watermark in data/state.json.
"""
import argparse
import datetime as dt
import hashlib
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
DATA = os.path.join(HERE, "data")
STATE = os.path.join(DATA, "state.json")
API_VERSION = "2026-07"
GRAPH = "https://graph.facebook.com/v26.0"
GOKWIK_APP_ID = "430003159041"
TAG = "meta-capi-sent"
PARTNER = "preciouscarats-shopify-sync"
MAX_AGE_DAYS = 7          # Meta rejects events older than 7 days
SETTLE_SECONDS = 120      # a new order is left alone this long (see eligible)
SITE_HOST = "www.preciouscarats.com"
COD_VALUE_WEIGHT = 0.5    # share of a COD order's total sent as its value; META_COD_VALUE_WEIGHT overrides
PAID_STATUSES = {"PAID", "PARTIALLY_PAID", "PARTIALLY_REFUNDED", "REFUNDED", "AUTHORIZED"}


# ------------------------------------------------------------------ helpers
def env(name):
    if os.environ.get(name):
        return os.environ[name]
    p = os.path.join(ROOT, ".env")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            for line in f:
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    return None


def log(msg):
    print(dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"), msg, flush=True)


def sha(s):
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


_TOKEN = {}


def shopify_token(shop):
    if "t" in _TOKEN:
        return _TOKEN["t"]
    cid, sec = env("SHOPIFY_CLIENT_ID"), env("SHOPIFY_CLIENT_SECRET")
    if not (cid and sec):
        sys.exit("SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET missing in .env")
    body = urllib.parse.urlencode({"client_id": cid, "client_secret": sec, "grant_type": "client_credentials"}).encode()
    req = urllib.request.Request(f"https://{shop}/admin/oauth/access_token", data=body, method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with urllib.request.urlopen(req, timeout=30) as r:
        _TOKEN["t"] = json.load(r)["access_token"]
    return _TOKEN["t"]


def shopify(query, variables=None):
    shop = env("SHOPIFY_SHOP") or sys.exit("SHOPIFY_SHOP missing in .env")
    req = urllib.request.Request(f"https://{shop}/admin/api/{API_VERSION}/graphql.json",
                                 data=json.dumps({"query": query, "variables": variables or {}}).encode(),
                                 headers={"Content-Type": "application/json", "X-Shopify-Access-Token": shopify_token(shop)})
    for attempt in range(4):
        try:
            with urllib.request.urlopen(req, timeout=60) as r:
                d = json.load(r)
            if d.get("errors"):
                raise RuntimeError("GraphQL errors: " + json.dumps(d["errors"])[:500])
            return d["data"]
        except urllib.error.HTTPError as e:
            if e.code == 429 and attempt < 3:
                time.sleep(2 * (attempt + 1)); continue
            raise RuntimeError(f"Shopify HTTP {e.code}: {e.read()[:300]!r}")


ORDER_FIELDS = """
  id legacyResourceId name test sourceName createdAt cancelledAt email phone currencyCode tags
  displayFinancialStatus paymentGatewayNames
  totalPriceSet { shopMoney { amount currencyCode } }
  customAttributes { key value }
  shippingAddress { firstName lastName phone city province zip countryCodeV2 }
  billingAddress { firstName lastName phone city province zip countryCodeV2 }
  customer { legacyResourceId email phone firstName lastName }
  lineItems(first: 50) { nodes { sku title quantity
    variant { legacyResourceId }
    originalUnitPriceSet { shopMoney { amount } } discountedUnitPriceSet { shopMoney { amount } }
    customAttributes { key value } } }
"""


def fetch_orders(search):
    out, cursor = [], None
    while True:
        d = shopify("query($q: String!, $after: String) { orders(first: 50, query: $q, sortKey: CREATED_AT, after: $after) "
                    "{ nodes { " + ORDER_FIELDS + " } pageInfo { hasNextPage endCursor } } }", {"q": search, "after": cursor})
        out.extend(d["orders"]["nodes"])
        pi = d["orders"]["pageInfo"]
        if not pi["hasNextPage"]:
            return out
        cursor = pi["endCursor"]


# ----------------------------------------------------------------- payload
def norm_phone(raw, country):
    p = re.sub(r"[^\d]", "", raw or "")
    p = p.lstrip("0")
    if len(p) == 10 and country == "in":
        p = "91" + p
    return p if 8 <= len(p) <= 15 else ""


def clean(s):
    return re.sub(r"[^a-z0-9]", "", (s or "").lower())


def attr(order, key):
    for a in order.get("customAttributes") or []:
        if a["key"] == key:
            return (a["value"] or "").strip()
    return ""


def payment_kind(order):
    """'cod', 'partial_cod' or 'prepaid', from what GoKwik writes on the order.

    The Payment_Method attribute is the source ("Cash on Delivery", "Partial COD", "UPI",
    "Cards", "Snapmint", …); the COD / PPCOD-… order tags say the same (they agreed on all
    100 orders checked, Oct-Dec 2026). The financial status is no guide: a COD order turns
    PAID once the courier's cash is recorded.
    """
    method = attr(order, "Payment_Method").lower()
    tags = [t.strip().lower() for t in order.get("tags") or []]
    gateways = " ".join(order.get("paymentGatewayNames") or []).lower()
    if "partial" in method or "ppcod" in gateways or any(t.startswith("ppcod") for t in tags):
        return "partial_cod"
    if "cash on delivery" in method or method == "cod" or "cod" in tags:
        return "cod"
    if method:
        return "prepaid"
    # No Payment_Method (not seen on a GoKwik order so far): unpaid when placed means cash on delivery.
    return "prepaid" if order.get("displayFinancialStatus") in PAID_STATUSES else "cod"


def cod_weight():
    raw = env("META_COD_VALUE_WEIGHT")
    if not raw:
        return COD_VALUE_WEIGHT
    try:
        weight = float(raw)
    except ValueError:
        sys.exit(f"META_COD_VALUE_WEIGHT must be a number, got {raw!r}")
    if not 0 < weight <= 1:
        sys.exit(f"META_COD_VALUE_WEIGHT must be above 0 and at most 1, got {raw!r}")
    return weight


def value_weight(order, weight):
    """Prepaid orders count in full. Anything with cash still to collect on delivery gets the COD
    weight on the whole total; that includes Partial COD, where only a token amount is paid upfront."""
    return 1.0 if payment_kind(order) == "prepaid" else weight


def page_url(full_url):
    """The page GoKwik recorded for the order, on the storefront's own domain. GoKwik stores the
    shop's myshopify.com address (98 of 100 orders); every other event of this dataset arrives
    from www.preciouscarats.com. The query string is dropped: Meta keeps only the domain here."""
    parts = urllib.parse.urlsplit(full_url or "")
    if parts.scheme not in ("http", "https") or not parts.netloc:
        return f"https://{SITE_HOST}/"
    return urllib.parse.urlunsplit(("https", SITE_HOST, parts.path or "/", "", ""))


def build_event(order, weight=COD_VALUE_WEIGHT):
    created = dt.datetime.fromisoformat(order["createdAt"].replace("Z", "+00:00"))
    ts = int(created.timestamp())
    ship = order.get("shippingAddress") or {}
    bill = order.get("billingAddress") or {}
    cust = order.get("customer") or {}
    country = (ship.get("countryCodeV2") or bill.get("countryCodeV2") or "IN").lower()
    email = (order.get("email") or cust.get("email") or "").strip().lower()
    phone = norm_phone(order.get("phone") or ship.get("phone") or bill.get("phone") or cust.get("phone"), country)
    fn = clean(cust.get("firstName") or ship.get("firstName"))
    ln = clean(cust.get("lastName") or ship.get("lastName"))
    ct = clean(ship.get("city") or bill.get("city"))
    st = clean(ship.get("province") or bill.get("province"))
    zp = clean(ship.get("zip") or bill.get("zip"))
    ip, ua, full_url = attr(order, "customer_ip"), attr(order, "user_agent"), attr(order, "full_url")
    fbp, fbc = attr(order, "_fbp"), attr(order, "_fbc")
    if not fbc and "fbclid=" in full_url:
        fbclid = full_url.split("fbclid=", 1)[1].split("&")[0].split("#")[0]
        if fbclid:
            fbc = f"fb.1.{ts * 1000}.{fbclid}"

    user = {"country": [sha(country)]}
    if email: user["em"] = [sha(email)]
    if phone: user["ph"] = [sha(phone)]
    if fn: user["fn"] = [sha(fn)]
    if ln: user["ln"] = [sha(ln)]
    if ct: user["ct"] = [sha(ct)]
    if st: user["st"] = [sha(st)]
    if zp: user["zp"] = [sha(zp)]
    if cust.get("legacyResourceId"): user["external_id"] = [sha(str(cust["legacyResourceId"]))]
    if ip: user["client_ip_address"] = ip
    if ua: user["client_user_agent"] = ua
    if fbp: user["fbp"] = fbp
    if fbc: user["fbc"] = fbc

    contents, ids, qty = [], [], 0
    for li in (order.get("lineItems") or {}).get("nodes") or []:
        if any(a["key"] == "_fee_line" for a in li.get("customAttributes") or []):
            continue
        # The catalogue's item id is the Shopify variant id (what the pixel sends on ViewContent).
        variant_id = (li.get("variant") or {}).get("legacyResourceId")
        item_id = str(variant_id) if variant_id else (li.get("sku") or li.get("title") or "unknown")
        unit = float(((li.get("discountedUnitPriceSet") or li.get("originalUnitPriceSet") or {}).get("shopMoney") or {}).get("amount") or 0)
        q = int(li.get("quantity") or 1)
        contents.append({"id": item_id, "quantity": q, "item_price": unit})
        ids.append(item_id)
        qty += q

    return {
        "event_name": "Purchase",
        "event_time": ts,
        "event_id": str(order["legacyResourceId"]),
        "action_source": "website",
        "event_source_url": page_url(full_url),
        "user_data": user,
        "custom_data": {
            "currency": order.get("currencyCode") or "INR",
            # Weighted order total. The item prices below stay what the buyer was charged.
            "value": round(float(order["totalPriceSet"]["shopMoney"]["amount"]) * value_weight(order, weight), 2),
            "order_id": order.get("name") or str(order["legacyResourceId"]),
            "content_type": "product",
            "content_ids": ids,
            "contents": contents,
            "num_items": qty or 1,
        },
    }


def eligible(order, now):
    created = dt.datetime.fromisoformat(order["createdAt"].replace("Z", "+00:00"))
    if order.get("test"): return "test order"
    if order.get("sourceName") != GOKWIK_APP_ID: return "not a GoKwik order"
    if float(order["totalPriceSet"]["shopMoney"]["amount"]) <= 0: return "zero total"
    if order.get("cancelledAt"): return "cancelled"
    if TAG in (order.get("tags") or []): return "already sent"
    # A precaution, since the job now looks every few minutes: whether GoKwik writes the payment
    # attributes and tags when it creates the order or just after has not been observed.
    if now - created < dt.timedelta(seconds=SETTLE_SECONDS): return "placed in the last 2 minutes"
    if now - created > dt.timedelta(days=MAX_AGE_DAYS): return "older than 7 days"
    return None


# --------------------------------------------------------------------- Meta
def meta_send(events, test_code=None):
    pixel, token = env("META_PIXEL_ID"), env("META_CAPI_TOKEN")
    if not (pixel and token):
        sys.exit("META_PIXEL_ID / META_CAPI_TOKEN missing in .env")
    payload = {"data": events, "partner_agent": PARTNER, "access_token": token}
    if test_code:
        payload["test_event_code"] = test_code
    req = urllib.request.Request(f"{GRAPH}/{pixel}/events", data=json.dumps(payload).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        try:
            return e.code, json.loads(e.read().decode() or "{}")
        except ValueError:
            return e.code, {}
    except (urllib.error.URLError, TimeoutError) as e:      # not sent, not tagged: the next run tries again
        return 0, {"error": {"message": str(e)}}


def tag_order(order_gid):
    d = shopify("mutation($id: ID!, $tags: [String!]!) { tagsAdd(id: $id, tags: $tags) { userErrors { message } } }",
                {"id": order_gid, "tags": [TAG]})
    errs = d["tagsAdd"]["userErrors"]
    if errs:
        raise RuntimeError("tagsAdd: " + json.dumps(errs))


# -------------------------------------------------------------------- state
def load_state():
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {}


def save_state(s):
    os.makedirs(DATA, exist_ok=True)
    tmp = STATE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(s, f, indent=2)
    os.replace(tmp, STATE)


# ----------------------------------------------------------------- commands
KIND_LABEL = {"cod": "COD", "partial_cod": "partial COD", "prepaid": "prepaid"}


def process(orders, args, now, weight):
    """Send what is eligible. Order numbers and amounts are only printed with --verbose: this
    repository is public, and so are its Actions logs."""
    totals = dict(sent=0, would_send=0, skipped=0, failed=0)
    kinds, reasons = {}, {}
    for o in orders:
        why = eligible(o, now)
        if why:
            totals["skipped"] += 1
            reasons[why] = reasons.get(why, 0) + 1
            if args.verbose:
                log(f"skip {o['name']}: {why}")
            continue
        kind = payment_kind(o)
        ev = build_event(o, weight)
        total = float(o["totalPriceSet"]["shopMoney"]["amount"])
        match = ",".join(k for k in ev["user_data"] if k != "country")
        desc = (f"{o['name']} {KIND_LABEL[kind]} total ₹{total:.0f} sent as ₹{ev['custom_data']['value']:.0f} "
                f"items={len(ev['custom_data']['contents'])} match={match}")
        if args.dry_run:
            totals["would_send"] += 1
            kinds[kind] = kinds.get(kind, 0) + 1
            if args.verbose:
                log(f"DRY-RUN would send {desc}")
            if args.show:
                print(json.dumps(ev, indent=2, ensure_ascii=False))
            continue
        status, resp = meta_send([ev], args.test_code)
        if status == 200 and resp.get("events_received"):
            totals["sent"] += 1
            kinds[kind] = kinds.get(kind, 0) + 1
            if args.verbose or args.test_code:
                log(f"sent {desc} -> events_received={resp.get('events_received')}")
            if not args.test_code:
                try:
                    tag_order(o["id"])
                except Exception as e:      # untagged: the next run sends it again with the same event_id
                    totals["failed"] += 1
                    log(f"sent, but the order could not be tagged{' (' + o['name'] + ')' if args.verbose else ''}: {e}")
        else:
            totals["failed"] += 1
            log(f"FAILED{' ' + o['name'] if args.verbose else ''}: HTTP {status} {json.dumps(resp)[:400]}")
    return totals, kinds, reasons


def summary(n, totals, kinds, reasons, weight):
    def split(d, label=lambda k: k):
        return ", ".join(f"{label(k)} {v}" for k, v in sorted(d.items()))
    line = (f"done: {n} orders checked, sent {totals['sent']}, would send {totals['would_send']}, "
            f"skipped {totals['skipped']}, failed {totals['failed']}")
    if kinds:
        line += f"; by payment: {split(kinds, KIND_LABEL.get)}"
    if reasons:
        line += f"; skipped: {split(reasons)}"
    return line + f"; COD and partial COD at {weight:g} of the total, prepaid in full"


def parse_time(s):
    t = dt.datetime.fromisoformat(s.strip().replace("Z", "+00:00"))
    return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)


def cmd_sync(args):
    now = dt.datetime.now(dt.timezone.utc)
    weight = cod_weight()
    stamp = "%Y-%m-%dT%H:%M:%SZ"
    state = {} if args.no_state else load_state()
    if args.no_state:
        # Hosted runner (GitHub Actions): no disk between runs, so the meta-capi-sent tag is the
        # state and META_CAPI_START is the switch-on time. Orders placed before it belong to the
        # sender that was on until then, so the time is used exactly, with no overlap.
        start = env("META_CAPI_START")
        if not start and not args.dry_run:
            log("not switched on: META_CAPI_START is not set, nothing sent (README.md, 'Purchase with a weighted value')")
            return 0
        oldest = now - dt.timedelta(days=MAX_AGE_DAYS)          # nothing older can be sent anyway
        floor = max(parse_time(start), oldest) if start else oldest
        if args.since and args.dry_run:
            since_dt = parse_time(args.since)                   # a preview may look at any window
        else:
            since_dt = max(parse_time(args.since), floor) if args.since else floor
    else:
        since = args.since or state.get("watermark")
        if since is None:
            since = (now - dt.timedelta(minutes=10)).strftime(stamp)
            log(f"first run: watermark starts at {since} (older orders are not back-filled; use --since to override)")
        # overlap the watermark by 15 min; the tag makes a second look at an order harmless
        since_dt = parse_time(since) - dt.timedelta(minutes=15)
    orders = fetch_orders(f"created_at:>='{since_dt.strftime(stamp)}' -tag:{TAG}")
    totals, kinds, reasons = process(orders, args, now, weight)
    log(f"since {since_dt.strftime(stamp)}, " + summary(len(orders), totals, kinds, reasons, weight))
    if not args.dry_run and not args.test_code and not args.no_state:
        state["watermark"] = now.strftime(stamp)
        state["last_run"] = dict(totals, at=state["watermark"])
        save_state(state)
    return 1 if totals["failed"] else 0


def cmd_send(args):
    now = dt.datetime.now(dt.timezone.utc)
    weight = cod_weight()
    args.verbose = True                     # one named order, asked for by hand
    name = args.order if args.order.startswith("#") else "#" + args.order
    orders = [o for o in fetch_orders(f"name:{name}") if o["name"] == name]
    if not orders:
        sys.exit(f"order {name} not found")
    if args.force:
        orders[0]["tags"] = [t for t in orders[0].get("tags") or [] if t != TAG]
    totals, kinds, reasons = process(orders, args, now, weight)
    return 0 if totals["sent"] or args.dry_run else 1


def cmd_token(args):
    shop = env("SHOPIFY_SHOP")
    d = shopify("{ shop { name } currentAppInstallation { app { title } accessScopes { handle } } }")
    scopes = {a["handle"] for a in d["currentAppInstallation"]["accessScopes"]}
    print("shopify:", d["shop"]["name"], d["currentAppInstallation"]["app"]["title"],
          "read_orders" in scopes and "write_orders" in scopes and "ok" or "MISSING read_orders/write_orders")
    status, resp = meta_send([], None)
    ok = status == 400 and "access token" not in json.dumps(resp).lower()    # empty data is refused, the token is not
    print("meta:", "token accepted by the events endpoint" if ok else f"HTTP {status} {resp}")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sync")
    s.add_argument("--since", help="ISO time; overrides the watermark / the switch-on time")
    s.add_argument("--dry-run", action="store_true", help="count what would be sent; nothing is sent or tagged")
    s.add_argument("--verbose", action="store_true", help="print order numbers and values (the Actions log is public)")
    s.add_argument("--show", action="store_true", help="print each payload (dry-run; never on GitHub)")
    s.add_argument("--test-code", help="Meta test_event_code: event is not counted, order not tagged")
    s.add_argument("--no-state", action="store_true", help="hosted runner: no watermark file, use the order tag + META_CAPI_START")
    s.set_defaults(fn=cmd_sync)
    o = sub.add_parser("send")
    o.add_argument("--order", required=True, help='order name, e.g. "#1068"')
    o.add_argument("--dry-run", action="store_true")
    o.add_argument("--show", action="store_true")
    o.add_argument("--test-code")
    o.add_argument("--force", action="store_true", help="send even if already tagged")
    o.set_defaults(fn=cmd_send)
    t = sub.add_parser("token"); t.set_defaults(fn=cmd_token)
    args = ap.parse_args()
    sys.exit(args.fn(args))


if __name__ == "__main__":
    main()
