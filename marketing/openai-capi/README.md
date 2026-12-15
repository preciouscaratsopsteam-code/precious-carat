# OpenAI Conversions API (ChatGPT ads): `order_created` for every GoKwik order

Purchases on preciouscarats.com happen inside GoKwik's checkout, which the storefront (and so the
OpenAI browser pixel) never sees, so no `order_created` reaches OpenAI Ads from the browser. The
order is reported **server-side** instead: the job that already looks for new orders every few
minutes for Meta posts each one to OpenAI's Conversions API as well.

| Event | How it reaches OpenAI | Status |
|---|---|---|
| `page_viewed`, `contents_viewed` | browser pixel, `layout/theme.liquid` | live |
| `items_added`, `checkout_started` | browser pixel, `assets/oaiq-events.js` | live |
| `order_created` | **`openai_capi_sync.py` → Conversions API** (below) | built 15 Dec 2026; sends once it is switched on |

The other events have no server-side trigger in Shopify (nothing fires on a page view or an
add-to-cart outside the browser), and calling the Conversions API from the browser would publish
the key, so they stay on the pixel. OpenAI's list of standard events has nothing for payment
info, shipping info, cancellations or refunds; such a step could only go as a `custom` event, and
the payment step happens inside GoKwik's checkout, where only GoKwik can see it.

## `order_created` with a weighted value (15 Dec 2026)

Asked for on 14 Dec 2026: the value OpenAI gets says what an order is worth to us.

| Order | Value sent |
|---|---|
| Cash on delivery, and partial COD (a token paid upfront, the rest on delivery) | **70%** of the order total |
| Fully prepaid (UPI, card, Snapmint) | **100%** |

- Which order is which is decided by `payment_kind` in `../meta-capi/meta_capi_sync.py`, the rule
  the Meta Purchase uses: GoKwik's `Payment_Method` attribute first, then the `COD` / `PPCOD-…`
  tags and the gateway name; an order with none of these that was unpaid when placed counts as COD.
  Only the weight differs: Meta gets COD at 0.5 (`META_COD_VALUE_WEIGHT`), OpenAI at 0.7
  (`OPENAI_COD_VALUE_WEIGHT`, both set in `.github/workflows/meta-capi.yml`).
- The weight is on the event's `amount` only. Each line item keeps the price the buyer was charged.
- Sent: every GoKwik order that is not a test, not ₹0, not cancelled, at least 2 minutes old and
  less than 7 days old (OpenAI refuses older timestamps). An order cancelled before the job
  reaches it is never sent. Sent orders get the tag `oai-capi-sent`, so each goes out once;
  the event id is `order_<Shopify order id>` and OpenAI ignores a repeat with the same id.
- With the order go: SHA-256 of email, phone, first and last name and customer id, normalised as
  OpenAI's Conversions API page says; city, region, postcode, country, IP and user agent as they
  are; the ChatGPT click id (`oppref`) and the browser reference (`obref`) the theme saved on the
  cart; item ids = SKU, as in the product feed.
- It runs inside `.github/workflows/meta-capi.yml`, after each look for Meta: about every 3
  minutes, so an order reaches OpenAI 2 to 6 minutes after it is placed. A failure here is listed
  in the run's summary and never stops the Meta chain. Logs are public: totals only.

### Switching it on

Nothing is sent until both of these exist in the GitHub repository:

1. **The key.** Ads Manager → Conversions → Conversion keys → copy the "Order Created" key (an
   `sk-svcacct-…` key; the briefing PDF of October lists the same four keys). Then in a terminal
   in this repository: `gh secret set OPENAI_CAPI_KEY` and paste it at the prompt. Never put it
   in a file that is committed. Keys belong to the pixel, not to one event: on 13 Oct 2026 the
   Order Created key was accepted for this event with `validate_only`.
2. **A check.** Actions → "Meta CAPI purchase sync" → Run workflow with **dry run** and
   **openai_validate** ticked. The summary must show
   `openai: key and event accepted (validate_only, nothing stored)` and a line
   `validated N … failed 0` for the recent orders. Nothing is stored at OpenAI, no order is tagged.
3. **The switch.** `gh variable set OPENAI_CAPI_START --body 2026-12-15T00:00:00Z` (orders placed
   from this moment on are sent). The time may lie up to 7 days back: no one has reported those
   orders to OpenAI, so they are sent once, each with its own order time. A run reads the variable
   when it starts, so it applies with the next run (within 55 minutes), or at once if the run in
   progress is cancelled and one is started by hand with dry run unticked.
