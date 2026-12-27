#!/usr/bin/env python3
"""Nightly collection numbers: writes the JSON metafield pc_data.stats on every collection.

For each collection it reads the in-stock products and works out the stock count, the price
range per carat and per ratti, the weight range, the labs, the unheated share and the price
percentiles (SEO developer note, 9 Dec 2026, job 2). The theme reads the metafield in
snippets/collection-stats.liquid. See README.md in this folder.

  python3 collection_stats.py                  dry run: prints the numbers, writes nothing
  python3 collection_stats.py --apply          writes pc_data.stats on every collection
  python3 collection_stats.py --only ruby      one collection (repeatable)
  python3 collection_stats.py --fixture f.json compute from a saved product list (tests)

Credentials (environment, or .env at the repo root): SHOPIFY_SHOP, SHOPIFY_CLIENT_ID,
SHOPIFY_CLIENT_SECRET. The app needs read_products and write_products.
This repository and its Actions logs are public: the script prints catalogue totals only.
"""
import argparse, datetime, json, math, os, sys, time, urllib.error, urllib.parse, urllib.request

API_VERSION = "2026-10"   # an older version does not list every collection (8 of 177 were missing on 2025-07)
NAMESPACE = "pc_data"     # the SEO note asks for "pc"; Shopify refuses a namespace under 3 characters
KEY = "stats"
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RATTI_IN_CARATS = 0.90          # 1 ratti = 0.90 carat, so ratti = carats / 0.90
MIN_FOR_PERCENTILES = 8
STALE_NOTE = "the theme hides the line when `updated` is more than 7 days old"
IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
# The theme shows only part of these collections (sections/main-collection.liquid), so the
# numbers follow the same limits.
PRICE_FLOOR = {"sanctum": 1000000}
PRICE_CEIL = {"sacred-essentials": 50000}


# ── numbers ────────────────────────────────────────────────────────────────────────────────

def round_rupees(x):
    """Nearest ₹10 below ₹10,000, nearest ₹100 from ₹10,000 up."""
    if x is None:
        return None
    step = 10 if x < 10000 else 100
    return int(math.floor(x / step + 0.5) * step)


def indian(n):
    """1353000 -> '13,53,000'."""
    s = str(int(n))
    if len(s) <= 3:
        return s
    head, tail = s[:-3], s[-3:]
    parts = []
    while len(head) > 2:
        parts.insert(0, head[-2:])
        head = head[:-2]
    if head:
        parts.insert(0, head)
    return ",".join(parts) + "," + tail


def percentile(sorted_vals, p):
    """Linear interpolation between the two nearest ranks (the spreadsheet PERCENTILE)."""
    if not sorted_vals:
        return None
    k = (len(sorted_vals) - 1) * p
    lo, hi = math.floor(k), math.ceil(k)
    if lo == hi:
        return sorted_vals[int(k)]
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (k - lo)


def is_unheated(treatment):
    t = (treatment or "").lower()
    return "unheated" in t or "untreated" in t or "no indication" in t


def fmt_weight(x):
    return ("%.2f" % x).rstrip("0").rstrip(".")


def join_words(items, limit=4):
    items = list(items)
    if len(items) > limit:
        return ", ".join(items[:limit]) + " and others"
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " and " + items[-1]


def eligible(product, collection):
    """In stock and shown on this collection's page."""
    if product.get("status") != "ACTIVE" or not product.get("published"):
        return False
    if (product.get("inventory") or 0) <= 0:
        return False
    if "fee-product" in (product.get("tags") or []):
        return False
    title = (product.get("title") or "").lower()
    strand_page = collection["handle"] == "strand-edit" or "strand" in (collection.get("title") or "").lower()
    if "strand" in title and not strand_page:
        return False
    price = product.get("price") or 0
    if price <= 0:
        return False
    if price < PRICE_FLOOR.get(collection["handle"], 0):
        return False
    if price > PRICE_CEIL.get(collection["handle"], float("inf")):
        return False
    return True


