#!/usr/bin/env python3
"""Rules check for openai_capi_sync.py (order_created with a weighted value). No network, no credentials:

    python3 marketing/openai-capi/test_capi_sync.py

Orders are the made-up GoKwik-shaped ones of the Meta job's test (../meta-capi/test_capi_sync.py).
"""
import argparse
import datetime as dt
import hashlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(HERE, "..", "meta-capi"))
import openai_capi_sync as oa  # noqa: E402
import meta_capi_sync as base  # noqa: E402
from test_capi_sync import order, z  # noqa: E402  the Meta test in ../meta-capi (this file is run as __main__)

UTC = dt.timezone.utc
NOW = dt.datetime.now(UTC)
CREATED = NOW - dt.timedelta(hours=3)
sha = lambda s: hashlib.sha256(s.encode()).hexdigest()   # noqa: E731

UPI = dict(method="UPI", tags=("GoKwik", "UPI"), financial="PAID", gateways=("Gokwik UPI",))
PPCOD = dict(method="Partial COD", tags=("GoKwik", "PPCOD-UPI"), financial="PARTIALLY_PAID", gateways=("Gokwik PPCOD",))


def amount(o, weight=0.7):
    return oa.build_event(o, weight)["data"]["amount"]


def args(**kw):
    base_args = dict(since=None, dry_run=True, validate=False, verbose=False, show=False)
    base_args.update(kw)
    return argparse.Namespace(**base_args)


CHECKS = []


def check(fn):
    CHECKS.append(fn)
    return fn


@check
def cod_and_partial_cod_are_sent_at_70_percent_in_paise():
    assert amount(order()) == 700000                                     # ₹10,000 on COD -> ₹7,000
    assert amount(order(total="900.0", **PPCOD)) == 63000                # partial COD: the weight is on the whole total
    assert amount(order(total="4350.0")) == 304500                       # no float dust: 4350 * 0.7 is 3044.9999… in binary


@check
def prepaid_is_sent_in_full():
    for method, tag, gateway in (("UPI", "UPI", "Gokwik UPI"), ("Cards", "Cards", "Gokwik Cards"), ("Snapmint", "Snapmint", "Gokwik Snapmint")):
        o = order(method=method, tags=("GoKwik", tag), financial="PAID", gateways=(gateway,))
        assert amount(o) == 1000000, method


@check
def cod_stays_cod_after_the_cash_is_collected():
    assert amount(order(financial="PAID", gateways=("manual",), tags=("COD", "GoKwik", "ORDER_CONFIRMED"))) == 700000


@check
def the_weight_comes_from_the_environment_and_not_from_metas():
    os.environ.pop("OPENAI_COD_VALUE_WEIGHT", None)
    os.environ["META_COD_VALUE_WEIGHT"] = "0.5"
    try:
        assert oa.cod_weight() == 0.7
        os.environ["OPENAI_COD_VALUE_WEIGHT"] = "0.6"
        assert oa.cod_weight() == 0.6 and base.cod_weight() == 0.5
        for bad in ("0", "1.5", "-0.5", "seventy"):
            os.environ["OPENAI_COD_VALUE_WEIGHT"] = bad
            try:
                oa.cod_weight()
            except SystemExit:
                continue
            raise AssertionError(f"{bad!r} was accepted")
    finally:
        os.environ.pop("OPENAI_COD_VALUE_WEIGHT", None)
        os.environ.pop("META_COD_VALUE_WEIGHT", None)


@check
def payload():
    o = order(attrs={"_oaiq_oppref": "click-123", "_oaiq_obref": "browser-ref-9"})
    e = oa.build_event(o, 0.7)
    assert e["id"] == "order_6123456789" and e["type"] == "order_created" and e["action_source"] == "web"
    assert e["timestamp_ms"] == int(CREATED.replace(microsecond=0).timestamp()) * 1000
    assert e["source_url"] == "https://www.preciouscarats.com/products/pukhraj"          # storefront domain, no query
    assert e["oppref"] == "click-123"                                                    # at event level, not in user
    assert e["user"] == {
        "emails_sha256": [sha("buyer@example.com")],
        "phone_numbers_sha256": [sha("919812345678")],                                   # "098123 45678" + country code
        "external_ids_sha256": [sha("27838005838194")],
        "first_names_sha256": [sha("asha")], "last_names_sha256": [sha("rao")],
        "cities": ["Navi Mumbai"], "regions": ["Maharashtra"], "postal_codes": ["400 703"], "countries": ["IN"],
        "ip_address": "2401:db8::1", "user_agent": "Mozilla/5.0", "obref": "browser-ref-9"}
    assert e["data"] == {
        "type": "contents", "amount": 700000, "currency": "INR",
        # item id = SKU (the feed's id); the fee line is left out; the unit price is what was charged
        "contents": [{"id": "YS-719", "name": "Pukhraj", "content_type": "product", "quantity": 1, "amount": 950000, "currency": "INR"}]}
    for v in e["user"].values():
        assert not isinstance(v, list) or len(v) <= 3
    assert all(isinstance(c["amount"], int) and isinstance(c["quantity"], int) for c in e["data"]["contents"])


