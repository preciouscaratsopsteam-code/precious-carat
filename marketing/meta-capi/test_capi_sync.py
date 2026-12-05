#!/usr/bin/env python3
"""Rules check for meta_capi_sync.py (the Purchase with a weighted value). No network, no credentials:

    python3 marketing/meta-capi/test_capi_sync.py

Orders below are made up, shaped like the ones GoKwik leaves in Shopify.
"""
import argparse
import datetime as dt
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import meta_capi_sync as m  # noqa: E402

UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)
CREATED = NOW - dt.timedelta(hours=3)


def z(when):
    return when.strftime("%Y-%m-%dT%H:%M:%SZ")


def order(method="Cash on Delivery", tags=("COD", "GoKwik"), financial="PENDING", gateways=(), total="10000.0",
          created=CREATED, attrs=None, **extra):
    attributes = {"Payment_Method": method, "customer_ip": "2401:db8::1", "user_agent": "Mozilla/5.0",
                  "full_url": "https://y1cavk-gh.myshopify.com/products/pukhraj?utm_source=facebook&utm_content=Remarketing product ads"}
    attributes.update(attrs or {})
    base = {
        "id": "gid://shopify/Order/6123456789", "legacyResourceId": "6123456789", "name": "#1160", "test": False,
        "sourceName": m.GOKWIK_APP_ID, "createdAt": z(created), "cancelledAt": None,
        "email": "buyer@example.com", "phone": "098123 45678", "currencyCode": "INR", "tags": list(tags),
        "displayFinancialStatus": financial, "paymentGatewayNames": list(gateways),
        "totalPriceSet": {"shopMoney": {"amount": total, "currencyCode": "INR"}},
        "customAttributes": [{"key": k, "value": v} for k, v in attributes.items() if v is not None],
        "shippingAddress": {"firstName": "Asha", "lastName": "Rao", "phone": None, "city": "Navi Mumbai",
                            "province": "Maharashtra", "zip": "400 703", "countryCodeV2": "IN"},
        "billingAddress": None,
        "customer": {"legacyResourceId": "27838005838194", "email": None, "phone": None, "firstName": "Asha", "lastName": "Rao"},
        "lineItems": {"nodes": [
            {"sku": "YS-719", "title": "Pukhraj", "quantity": 1, "product": {"legacyResourceId": "9100000000001"},
             "variant": {"legacyResourceId": "62066479825266"},
             "originalUnitPriceSet": {"shopMoney": {"amount": "9500.0"}}, "discountedUnitPriceSet": {"shopMoney": {"amount": "9500.0"}},
             "customAttributes": [{"key": "Weight", "value": "5.28"}]},
            {"sku": None, "title": "Customisation fee", "quantity": 1, "product": {"legacyResourceId": "9100000000002"},
             "variant": {"legacyResourceId": "62000000000001"},
             "originalUnitPriceSet": {"shopMoney": {"amount": "500.0"}}, "discountedUnitPriceSet": {"shopMoney": {"amount": "500.0"}},
             "customAttributes": [{"key": "_fee_line", "value": "1"}]}]},
    }
    base.update(extra)
    return base


def value(o, weight=0.5):
    return m.build_event(o, weight)["custom_data"]["value"]


def args(**kw):
    base = dict(since=None, dry_run=True, verbose=False, show=False, test_code=None, no_state=True)
    base.update(kw)
    return argparse.Namespace(**base)


CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


@check
def cod_is_sent_at_half_its_total():
    assert m.payment_kind(order()) == "cod"
    assert value(order()) == 5000.0                              # the brief's example: a ₹10,000 pukhraj on COD


@check
def prepaid_is_sent_in_full():
    for method, tag, gateway in (("UPI", "UPI", "Gokwik UPI"), ("Cards", "Cards", "Gokwik Cards"), ("Snapmint", "Snapmint", "Gokwik Snapmint")):
        o = order(method=method, tags=("GoKwik", tag), financial="PAID", gateways=(gateway,))
        assert m.payment_kind(o) == "prepaid", method
        assert value(o) == 10000.0, method