def compute(collection, products, today):
    """The pc_data.stats value for one collection. `products` are its members, eligible or not."""
    stones = [p for p in products if eligible(p, collection)]
    out = {"stock_count": len(stones), "updated": today.isoformat()}
    if not stones:
        return out
    weighed = [p for p in stones if (p.get("carats") or 0) > 0]
    per_ct = sorted(p["price"] / p["carats"] for p in weighed)
    weights = sorted(p["carats"] for p in weighed)
    labs = {}
    for p in stones:
        lab = (p.get("lab") or "").strip()
        if lab:
            labs[lab] = labs.get(lab, 0) + 1
    lab_list = [k for k, _ in sorted(labs.items(), key=lambda kv: (-kv[1], kv[0]))]
    treated = [p for p in stones if (p.get("treatment") or "").strip()]
    out.update({
        "price_min_ratti": None, "price_max_ratti": None, "price_min_ct": None, "price_max_ct": None,
        "weight_min_ct": None, "weight_max_ct": None,
        "labs": lab_list,
        "pct_unheated": int(round(100.0 * sum(is_unheated(p["treatment"]) for p in treated) / len(treated))) if treated else None,
        "price_p25_ct": None, "price_median_ct": None, "price_p75_ct": None,
    })
    if per_ct:
        out["price_min_ct"], out["price_max_ct"] = round_rupees(per_ct[0]), round_rupees(per_ct[-1])
        out["price_min_ratti"] = round_rupees(per_ct[0] * RATTI_IN_CARATS)
        out["price_max_ratti"] = round_rupees(per_ct[-1] * RATTI_IN_CARATS)
        out["weight_min_ct"], out["weight_max_ct"] = round(weights[0], 2), round(weights[-1], 2)
        if len(per_ct) >= MIN_FOR_PERCENTILES:
            for key, p in (("price_p25_ct", .25), ("price_median_ct", .5), ("price_p75_ct", .75)):
                out[key] = round_rupees(percentile(per_ct, p))
    # Extra keys the theme prints as they are (Liquid cannot group digits the Indian way or
    # work out the ratti figures cheaply). Empty string = "no value": the theme drops the sentence.
    d = {"stock_count": indian(out["stock_count"]),
         "labs": join_words(lab_list),
         "pct_unheated": "" if out["pct_unheated"] is None else str(out["pct_unheated"]),
         "updated": "%d %s" % (today.day, today.strftime("%b %Y"))}
    for key in ("price_min_ratti", "price_max_ratti", "price_min_ct", "price_max_ct",
                "price_p25_ct", "price_median_ct", "price_p75_ct"):
        d[key] = "" if out[key] is None else indian(out[key])
    for key in ("price_p25", "price_median", "price_p75"):
        v = out[key + "_ct"]
        r = None if v is None else round_rupees(v * RATTI_IN_CARATS)
        out[key + "_ratti"] = r
        d[key + "_ratti"] = "" if r is None else indian(r)
    for key in ("weight_min", "weight_max"):
        v = out[key + "_ct"]
        d[key + "_ct"] = "" if v is None else fmt_weight(v)
        d[key + "_ratti"] = "" if v is None else "%.1f" % (v / RATTI_IN_CARATS)
    out["display"] = d
    return out


# ── Shopify ────────────────────────────────────────────────────────────────────────────────

def env(name):
    if os.environ.get(name):
        return os.environ[name]
    try:
        with open(os.path.join(ROOT, ".env")) as f:
            for line in f:
                line = line.strip()
                if line.startswith(name + "="):
                    return line.split("=", 1)[1].strip().strip('"').strip("'")
    except FileNotFoundError:
        pass
    return None


_TOKEN = {}


def token():
    if "t" not in _TOKEN:
        cid, secret = env("SHOPIFY_CLIENT_ID"), env("SHOPIFY_CLIENT_SECRET")
        if not (cid and secret and env("SHOPIFY_SHOP")):
            sys.exit("SHOPIFY_SHOP / SHOPIFY_CLIENT_ID / SHOPIFY_CLIENT_SECRET missing (environment or .env)")
        body = urllib.parse.urlencode({"client_id": cid, "client_secret": secret,
                                       "grant_type": "client_credentials"}).encode()
        req = urllib.request.Request("https://%s/admin/oauth/access_token" % env("SHOPIFY_SHOP"), data=body,
                                     method="POST", headers={"Content-Type": "application/x-www-form-urlencoded"})
        with urllib.request.urlopen(req, timeout=30) as r:
            _TOKEN["t"] = json.load(r)["access_token"]
    return _TOKEN["t"]