@check
def an_order_without_a_click_id_has_no_oppref():
    e = oa.build_event(order())
    assert "oppref" not in e and "obref" not in e["user"]


@check
def the_click_id_falls_back_to_the_page_address():
    o = order(attrs={"full_url": "https://y1cavk-gh.myshopify.com/products/a?utm_content=Remarketing product ads&oppref=Ab%2FC%3D12&x=1#top"})
    assert oa.build_event(o)["oppref"] == "Ab/C=12"
    saved = order(attrs={"_oaiq_oppref": "from-cookie", "full_url": "https://www.preciouscarats.com/?oppref=from-url"})
    assert oa.build_event(saved)["oppref"] == "from-cookie"


@check
def names_follow_openais_rule():
    assert oa.norm_name(" O'Connor ") == "oconnor" and oa.norm_name("José  María") == "josémaría"
    assert oa.norm_name("Dr. A-B") == "drab" and oa.norm_name(None) == ""


@check
def a_bad_value_never_reaches_the_event():
    assert oa.valid_ip("203.0.113.7, 10.0.0.1") == "203.0.113.7" and oa.valid_ip("unknown") == "" and oa.valid_ip(None) == ""
    e = oa.build_event(order(attrs={"customer_ip": "not-an-ip", "user_agent": None}, phone="12345",
                             shippingAddress={"firstName": "A", "lastName": "", "phone": "+91 98123-45678", "city": "", "province": None,
                                              "zip": "40*07#03", "countryCodeV2": None}))
    u = e["user"]
    assert "ip_address" not in u and "user_agent" not in u and "cities" not in u and "regions" not in u
    assert u["postal_codes"] == ["400703"] and u["countries"] == ["IN"]
    assert u["phone_numbers_sha256"] == [sha("919812345678")]                             # the too-short order phone is dropped


@check
def at_most_three_values_per_list():
    o = order(phone="9000000001", shippingAddress={"firstName": "A", "lastName": "B", "phone": "9000000002", "city": "X", "province": "Y",
                                                   "zip": "1", "countryCodeV2": "IN"},
              billingAddress={"phone": "9000000003", "city": "X", "province": "Y", "zip": "1", "countryCodeV2": "IN"},
              customer={"legacyResourceId": "5", "email": "Other@Example.com ", "phone": "9000000004", "firstName": "A", "lastName": "B"})
    u = oa.build_event(o)["user"]
    assert u["phone_numbers_sha256"] == [sha("919000000001"), sha("919000000002"), sha("919000000003")]
    assert u["emails_sha256"] == [sha("buyer@example.com"), sha("other@example.com")]


@check
def orders_that_are_never_sent():
    assert oa.eligible(order(), NOW) is None
    assert oa.eligible(order(tags=("COD", "GoKwik", base.TAG)), NOW) is None             # sent to Meta says nothing about OpenAI
    assert oa.eligible(order(test=True), NOW) == "test order"
    assert oa.eligible(order(sourceName="web"), NOW) == "not a GoKwik order"
    assert oa.eligible(order(total="0.0"), NOW) == "zero total"
    assert oa.eligible(order(cancelledAt=z(NOW)), NOW) == "cancelled"
    assert oa.eligible(order(tags=("COD", "GoKwik", oa.TAG)), NOW) == "already sent"
    assert oa.eligible(order(created=NOW - dt.timedelta(days=7)), NOW) == "older than 7 days"
    assert oa.eligible(order(created=NOW - dt.timedelta(days=6, hours=23)), NOW) is None
    assert oa.eligible(order(created=NOW - dt.timedelta(seconds=60)), NOW) == "placed in the last 2 minutes"