@check
def cod_stays_cod_after_the_cash_is_collected():
    # delivered and paid: Shopify shows PAID through the "manual" gateway, the order was still a COD order
    o = order(financial="PAID", gateways=("manual",), tags=("COD", "GoKwik", "ORDER_CONFIRMED"))
    assert m.payment_kind(o) == "cod" and value(o) == 5000.0


@check
def partial_cod_gets_the_cod_weight():
    o = order(method="Partial COD", tags=("GoKwik", "PPCOD-UPI"), financial="PARTIALLY_PAID", gateways=("Gokwik PPCOD",), total="900.0")
    assert m.payment_kind(o) == "partial_cod" and value(o) == 450.0
    by_tag_only = order(method=None, tags=("GoKwik", "PPCOD-UPI"), financial="PARTIALLY_PAID")
    assert m.payment_kind(by_tag_only) == "partial_cod"


@check
def the_tag_decides_when_the_attribute_is_missing():
    assert m.payment_kind(order(method=None)) == "cod"                                   # COD tag
    assert m.payment_kind(order(method=None, tags=("GoKwik",), financial="PENDING")) == "cod"
    assert m.payment_kind(order(method=None, tags=("GoKwik",), financial="PAID")) == "prepaid"


@check
def the_weight_comes_from_the_environment():
    os.environ.pop("META_COD_VALUE_WEIGHT", None)
    assert m.cod_weight() == 0.5
    os.environ["META_COD_VALUE_WEIGHT"] = "0.3"
    try:
        assert m.cod_weight() == 0.3
        assert value(order(total="1599.0"), m.cod_weight()) == 479.7
        for bad in ("0", "1.5", "-0.5", "half"):
            os.environ["META_COD_VALUE_WEIGHT"] = bad
            try:
                m.cod_weight()
            except SystemExit:
                continue
            raise AssertionError(f"{bad!r} was accepted")
    finally:
        os.environ.pop("META_COD_VALUE_WEIGHT", None)


@check
def payload():
    o = order(attrs={"_fbp": "fb.1.1795678967213.697545262840143453", "_fbc": "fb.1.1795678967000.AbC"})
    e = m.build_event(o, 0.5)
    sha = lambda s: hashlib.sha256(s.encode()).hexdigest()   # noqa: E731
    assert e["event_name"] == "Purchase" and e["event_id"] == "6123456789" and e["action_source"] == "website"
    assert e["event_time"] == int(CREATED.replace(microsecond=0).timestamp())
    assert e["event_source_url"] == "https://www.preciouscarats.com/products/pukhraj"       # storefront domain, no query
    u = e["user_data"]
    assert u["em"] == [sha("buyer@example.com")] and u["ph"] == [sha("919812345678")]
    assert u["external_id"] == [sha("27838005838194")] and u["country"] == [sha("in")]
    assert u["fbp"] == "fb.1.1795678967213.697545262840143453" and u["fbc"] == "fb.1.1795678967000.AbC"
    assert u["client_ip_address"] == "2401:db8::1" and u["client_user_agent"] == "Mozilla/5.0"
    assert e["custom_data"] == {
        "currency": "INR", "value": 5000.0, "order_id": "#1160", "content_type": "product",
        "content_ids": ["62066479825266"],                                               # variant id; the fee line is left out
        "contents": [{"id": "62066479825266", "quantity": 1, "item_price": 9500.0}],     # the price charged, not weighted
        "num_items": 1}


@check
def page_url_falls_back_to_the_home_page():
    assert m.page_url("") == "https://www.preciouscarats.com/"
    assert m.page_url("not a url") == "https://www.preciouscarats.com/"
    assert m.page_url("https://www.preciouscarats.com/collections/ruby?fbclid=x#top") == "https://www.preciouscarats.com/collections/ruby"


@check
def fbc_is_built_from_a_saved_fbclid():
    o = order(attrs={"full_url": "https://y1cavk-gh.myshopify.com/products/a?utm_source=facebook&fbclid=AbC123&x=1"})
    ts = int(CREATED.replace(microsecond=0).timestamp())
    assert m.build_event(o)["user_data"]["fbc"] == f"fb.1.{ts * 1000}.AbC123"