4. **Look in OpenAI.** Ads Manager → Conversions → Event Stream → Start polling: `order_created`
   with source `server_to_server` (the pixel's own events show `pixel_sdk`) after the next order.
   The warning "No server-to-server events in the last 24 complete UTC hours" clears once an
   order has been sent in a complete UTC day; on days without an order it comes back.

To switch it off: `gh variable delete OPENAI_CAPI_START` (applies with the next run).

### By hand

```bash
python3 marketing/openai-capi/test_capi_sync.py                        # the rules, no network
# with SHOPIFY_SHOP, SHOPIFY_CLIENT_ID, SHOPIFY_CLIENT_SECRET, OPENAI_CAPI_KEY in .env at the repo root:
python3 marketing/openai-capi/openai_capi_sync.py check                # Shopify access + the key (made-up event, nothing stored)
python3 marketing/openai-capi/openai_capi_sync.py sync --dry-run --verbose --since 2026-12-08T00:00:00Z
python3 marketing/openai-capi/openai_capi_sync.py send --order "#1164" --validate --show   # one order, checked by OpenAI, not stored
```

## Files

| File | Purpose |
|---|---|
| `openai_capi_sync.py` | The job: reads new orders, weights the value, posts `order_created`, tags the order. |
| `test_capi_sync.py` | Rules check for it, no network. |
| `flow-order-created-body.liquid`, `render_test.py` | Older alternative, **not in use and not weighted**: a body for Shopify Flow's Send HTTP request action, and its local test. See the end of this page. |
| `../../assets/oaiq-events.js` | Theme side: copies the click id (`__oppref` cookie / `?oppref=`) and browser ref (`__obref`) onto the cart as `_oaiq_oppref` / `_oaiq_obref` so the order carries them, and fires `checkout_started` when a GoKwik button is pressed. |

## How attribution works

- OpenAI appends `?oppref=…` to ad landing URLs. The pixel stores it in the `__oppref` cookie
  (30 days) and creates a `__obref` browser reference (365 days).
- The theme copies both onto the cart at add-to-cart and at checkout start. Shopify / GoKwik carry
  cart attributes onto the order as `customAttributes`; the job reads `_oaiq_oppref` →
  event `oppref` and `_oaiq_obref` → `user.obref`.
- Fallback: GoKwik records the page the checkout started from as `full_url`; if that URL still has
  `oppref=` the job takes it from there (GoKwik's Buy Now bypasses the cart, so this is the
  only route for those orders).
- Matching also uses hashed email/phone/name and raw city/region/postcode/country/IP/user agent,
  all normalised exactly as OpenAI's CAPI docs specify.
- If a browser `order_created` ever fires again (Shopflo thank-you page), it uses the same
  `event_id` (`order_<id>`), so OpenAI deduplicates.

Smoke test of the theme side: open `https://www.preciouscarats.com/?oppref=test123`, add a gem to
the cart, then in the console run `fetch('/cart.js').then(r=>r.json()).then(c=>console.log(c.attributes))`
→ `_oaiq_oppref: "test123"` and `_oaiq_obref: "…"`.

## Troubleshooting

| Symptom | Cause / fix |
|---|---|
| Run summary: `openai: FAILED: HTTP 400` | OpenAI refused the event. Run `send --order "#…" --validate` by hand (or a dry run with **openai_validate** and **verbose** ticked; that log is public) to see its answer. One bad field refuses the whole event. |
| `HTTP 401` | Wrong or revoked key in the secret `OPENAI_CAPI_KEY`. |
| `HTTP 403` `error code: 1010` | OpenAI's edge blocks some user agents (Python-urllib's default is one). The job sends its own; if that changes, set another in `USER_AGENT`. |
| Summary says sent, nothing in Ads Manager | The event stream shows the last ~15 minutes only; check Insights for attributed conversions later. `validate_only` events never appear. |
| `switched on, but the secret OPENAI_CAPI_KEY is missing` | Step 1 above. |

## Older alternative: Shopify Flow (not in use)

Written on 13 Oct 2026, before the order job existed. It is not running: on 14 Dec 2026 Ads
Manager had received no `order_created` at all, and no order carries the tag its second step
adds. It sends the **full** order value. Do not switch it on next to the job: both use the event
id `order_<order id>`, OpenAI keeps whichever arrives first, and Flow runs within seconds, so
every order would count at 100%.

### One-time setup in Shopify admin (about 10 minutes)

Store plan is **Grow**, which includes Flow's Send HTTP request action (Grow / Advanced / Plus only).

1. **Secret.** Shopify admin → Apps → **Flow** → ⚙ Settings → **Secrets** → Add secret.
   Handle `openai_capi_key`, value = `OPENAI_CAPI_KEY` from `.env` (the Order Created key).
2. **Workflow.** Flow → Create workflow.
   - **Trigger:** `Order created`.
   - **Condition** (add both, "all conditions must be met"):
     `order / test` **is false**, and `order / totalPriceSet / shopMoney / amount` **greater than** `0`
     (keeps GoKwik's ₹0 test orders out).
   - **Action:** `Send HTTP request`
     - HTTP method: `Post`
     - URL: `https://bzr.openai.com/v1/events?pid=KsuZ4be3mKakGLLBexox2n`
     - Headers:
       `Authorization` = `Bearer {{secrets.openai_capi_key}}`
       `Content-Type` = `application/json`
     - Body: paste the whole of `flow-order-created-body.liquid`.
     - On client error (4XX): `Fail` (a bad body will not get better by retrying).
     - On server error (5XX or 429): `Retry`.
   - **Second action** (optional but recommended): `Add order tags` → `oai-capi-sent`. Flow only runs it after
     the HTTP step succeeded, so the tag on an order proves the event went out without opening run history
     (and it is visible through the Admin API, which run history is not).
   - Name it `OpenAI CAPI — order_created`, **Turn on workflow**.
3. **Test on a real order.** Admin → Orders → open any order from the **last 7 days** (OpenAI rejects
   older timestamps) → ⋯ More actions → **Run Flow automation** → pick the workflow → Run.
   Then Flow → the workflow → **Run history**: the HTTP step should show `200` and
   `{"accepted_events":1}`. Re-running on the same order is harmless: OpenAI keeps the first event
   with a given id and ignores the rest.
   To rehearse without recording anything, change `"validate_only": false` to `true` in the body
   first, run, then set it back to `false`.
4. **Check in OpenAI.** Ads Manager → Conversions → the pixel's event stream: `order_created` with
   source `server_to_server` (the pixel's own events show `pixel_sdk`). The "Order Created"
   conversion event (`6a994400…`) is already attached to the campaign; nothing to change there.
   Note: the briefing PDF lists the same conversion-event ID for "Item Added" and "Checkout started";
   those IDs are only used to attach an event type to a campaign, never sent in a payload, but worth
   re-checking in Ads Manager.
