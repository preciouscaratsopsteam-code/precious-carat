# Meta Conversions API — server-side events for orders

Two jobs live in this folder:

| Job | Events | State on 5 Dec 2026 |
|---|---|---|
| `meta_order_stages.py` | `OrderConfirmed`, `OrderShipped`, `OrderDelivered`, `OrderCancelled`, `OrderRTO` | live, see [Order-status events](#order-status-events-26-nov-2026) |
| `meta_capi_sync.py` | `Purchase` with a weighted value (cash on delivery at half its total) | **live since 5 Dec 2026, 09:42 UTC**, and the only Purchase Meta receives for GoKwik orders: GoKwik's own Purchase is switched off in its dashboard and the browser one is dropped by the pixel guard. Since 5 Dec it looks for new orders every 3 minutes, so a Purchase reaches Meta about 2 to 6 minutes after the order. See [Purchase with a weighted value](#purchase-with-a-weighted-value-3-dec-2026). |

## Order-status events (26 Nov 2026)

Brief: "Precious Carats — Meta post-purchase events (developer brief)", 26 Nov 2026. Only about
22% of Meta-attributed orders get delivered (most are COD; many are cancelled or returned), so
Meta is told which orders were real. Purchase and every other existing event are untouched.

**What runs.** `.github/workflows/meta-order-stages.yml` runs `meta_order_stages.py sync` on a
5-minute schedule. Each run reads the orders Shopify changed in the last 7 days and sends each
stage once:

| Event | Fires when | Event time |
|---|---|---|
| `OrderConfirmed` | Prepaid: the order is placed and paid. COD: tag `ORDER_CONFIRMED` or `CODConfirmed`, or the first shipment if the tag never came. Never for a cancelled order. | Prepaid: order time. COD: the order's last update when the tag is seen (adding the tag updated the order, so the tag is not later), and never later than the first shipment. |
| `OrderShipped` | First fulfilment that is not cancelled, unless the order is cancelled. | Fulfilment created. |
| `OrderDelivered` | A fulfilment event with status `DELIVERED`, and no order tag containing `RTO` (order #1046 showed Delivered for a parcel that had come back). | The DELIVERED event. |
| `OrderCancelled` | `cancelledAt` is set. | `cancelledAt`. |
| `OrderRTO` | Any order tag starting with `RTO` (Shiprocket: `RTO Initiated via Shiprocket`, …). | The shipment's `FAILURE` event, which Shiprocket writes together with the tag (7 of 7 RTO orders checked); if there is none, the order's last update. |

Skipped entirely: test orders, orders tagged `capi-test`, orders with neither email nor phone.

**How often it really runs.** GitHub treats the 5-minute schedule as a wish. The previous
5-minute job in this repository (`meta-capi.yml`, 15–24 Oct 2026) was started 57 times in 9
days: about 6 runs a day, median gap 3.6 hours, longest 7.3 hours. Expect the same here, so an
event reaches Meta up to a few hours after the status changed. Its `event_time` is still the
moment of the change, and nothing is lost unless runs stop for more than 7 days. If events must
arrive within minutes, the trigger has to move off GitHub's scheduler (for example a Cloudflare
Worker cron that starts this workflow, or Shopify Flow); the script itself would not change.
In the week to 5 Dec the schedule started this job 1 to 3 times a day, with gaps up to 16 hours.
The Purchase job no longer waits for the schedule: see [How the job works](#how-the-job-works).

**Payload** (same for all five): `event_id` = `<order id>_<stage>` (`…_confirmed`, `_shipped`,
`_delivered`, `_cancelled`, `_rto`), `action_source` `website`, `event_source_url`
`https://preciouscarats.com`; hashed `em`, `ph` (digits with country code), `fn`, `ln`, `ct`,
`st`, `zp`, `country` from the shipping address, hashed `external_id` (Shopify customer id);
unhashed `fbp`, `fbc`, `client_ip_address`, `client_user_agent`; `value` = order total minus
refunds, `currency`, `order_id` = order name, `content_ids` = Shopify variant ids with
`content_type` `product`, `payment_type` = `prepaid` or `cod`.

- **`content_ids` are variant ids** because that is the catalogue's item id (checked in the
  catalogue and in the pixel's ViewContent on 26 Nov). `meta_capi_sync.py` used
  `shopify_IN_<product>_<variant>`, which does not match this catalogue.
- **`fbp` / `fbc`** come from order attributes `_fbp` / `_fbc`. `assets/oaiq-events.js` copies the
  two Meta cookies onto every new cart at add-to-cart and again at checkout start (checked on the
  live store on 26 Nov, first and second cart in one browser), and GoKwik carries cart
  attributes to the order (the OpenAI attribute `_oaiq_obref` written the same way is on 34 of the
  last 40 orders). Orders placed before 26 Nov have neither. If only an `fbclid` is in GoKwik's
  `full_url` attribute, `fbc` is built as `fb.1.<order time in ms>.<fbclid>`; none of the last 40
  orders had one.
- **IP and user agent** are GoKwik's `customer_ip` / `user_agent` order attributes.
- **`payment_type` may not reach reports.** Meta runs this dataset in protected data mode (its
  pixel script strips page URLs to the domain and drops custom parameters outside an allow-list;
  `value`, `currency`, `order_id`, `content_ids`, `content_type` are on the list, `payment_type`
  is not). It is sent as the brief asks; whether Meta keeps it on server events was not verified.

**State.** Order metafield `meta_capi.order_stages` (JSON), one entry per stage:
`{"shipped": {"status": "sent", "event_time": 1795700000, "at": "…"}}`. The job writes `pending`
before it posts to Meta and `sent` after, so a stage whose record cannot be saved is never sent,
and a `pending` one left by a failed run is retried with the same event id and time. Deleting the
metafield makes the job send that order's due stages again.

**Switch-on time.** `META_STAGES_START` in the workflow file (2026-11-26T07:59:00Z). A status change before it is never
sent (no back-fill), and `OrderConfirmed` is only sent for orders placed after it, because a
confirmation tag carries no timestamp. Meta refuses events older than 7 days, so after an outage
longer than that the missed changes are dropped (`too old` in the run's totals).

**New event names must be confirmed in Events Manager.** This dataset has Meta's data
restrictions ("core setup") on, and on such a dataset Meta blocks every new custom event until
someone with full control confirms it: Events Manager → the dataset → Settings → Data controls →
Manage event blocking → Review. The API still answers `events_received`, so the job cannot tell.
The 16 events sent on 26-29 Nov were dropped this way. The five names were confirmed on 29 Nov
and events sent since then are counted. On 3 Dec the 14 dropped events still inside Meta's 7-day
limit were sent again, by setting their records in the metafield from `sent` to `pending` (the job
then retries them with the original time), and Meta counted all 14; the other 2 had expired. The
same applies to any event name added later.

**Logs.** This repository is public and so are its Actions logs, so scheduled runs print totals
only. Order numbers and stages appear only with the `verbose` input.

```bash
python3 marketing/meta-capi/test_order_stages.py          # rules check, no network
# Actions → "Meta order-status events" → Run workflow:
#   mode=check                                   credentials and scopes
#   dry_run + verbose                            list what would be sent now
#   order=#1127, test_code=TEST12345, dry_run off  one order to Events Manager → Test events
```

Secrets are the ones `meta_capi_sync.py` uses: `SHOPIFY_SHOP`, `SHOPIFY_CLIENT_ID`,
`SHOPIFY_CLIENT_SECRET` (app needs `read_orders` + `write_orders`), `META_PIXEL_ID`,
`META_CAPI_TOKEN`.

---

# Purchase with a weighted value (3 Dec 2026)

Brief (3 Dec 2026): Meta should learn that a prepaid order is worth more than a cash-on-delivery
order, so the Purchase value it receives is weighted.

| Order | Value sent to Meta |
|---|---|
| Prepaid (UPI, cards, Snapmint, …) | the order total |
| Cash on delivery | 0.5 × the order total (a ₹10,000 pukhraj is sent as ₹5,000) |
| Partial COD (a token paid upfront, the rest on delivery) | 0.5 × the order total, like COD (decided 3 Dec; the brief names only COD and prepaid, and 1 of the last 97 orders was Partial COD) |

The weight is `META_COD_VALUE_WEIGHT` in `.github/workflows/meta-capi.yml`. For scale: of 51 COD
orders placed 10 Oct-19 Nov 2026, 10 were delivered and paid (18% of their value), 26 were
cancelled, 13 came back (RTO) and 2 were still open on 3 Dec; none of the 13 prepaid orders was
cancelled or came back.

**What it steers.** Only ad sets whose performance goal is "maximise value of conversions". On
3 Dec the one active ad set (`DynamicRetargetingAds_Purchase`, campaign `8x_Remarketing_Purchase`)
has that goal. An ad set that maximises the number of purchases ignores the value.

**It has to be the only Purchase.** Meta merges two Purchases only when they share an event id.
GoKwik's browser and server Purchase were merged with each other (Ads Manager showed one purchase
per order, at the order total, on 27-29 Nov). The weighted event carries the Shopify order id,
which neither of them uses, so Meta would count it next to them. Hence all three had to change:

| Sender | Value | State |
|---|---|---|
| GoKwik's checkout script in the browser (`fbq` Purchase, id `Gokwik_…`), plus the server copy Meta makes of every browser event | full | dropped by `snippets/meta-pixel-guard.liquid` since 3 Dec 2026, 15:51 UTC |
| GoKwik's server (KwikAds → Meta), one per order | full | switched off by the store by 5 Dec 2026 in GoKwik's dashboard: Checkout settings → Integrations → Ads & Analytics → Meta Ads → "Select events to be tracked", Purchase unticked. Initiate Checkout and Add Payment Info stay ticked. |
| `meta_capi_sync.py` (this job) | weighted | on since 5 Dec 2026, 09:42 UTC (`META_CAPI_START`) |

## How it was switched on

1. **Browser guard**, 3 Dec 2026: `snippets/meta-pixel-guard.liquid` went live at 15:48 UTC and its
   `{% render %}` line in `layout/theme.liquid` at 15:51 UTC, in two pushes because Shopify's
   GitHub sync does not apply a push in one step.
2. **GoKwik**, by 5 Dec: Purchase unticked in GoKwik's Meta Ads integration (table above).
3. **This job**, 5 Dec 09:43 UTC: `gh variable set META_CAPI_START --body 2026-12-05T09:42:00Z`, then
   `gh workflow enable meta-capi.yml`. Orders placed before that time are never sent. No order
   was placed between 1 Dec and the switch-on, so none was reported twice and none was missed.
4. **Check**, 5 Dec: a dry run from the switch-on time found nothing to send, and a dry-run
   preview of the last 7 days read 7 orders (1 COD to send, 6 cancelled). Still to see on the
   first real order: one server Purchase in Meta and no browser Purchase.
5. **Minutes instead of hours**, 5 Dec: the workflow was changed to look for new orders every
   3 minutes around the clock ([How the job works](#how-the-job-works)), because the schedule
   alone would have delivered a Purchase up to 16 hours late.

**To switch it off again:** `gh workflow disable meta-capi.yml` (Actions → *Meta CAPI purchase
sync* → ⋯ → Disable workflow). The run in progress sees it within 3 minutes and stops, and no new
run starts. Then tick Purchase again in GoKwik's Meta Ads integration.

**To switch it on again:** `gh workflow enable meta-capi.yml`, then start a run:
`gh workflow run meta-capi.yml -f dry_run=false` (Actions → Run workflow, *dry run* unticked).
Without that start the schedule begins one, hours later at worst.

**To change the start time or the COD weight:** set the variable `META_CAPI_START` again, or edit
`META_COD_VALUE_WEIGHT` in the workflow file. A run reads both when it starts, so the change
applies from the next run, within the hour. An order already tagged `meta-capi-sent` is never
sent twice.

**Dry run:** Actions → *Meta CAPI purchase sync* → Run workflow with *dry run* counts what the
next look would send, split by payment. It can run next to the real run.

## What changes in Meta's numbers

- Purchase value and ROAS in Ads Manager drop, by design: on the orders of Oct-Dec 2026 the
  weighted total is 58% of the real one. Compare revenue in Shopify, not in Ads Manager.
- A Purchase reaches Meta about 2 to 6 minutes after the order (GoKwik reported it the moment it
  was placed). Its event time is the order time. An order cancelled inside those minutes is
  never sent.
- If the chain of runs breaks (below), Purchases arrive hours late until the schedule restarts
  it, as they did before 5 Dec. Nothing is lost unless no run happens for 7 days.

## How the job works

`.github/workflows/meta-capi.yml` runs `meta_capi_sync.py sync --no-state` on a hosted runner. Each
look: Admin API token via the preciouscarats app's client-credentials grant → orders placed after
`META_CAPI_START` (and within Meta's 7-day limit) without the `meta-capi-sent` tag → for each
GoKwik order that is not a test, not ₹0, not cancelled and at least 2 minutes old: POST the
Purchase to Meta → tag the order. The tag is the state, so looks are idempotent.

Since 15 Dec 2026 each look can also report the order to OpenAI Ads as `order_created`
(`../openai-capi/openai_capi_sync.py`: its own weight, tag `oai-capi-sent` and switch
`OPENAI_CAPI_START`; see `../openai-capi/README.md`). It uses `payment_kind` and the Shopify
helpers of `meta_capi_sync.py`, so the rule for what counts as COD lives here only. It runs
after the Meta look and its outcome never stops or fails the chain of runs.

**Timing (5 Dec 2026).** Meta's guidance for Conversions API events is within 1 hour for sales
and catalogue ads ([recommended and maximum delay times](https://www.facebook.com/business/help/801591810609156));
after that, delivery optimisation gets worse. GitHub's schedule cannot keep that: it starts a
`*/5` workflow in this repository 1 to 6 times a day. So the workflow keeps itself going:

- A real run looks for new orders every 3 minutes (`POLL_SECONDS`) for 55 minutes (`RUN_MINUTES`),
  then starts the next run and ends. There is always one run in progress in Actions; that is
  normal. Its summary lists only the looks that sent something or went wrong.
- An order waits until it is 2 minutes old (`SETTLE_SECONDS` in the script). This is a
  precaution: whether GoKwik writes the payment attributes and tags when it creates the order or
  just after has not been observed.
- The schedule is the safety net. A scheduled run that finds an older run still going leaves
  after a minute; if none is going (a run failed, was cancelled, or could not start its
  successor), it becomes the new run. So does a run started by hand.
- A run stops with a red mark, and starts no successor, after 5 looks in a row went wrong (for
  example an expired token). GitHub sends its failure email only for a run that the schedule or
  a person started, so the email can come hours after the first red run. After the fix, start a
  run by hand.
- This keeps one hosted runner busy around the clock, which is free for a public repository. It
  is more than GitHub's scheduler would have used, so if GitHub ever limits it, the alternative
  is to let Shopify Flow start the workflow on "Order created" (Send HTTP request, `POST`
  `https://api.github.com/repos/<owner>/<repo>/actions/workflows/meta-capi.yml/dispatches`, body
  `{"ref":"main","inputs":{"dry_run":"false","run_minutes":"1"}}`, a GitHub token with Actions
  write access as a Flow secret) and remove the hand-over step. Not set up and not tested.

- **Payment type** comes from GoKwik's `Payment_Method` order attribute (`Cash on Delivery`,
  `Partial COD`, `UPI`, `Cards`, `Snapmint`), which agreed with GoKwik's `COD` / `PPCOD-…` tags on
  all 100 orders checked. The financial status is not used: a COD order turns `PAID` once the
  courier's cash is recorded.
- **Payload**: `event_id` = the Shopify order id, `event_time` = the order time, `value` = the
  weighted total, `currency`, `order_id`, `content_ids` / `contents` = Shopify variant ids (the
  catalogue's item id) with the prices charged, hashed email / phone / name / address /
  `external_id`, and GoKwik's `customer_ip` / `user_agent`, `_fbp` / `_fbc` order attributes.
  `event_source_url` is the page GoKwik recorded, moved to `www.preciouscarats.com` (GoKwik stores
  the myshopify.com address).
- **Logs** are public: runs print totals only; order numbers and values need the `verbose` input.

Secrets: `SHOPIFY_SHOP`, `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `META_PIXEL_ID`,
`META_CAPI_TOKEN` (system-user token). Variable: `META_CAPI_START`.

```bash
python3 marketing/meta-capi/test_capi_sync.py             # rules check, no network
# with the five secrets in .env at the repo root:
python3 marketing/meta-capi/meta_capi_sync.py token                       # check both credentials
python3 marketing/meta-capi/meta_capi_sync.py sync --dry-run --verbose --since 2026-12-01T00:00:00Z
python3 marketing/meta-capi/meta_capi_sync.py send --order "#1068" --test-code TEST12345   # Test events only
```

## Background: why GoKwik orders need a server-side Purchase (15 Oct 2026)

GoKwik orders are created through the Admin API by the GoKwik app (order `sourceName` =
`430003159041`, no channel, no customer journey). They never pass through Shopify checkout, so
Shopify's `checkout_completed` customer event never fires for them, and that event is the only
trigger for the two Shopify-side Purchase senders:

| Sender | What it is | Purchase for GoKwik orders? |
|---|---|---|
| Meta's own Shopify pixel (id 731517773390305, sales-channel app) | web pixel on `checkout_completed`, value = checkout total | never fires |
| GoKwik **KwikPass** web pixel (`enabledEvents: Purchase,InitiateCheckout,AddPaymentInfo`) | renames Shopify events to Meta names, posts to `gkx.gokwik.co/ka/api/v1/e/op5` (KwikAds), value = checkout total | never fires |
| Custom pixel 196706674 | Bing UET only | n/a |
| Theme code | only a Meta `Contact` event on WhatsApp clicks; GoKwik snippet's `fbpixel` setting is blank | n/a |
| **GoKwik backend → Meta CAPI (KwikAds, `platform=META, isActive=true`)** | server event sent by GoKwik when it confirms the order | yes |

In October GoKwik's server event arrived without a value, and this job was built to send one; it
ran from 15 to 24 Oct (last order tagged `meta-capi-sent`: #1079) and was then disabled. GoKwik's
event has carried the order total since: Ads Manager showed purchase values on 6-24 Nov, when the
browser Purchase was blocked and GoKwik's server event was the only one.

## Files

| File | Purpose |
|---|---|
| `meta_capi_sync.py` | The Purchase job (above): polls orders, weights the value, posts, tags. |
| `test_capi_sync.py` | Rules check for it, no network. |
| `meta_order_stages.py`, `test_order_stages.py` | The order-status events and their rules check. |
| `flow-order-created-body.liquid` | Older alternative: body for a Flow **Send HTTP request** action that posts the Purchase to Meta directly. **Not weighted** and still on the old `shopify_IN_<product>_<variant>` ids, so do not use it as it is. |
| `render_test.py` | Renders that Flow body locally against a GoKwik-shaped order; `--validate --test-code …` sends it to Meta as a **test event**. |

## Alternative: Shopify Flow posting to Meta directly (not in use, not weighted)

Kept for reference. It sends the full order total; the weighting lives only in `meta_capi_sync.py`.

1. **Access token.** Meta Events Manager → the pixel (731517773390305) → Settings → Conversions API
   → *Generate access token*. Put it in `.env` as `META_CAPI_TOKEN` (for the local test) and in
   Shopify admin → Apps → **Flow** → ⚙ Settings → **Secrets** → Add secret, handle
   `meta_capi_token`.
2. **Local test (optional).** Events Manager → Test events → copy the `TEST…` code, then
   `python3 marketing/meta-capi/render_test.py --validate --test-code TEST12345` → the event
   appears in the Test events pane with value ₹8,200 and every match key.
3. **Workflow.** Flow → Create workflow.
   - **Trigger:** `Order created`.
   - **Conditions** (all must be met): `order / test` is false; `order / totalPriceSet / shopMoney / amount`
     greater than `0`; `order / sourceName` equals `430003159041` (GoKwik only — Shopify-checkout
     orders already get their Purchase from Meta's pixel, browser and server).
   - **Action:** `Send HTTP request` — method `Post`,
     URL `https://graph.facebook.com/v21.0/731517773390305/events`,
     header `Content-Type: application/json`, body = this folder's `.liquid` file
     (it reads `{{ secrets.meta_capi_token }}`). 4XX → Fail, 5XX/429 → Retry.
   - **Second action:** `Add order tags` → `meta-capi-sent` (runs only after a 200, so the tag
     proves delivery without opening run history).
   - Name `Meta CAPI — Purchase (GoKwik orders)`, turn on.
4. **Verify.** Orders → a GoKwik order from the last 7 days → ⋯ → Run Flow automation → this
   workflow. Run history shows `200 {"events_received":1,…}`; Events Manager → the pixel →
   Purchase → event details shows value, currency, `order_id`, connection method *Server*,
   partner `preciouscarats-shopify-flow`.
5. **Then** confirm GoKwik's own Purchase is either deduplicated (same event id) or switched off.

## Notes

- A cancellation after the Purchase was sent is not retracted (Meta has no refund event for CAPI
  dedup at this level); `OrderCancelled` from the order-status job reports it.
- `fbp` / `fbc` are only sent if the `_fbp` / `_fbc` order attributes exist (`assets/oaiq-events.js`
  copies the cookies to the cart; 10 and 7 of the 12 orders placed 26 Nov-1 Dec had them).