@check
def orders_that_are_never_sent():
    assert m.eligible(order(), NOW) is None
    assert m.eligible(order(test=True), NOW) == "test order"
    assert m.eligible(order(sourceName="web"), NOW) == "not a GoKwik order"
    assert m.eligible(order(total="0.0"), NOW) == "zero total"
    assert m.eligible(order(cancelledAt=z(NOW)), NOW) == "cancelled"
    assert m.eligible(order(tags=("COD", "GoKwik", m.TAG)), NOW) == "already sent"
    assert m.eligible(order(created=NOW - dt.timedelta(days=8)), NOW) == "older than 7 days"


@check
def a_new_order_waits_two_minutes():
    assert m.eligible(order(created=NOW - dt.timedelta(seconds=60)), NOW) == "placed in the last 2 minutes"
    assert m.eligible(order(created=NOW - dt.timedelta(seconds=121)), NOW) is None
    # it stays in the search (no tag), so the next look sends it
    code, searches, sent, tagged = run_sync([order(created=dt.datetime.now(UTC) - dt.timedelta(seconds=30))],
                                            start=z(NOW - dt.timedelta(hours=5)), dry_run=False)
    assert (code, sent, tagged) == (0, [], [])


def run_sync(orders, start, **kw):
    """cmd_sync with the network replaced: returns (exit code, searches, events sent, orders tagged)."""
    searches, sent, tagged = [], [], []
    real = (m.fetch_orders, m.meta_send, m.tag_order)
    m.fetch_orders = lambda q: (searches.append(q), orders)[1]
    m.meta_send = lambda events, test_code=None: (sent.extend(events), (200, {"events_received": len(events)}))[1]
    m.tag_order = tagged.append
    os.environ.pop("META_CAPI_START", None)
    if start:
        os.environ["META_CAPI_START"] = start
    try:
        return m.cmd_sync(args(**kw)), searches, sent, tagged
    finally:
        m.fetch_orders, m.meta_send, m.tag_order = real
        os.environ.pop("META_CAPI_START", None)


@check
def nothing_is_sent_until_the_switch_on_time_is_set():
    code, searches, sent, tagged = run_sync([order()], start=None, dry_run=False)
    assert (code, searches, sent, tagged) == (0, [], [], [])


@check
def the_switch_on_time_is_exact():
    start = NOW - dt.timedelta(hours=5)
    code, searches, sent, tagged = run_sync([order(), order(method="UPI", tags=("GoKwik", "UPI"), financial="PAID")],
                                            start=z(start), dry_run=False)
    assert code == 0 and searches == [f"created_at:>='{z(start)}' -tag:{m.TAG}"]          # no overlap before it
    assert [e["custom_data"]["value"] for e in sent] == [5000.0, 10000.0] and len(tagged) == 2
    # a real run cannot be pointed at orders from before the switch-on
    code, searches, sent, tagged = run_sync([], start=z(start), dry_run=False, since=z(start - dt.timedelta(days=2)))
    assert searches == [f"created_at:>='{z(start)}' -tag:{m.TAG}"]
    # a dry run can look further back, and sends nothing
    code, searches, sent, tagged = run_sync([order()], start=None, since=z(start - dt.timedelta(days=2)))
    assert searches == [f"created_at:>='{z(start - dt.timedelta(days=2))}' -tag:{m.TAG}"] and sent == [] and tagged == []


@check
def an_old_switch_on_time_stops_at_seven_days():
    code, searches, sent, tagged = run_sync([], start="2026-10-15T14:23:00Z", dry_run=False)
    since = dt.datetime.strptime(searches[0].split("'")[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert abs((NOW - since) - dt.timedelta(days=7)) < dt.timedelta(minutes=1)


if __name__ == "__main__":
    for fn in CHECKS:
        fn()
        print("ok  ", fn.__name__)
    print(f"{len(CHECKS)} checks passed")