def gql(query, variables=None, retries=8):
    for attempt in range(retries):
        req = urllib.request.Request(
            "https://%s/admin/api/%s/graphql.json" % (env("SHOPIFY_SHOP"), API_VERSION),
            data=json.dumps({"query": query, "variables": variables or {}}).encode(),
            headers={"Content-Type": "application/json", "X-Shopify-Access-Token": token()})
        try:
            with urllib.request.urlopen(req, timeout=90) as r:
                d = json.load(r)
        except urllib.error.HTTPError as e:
            if e.code == 401 and attempt < retries - 1:
                _TOKEN.pop("t", None); continue
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(3 * (attempt + 1)); continue
            sys.exit("Shopify answered HTTP %s" % e.code)
        except (urllib.error.URLError, OSError) as e:
            if attempt < retries - 1:
                time.sleep(5 * (attempt + 1)); continue
            raise
        if d.get("errors"):
            msg = json.dumps(d["errors"])[:600]
            if "THROTTLED" in msg and attempt < retries - 1:
                time.sleep(4); continue
            raise RuntimeError(msg)
        # Stay under the rate limit: wait when the bucket runs low.
        st = ((d.get("extensions") or {}).get("cost") or {}).get("throttleStatus") or {}
        if st and st.get("currentlyAvailable", 1000) < 400:
            time.sleep((400 - st["currentlyAvailable"]) / max(st.get("restoreRate", 50), 1))
        return d["data"]
    raise RuntimeError("Shopify kept refusing the request")


PRODUCTS_Q = """query($first:Int!,$after:String){ products(first:$first, after:$after, query:"status:active"){
  pageInfo{hasNextPage endCursor}
  nodes{ id title status tags totalInventory publishedAt priceRangeV2{minVariantPrice{amount}}
    ct: metafield(namespace:"custom",key:"weight_carats"){value}
    lab: metafield(namespace:"custom",key:"cert_lab"){value}
    cn: metafield(namespace:"custom",key:"cert_number"){value}
    tr: metafield(namespace:"custom",key:"treatment_status"){value}
    og: metafield(namespace:"custom",key:"origin"){value} } } }"""
COLLECTIONS_Q = """query($first:Int!,$after:String){ collections(first:$first, after:$after){
  pageInfo{hasNextPage endCursor} nodes{ id handle title } } }"""
MEMBERS_Q = """query($id:ID!,$first:Int!,$after:String){ collection(id:$id){ products(first:$first, after:$after){
  pageInfo{hasNextPage endCursor} nodes{ id } } } }"""
SET_Q = """mutation($m:[MetafieldsSetInput!]!){ metafieldsSet(metafields:$m){ metafields{ id } userErrors{ field message } } }"""


def node_to_product(n):
    def mf(k):
        return ((n.get(k) or {}).get("value") or "").strip()
    try:
        carats = float(mf("ct")) if mf("ct") else 0.0
    except ValueError:
        carats = 0.0
    return {"id": n["id"], "title": n.get("title") or "", "status": n.get("status"), "tags": n.get("tags") or [],
            "inventory": n.get("totalInventory") or 0, "published": bool(n.get("publishedAt")),
            "price": float(((n.get("priceRangeV2") or {}).get("minVariantPrice") or {}).get("amount") or 0),
            "carats": carats, "lab": mf("lab"), "cert_number": mf("cn"), "treatment": mf("tr"), "origin": mf("og")}


def pages(query, path, variables, first):
    after = None
    while True:
        d = gql(query, dict(variables, first=first, after=after))
        for key in path:
            d = d[key]
        for n in d["nodes"]:
            yield n
        if not d["pageInfo"]["hasNextPage"]:
            return
        after = d["pageInfo"]["endCursor"]