def run_sync(orders, start, key="sk-test", answer=(200, '{"accepted_events":1}'), **kw):
    """cmd_sync with the network replaced: returns (exit code, searches, [(event, validate)], orders tagged)."""
    searches, sent, tagged = [], [], []
    real = (base.fetch_orders, oa.openai_send, oa.tag_order)
    base.fetch_orders = lambda q: (searches.append(q), orders)[1]
    oa.openai_send = lambda event, validate=False: (sent.append((event, validate)), answer)[1]
    oa.tag_order = tagged.append
    for name, value in (("OPENAI_CAPI_START", start), ("OPENAI_CAPI_KEY", key)):
        os.environ.pop(name, None)
        if value:
            os.environ[name] = value
    try:
        return oa.cmd_sync(args(**kw)), searches, sent, tagged
    finally:
        base.fetch_orders, oa.openai_send, oa.tag_order = real
        os.environ.pop("OPENAI_CAPI_START", None)
        os.environ.pop("OPENAI_CAPI_KEY", None)


@check
def nothing_is_sent_until_it_is_switched_on():
    assert run_sync([order()], start=None, dry_run=False) == (0, [], [], [])
    # switched on without the key: nothing sent, and the look says so
    assert run_sync([order()], start=z(NOW - dt.timedelta(hours=5)), key=None, dry_run=False) == (1, [], [], [])


@check
def a_real_run_sends_and_tags_from_the_switch_on_time():
    start = NOW - dt.timedelta(hours=5)
    code, searches, sent, tagged = run_sync([order(), order(**UPI)], start=z(start), dry_run=False)
    assert code == 0 and searches == [f"created_at:>='{z(start)}' -tag:{oa.TAG}"]
    assert [(e["data"]["amount"], validate) for e, validate in sent] == [(700000, False), (1000000, False)] and len(tagged) == 2
    # a real run cannot be pointed at orders from before the switch-on
    code, searches, sent, tagged = run_sync([], start=z(start), dry_run=False, since=z(start - dt.timedelta(days=2)))
    assert searches == [f"created_at:>='{z(start)}' -tag:{oa.TAG}"]


@check
def an_old_switch_on_time_reaches_back_just_under_seven_days():
    code, searches, sent, tagged = run_sync([], start="2026-10-15T14:23:00Z", dry_run=False)
    since = dt.datetime.strptime(searches[0].split("'")[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert abs((NOW - since) - oa.MAX_AGE) < dt.timedelta(minutes=1) and oa.MAX_AGE < dt.timedelta(days=7)


@check
def a_dry_run_sends_nothing_and_a_validation_stores_nothing():
    code, searches, sent, tagged = run_sync([order()], start=None)
    assert (code, sent, tagged) == (0, [], [])
    code, searches, sent, tagged = run_sync([order()], start=None, validate=True)
    assert code == 0 and [validate for e, validate in sent] == [True] and tagged == []   # checked by OpenAI, not tagged
    # a preview may look back before the switch-on time
    back = NOW - dt.timedelta(days=3)
    code, searches, sent, tagged = run_sync([], start=z(NOW), since=z(back))
    assert searches == [f"created_at:>='{z(back)}' -tag:{oa.TAG}"]


@check
def a_refused_event_is_not_tagged_and_is_tried_again():
    for answer in ((400, '{"error":"bad"}'), (0, "timed out"), (200, '{"accepted_events":0}')):
        code, searches, sent, tagged = run_sync([order()], start=z(NOW - dt.timedelta(hours=5)), dry_run=False, answer=answer)
        assert code == 1 and len(sent) == 1 and tagged == [], answer
    assert oa.accepted(200, "") and oa.accepted(202, "ok") and not oa.accepted(403, "error code: 1010")


@check
def the_log_of_a_refusal_keeps_the_order_and_the_answer_out():
    import contextlib
    import io
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        run_sync([order()], start=z(NOW - dt.timedelta(hours=5)), dry_run=False, answer=(400, '{"error":"buyer@example.com"}'))
    text = out.getvalue()
    assert "FAILED: HTTP 400" in text and "#1160" not in text and "buyer@example.com" not in text and "10000" not in text


@check
def the_check_event_is_a_valid_event():
    e = oa.build_event(oa.sample_order(NOW), 0.7)
    assert e["data"]["amount"] == 700000 and e["user"]["ip_address"] == "203.0.113.7" and oa.eligible(oa.sample_order(NOW), NOW) is None


if __name__ == "__main__":
    for fn in CHECKS:
        fn()
        print("ok  ", fn.__name__)
    print(f"{len(CHECKS)} checks passed")