def load_store(only):
    products = {}
    for n in pages(PRODUCTS_Q, ["products"], {}, 60):
        products[n["id"]] = node_to_product(n)
    every = list(pages(COLLECTIONS_Q, ["collections"], {}, 100))
    total = gql("{ collectionsCount{ count } }")["collectionsCount"]["count"]
    print("Collections: the store has %d, this run read %d" % (total, len(every)))
    if len(every) < total:
        print("::warning::%d collections were not listed by the API and get no numbers" % (total - len(every)))
    collections = [c for c in every if not only or c["handle"] in only]
    for c in collections:
        c["members"] = [products[n["id"]] for n in pages(MEMBERS_Q, ["collection", "products"], {"id": c["id"]}, 250)
                        if n["id"] in products]
    return products, collections


def report_gaps(products):
    """Step 1 of the note: which in-stock products miss a field the numbers need."""
    live = [p for p in products if p["status"] == "ACTIVE" and p["published"] and p["inventory"] > 0
            and "fee-product" not in p["tags"]]
    print("\nProduct data check: %d in-stock products" % len(live))
    for label, test in (("weight in carats", lambda p: p["carats"] > 0), ("price", lambda p: p["price"] > 0),
                        ("lab name", lambda p: p["lab"]), ("report number", lambda p: p["cert_number"]),
                        ("treatment", lambda p: p["treatment"]), ("origin", lambda p: p["origin"])):
        print("  missing %-17s %d" % (label + ":", sum(1 for p in live if not test(p))))
    values = {}
    for p in live:
        if p["treatment"]:
            values[p["treatment"]] = values.get(p["treatment"], 0) + 1
    print("  treatment values (counted as unheated = *):")
    for v, n in sorted(values.items(), key=lambda kv: -kv[1]):
        print("   %s %5d  %s" % ("*" if is_unheated(v) else " ", n, v))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true", help="write pc_data.stats (default: dry run)")
    ap.add_argument("--only", action="append", default=[], help="collection handle (repeatable)")
    ap.add_argument("--fixture", help="JSON file {collection:{handle,title}, products:[...]} instead of the store")
    a = ap.parse_args()
    today = datetime.datetime.now(IST).date()

    if a.fixture:
        with open(a.fixture) as f:
            fx = json.load(f)
        print(json.dumps(compute(fx["collection"], fx["products"], today), indent=2, ensure_ascii=False))
        return

    products, collections = load_store(set(a.only))
    report_gaps(products.values())
    print("\n%-36s %6s %21s %15s %5s  labs" % ("collection", "stock", "per ratti (₹)", "carats", "unh%"))
    payload = []
    for c in sorted(collections, key=lambda c: c["handle"]):
        s = compute(c, c["members"], today)
        if s["stock_count"]:
            d = s["display"]
            print("%-36s %6d %21s %15s %5s  %s" % (c["handle"][:36], s["stock_count"],
                  "%s - %s" % (d["price_min_ratti"], d["price_max_ratti"]),
                  "%s - %s" % (d["weight_min_ct"], d["weight_max_ct"]), d["pct_unheated"], d["labs"]))
        else:
            print("%-36s %6d" % (c["handle"][:36], 0))
        payload.append({"ownerId": c["id"], "namespace": NAMESPACE, "key": KEY, "type": "json",
                        "value": json.dumps(s, ensure_ascii=False, separators=(",", ":"))})
    if not a.apply:
        print("\nDry run: nothing written. %d collections would get pc_data.stats (--apply to write)." % len(payload))
        return
    for i in range(0, len(payload), 25):
        r = gql(SET_Q, {"m": payload[i:i + 25]})["metafieldsSet"]
        if r["userErrors"]:
            sys.exit("metafieldsSet refused: %s" % json.dumps(r["userErrors"])[:500])
    print("\nWrote pc_data.stats on %d collections (%s)." % (len(payload), today.isoformat()))


if __name__ == "__main__":
    main()
