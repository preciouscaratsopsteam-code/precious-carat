# Precious Carats — project guide

Last updated: 20 December 2026

This repository holds the online store of **Precious Carats** ([www.preciouscarats.com](https://www.preciouscarats.com)), a Delhi gemstone house that sells natural, certified gemstones for Vedic astrology, jewellery and collecting. It contains three things:

1. **The Shopify theme** that renders the storefront (custom-built, not a marketplace theme).
2. **Automation** that reports orders to ad platforms and keeps product feeds current (GitHub Actions and Python scripts).
3. **Records of one-off work**: SEO projects, schema fixes, data migrations, with their scripts and backups.

Read [Deploying](#deploying-read-this-before-any-push) before you push anything. A push to `main` changes the live store.

## Contents

- [At a glance](#at-a-glance)
- [How the pieces fit together](#how-the-pieces-fit-together)
- [Repository layout](#repository-layout)
- [Deploying](#deploying-read-this-before-any-push)
- [The storefront theme](#the-storefront-theme)
- [Tracking and ad platforms](#tracking-and-ad-platforms)
- [Automation (GitHub Actions)](#automation-github-actions)
- [Product feeds](#product-feeds)
- [One-off projects and their records](#one-off-projects-and-their-records)
- [Other tools in the repo](#other-tools-in-the-repo)
- [Branches](#branches)
- [Working locally](#working-locally)
- [Known limits and open items](#known-limits-and-open-items)
- [Glossary](#glossary)

## At a glance

| | |
|---|---|
| Store | www.preciouscarats.com, about 5,100 active products, almost all one-of-a-kind gems |
| Platform | Shopify (Grow plan), one market (India), prices and billing in INR only |
| Theme | Custom theme "Precious Carats", live theme name `precious-carat/main` |
| Repository | `preciouscaratsopsteam-code/precious-carat` on GitHub, **public**, default branch `main` |
| Deploy | Shopify's GitHub integration: every push to `main` is applied to the live theme |
| Checkout | GoKwik (India only): cash on delivery, partial COD, UPI, cards, Snapmint EMI |
| Shipping | Shiprocket and Blue Dart |
| Ads and analytics | Meta, OpenAI Ads (ChatGPT), Google (GA4, Merchant Center), Microsoft (Clarity, Bing UET) |
| Background jobs | GitHub Actions in this repo; no server of our own |
| Languages | Liquid, plain JavaScript and CSS (no build step); Python 3 standard library for scripts |
| DNS | GoDaddy |

## How the pieces fit together

```
Shopper ──> preciouscarats.com  (Shopify storefront, rendered by this theme)
               │                     └─ browser pixels: Meta, GA4, Clarity, Bing UET, OpenAI
               │ add to cart
               ▼
           GoKwik checkout (popup) ──> GoKwik creates the order in Shopify
                                            │
                          GitHub Actions in this repo read new orders
                            ├─> Meta Conversions API    Purchase (weighted value), order-status events
                            └─> OpenAI Conversions API  order_created (weighted value)

Catalogue ──> feed templates in the theme (/collections/all?view=…) ──> Python scripts ──> OpenAI Ads feed (SFTP)

GitHub main ──(Shopify GitHub integration)──> live theme
Theme editor in Shopify admin ──> comes back to GitHub as "Update from Shopify" commits
```

The point that shapes most of the automation: **GoKwik orders never pass through Shopify's own checkout.** Shopify's `checkout_completed` event therefore never fires, and no app pixel can report a purchase. Purchases are reported from the server side by the jobs in this repo.

## Repository layout

| Path | What it is |
|---|---|
| [layout/](layout/) | `theme.liquid` (every page's shell: head tags, pixels, global scripts) and `password.liquid` |
| [templates/](templates/) | One file per page type. JSON templates list sections; `.liquid` templates render feeds and other non-HTML output |
| [sections/](sections/) | Page building blocks (41 Liquid sections, 2 section groups for header and footer) |
| [snippets/](snippets/) | Reusable partials: product card, filters, SEO tags, per-gem editorial copy, pixels |
| [assets/](assets/) | CSS, JavaScript, and about 26,000 jewellery design images (1.5 GB) |
| [config/](config/) | Theme settings: the schema and the saved values |
| [locales/](locales/) | English strings |
| [.github/workflows/](.github/workflows/) | The four scheduled or triggered jobs |
| [marketing/](marketing/) | Event jobs, feed scripts, SEO project records, the marketing playbook |
| [scripts/](scripts/) | `build_customizer_index.py`, which builds the design index for the jewellery customiser |
| [clarity-mcp/](clarity-mcp/) | Small local tool that lets an AI assistant read Microsoft Clarity data |
| [workers/](workers/) | A Cloudflare Worker template (WhatsApp proxy); not in use |
| [shopify-files-upload.js](shopify-files-upload.js) | Bulk-uploads a folder of images to Shopify Files |
| [ASSET-NAMING.md](ASSET-NAMING.md) | The file-naming rule for customiser design images |

Only the seven theme folders (`layout`, `templates`, `sections`, `snippets`, `assets`, `config`, `locales`) are synced to Shopify. Everything else lives in GitHub only.

## Deploying (read this before any push)

The live theme is connected to `main` through Shopify's GitHub integration. There is no staging step in between.

| Rule | Why |
|---|---|
| **A push to `main` is a release.** | Shopify applies it to the live theme. Small pushes are usually live in 5 to 12 minutes. |
| **Pull before you start.** | Edits made in the Shopify theme editor or code editor are committed back to `main` by Shopify as "Update from Shopify". More than a third of the commits in this repo arrive that way. |
| **Never delete a file in the same push that stops using it.** | Shopify applies deletions several minutes before edits. Removing a snippet together with its `{% render %}` line put a "Liquid error" on every live page for about ten minutes (26 Nov 2026). Push the edit, confirm it is live, then push the deletion. |
| **Never push Liquid that depends on assets that are not live yet.** | A large image push can take hours to apply (about 1,700 files took most of a day on 15 Nov 2026), while a small code push overtakes it. Push assets first and confirm them. |
| **Shopify only applies files a push changes.** | If the live theme drifts from the repo, an unchanged file is not re-sent. It needs a real change, or "Reset to last commit" on the theme card in admin. |
| **Check the live site after every push.** | Open a product, a collection and the cart in a real browser and search the page source for "Liquid error". The storefront's bot filter answers `curl` and unusual user agents with 403 or 429, so scripted checks need a headless browser. |
| **The repo is public.** | Never commit a key, token or password. GitHub Actions logs are public too, so jobs print totals only: no order numbers, amounts or customer details unless a run is started with `verbose`. |

To try a change without touching the live theme, copy the theme in Shopify admin and preview the copy (`?preview_theme_id=<id>`).

## The storefront theme

A custom Online Store 2.0 theme. No framework and no bundler: the browser loads the files in `assets/` as they are.

### What every page loads

[layout/theme.liquid](layout/theme.liquid) builds the `<head>` and the page shell, in this order:

1. `meta-pixel-guard` and the GoKwik snippet (the guard must stay above GoKwik; see [Tracking](#tracking-and-ad-platforms)).
2. SEO tags: canonical URL, one robots tag, the page title, the meta description, Open Graph tags and JSON-LD ([snippets/meta-tags.liquid](snippets/meta-tags.liquid)).
3. Fonts (Cormorant Garamond, Inter, Outfit from Google Fonts) and three stylesheets: `base.css`, `component-header.css`, `sections.css`.
4. The currency bootstrap, Microsoft Clarity, Bing UET and the OpenAI pixel.
5. The header group, the page content, the footer group.
6. Site-wide extras: quick-view modal, floating WhatsApp button, Google Customer Reviews badge, video popup.
7. Scripts: `pc-currency.js`, `compare.js`, `theme.js`, `oaiq-events.js`. The Snapmint EMI widget loads on product and cart pages only.

### Pages and the sections behind them

| Page | Template | Main section(s) |
|---|---|---|
| Home | `index.json` | hero banner, trust badges, Navratna and Upratna grids, certification bar, gems by purpose, brand story, featured products, Sacred Essentials, gems by planets, buying process, testimonials |
| Collection | `collection.json` | [main-collection](sections/main-collection.liquid) |
| Product | `product.json` | [main-product](sections/main-product.liquid), plus app blocks |
| Cart | `cart.json` | [main-cart](sections/main-cart.liquid) |
| Search | `search.json` | main-search (same filters and grid as a collection) |
| Journal (blog) and posts | `blog.json`, `article.json` | main-blog, main-article |
| Gem guides, policies, other pages | `page.json` | main-page (gem guide pages are detected by their handle) |
| About | `page.about.json` | main-about |
| Compare, Wishlist | `page.compare.json`, `page.wishlist.json` | main-compare, main-wishlist (both keep their list in the browser's local storage) |
| Track your order | `page.track.json` | shipment-tracking (Shiprocket), bluedart-tracking |
| Carat / ratti converter | `page.carat-ratti-converter.json` | carat-ratti-converter |
| Our gemmologists | `page.our-gemmologists.json` | main-gemmologists (author profile with ProfilePage and Person schema; Journal bylines link here) |
| Returns and exchange | `page.returns-and-exchange-policies.json` | returns-and-exchange-policies |
| Header and footer | `header-group.json`, `footer-group.json` | announcement-bar + site-header; trust-badges + site-footer |
| Customer account | `templates/customers/*.liquid` | login, register, account, addresses, order |

Templates that return data instead of a page:

| Template | URL | Output |
|---|---|---|
| `collection.openai-feed.liquid` | `/collections/all?view=openai-feed&page=N` | Catalogue as CSV for the OpenAI Ads feed |
| `collection.google-supplemental-feed.liquid` | `/collections/all?view=google-supplemental-feed&page=N` | TSV for a Google Merchant Center supplemental feed |
| `collection.weights.liquid` | `/collections/<handle>?view=weights&page=N` | JSON of every product's weight, used to build the weight filter buckets |
| `page.llms-txt.liquid` | a page that uses this template | Plain-text summary of the store for AI crawlers |
| `page.sitemap.liquid` | a page that uses this template | XML sitemap |
| `robots.txt.liquid` | `/robots.txt` | Shopify's default rules plus five extra `Disallow` lines |

### Product page

[sections/main-product.liquid](sections/main-product.liquid) is the largest file in the theme (about 3,500 lines). It carries:

- **Gallery** of photos and Vimeo videos (the video id comes from the `custom.video` metafield).
- **Gem facts** from product metafields: weight in carats and ratti, origin, treatment, shape, dimensions, certificate lab and number.
- **Certificate choice.** The gem's own lab certificate is included; an extra certificate from another lab adds a fee and extra days. The options and fees are written in the section.
- **Jewellery customiser.** The shopper can have the gem set in a ring, pendant or bracelet: metal, design, size. See [the customiser](#jewellery-customiser).
- **Fee line.** A certificate or making charge is added to the cart as a separate line of a "fee product" (chosen in Theme settings → Cart), tied to the gem by a `_master_id` property so that removing the gem removes its fee. This is what checkout really charges.
- **Dispatch estimate**: tomorrow, moved to Monday when that is a Sunday, plus any days the certificate or setting adds.
- **Price on request.** A gem priced above ₹10 lakh shows a WhatsApp enquiry button in place of Add to cart.
- **Sold gems** stay online with a "Sold" flag, a "Request a similar stone" WhatsApp button and a row of similar stones. They are hidden from collection grids.
- **Recommendations**, built in the browser from two helper sections (`pdp-recs-index`, `pdp-rec-card`) through Shopify's Section Rendering API.
- Planetary alignment and energisation block, "Our promise" strip, FAQ, "Explore" links to the gem's collection, weight page and origin page, wishlist and compare buttons.

### Collection page

[sections/main-collection.liquid](sections/main-collection.liquid) renders the listing: breadcrumb, collection photo with intro, a sticky bar with filters and sort, a grid of 15 products plus a WhatsApp help tile per page, a numbered pager, then editorial copy and an FAQ.

- **Filters** come from Shopify's Search & Discovery app (metafield filters), rendered by [snippets/facets.liquid](snippets/facets.liquid). Order: treatment, lab, weight, origin, budget, shape, colour. Weight has a ratti / carat switch.
- **Special collections** have their own rules in the section: Sacred Essentials (gems up to ₹50,000), Sanctum (₹10 lakh and above), Strand Edit, the nine planet collections, and hub collections that show child tiles.
- **Hierarchy.** Parent and child collections come from collection metafields, with a built-in fallback ([snippets/crumb-parent.liquid](snippets/crumb-parent.liquid), [snippets/collection-children.liquid](snippets/collection-children.liquid)). The visible breadcrumb and the BreadcrumbList schema read the same source.
- **Editorial copy** per gem lives in code, in the `cht-*` snippets (about, benefits, who should wear, pricing and origins, care, buyer awareness, FAQ) and [snippets/collection-copy.liquid](snippets/collection-copy.liquid). The same copy feeds the gem guide pages (`/pages/<gem>-gem-guide`).
- **FAQ.** The content team fills the collection's FAQ metafield in Shopify admin; the code FAQ is the fallback.
- **Live numbers.** A nightly job writes each collection's stock count, price and weight ranges, labs and price percentiles to the `pc_data.stats` metafield. The page prints them under the title, in place of the writer's tokens (`{{stock_count}}`, `{{price_min_ratti}}`…) and, on stone pages, as the price table in Pricing & origins. Details: [marketing/collection-stats/README.md](marketing/collection-stats/README.md).
- **Child pages** (origin, variety and weight pages such as Burma Ruby or Ruby 5 Ratti) show only their own description and FAQ and link to the parent stone for the guide tabs. Section setting "Child pages show only their own text".
- **Related posts.** Up to three Journal posts tagged with the collection's handle.

### Cart and checkout

[sections/main-cart.liquid](sections/main-cart.liquid) shows the cart with fee lines, offer cards, a sign-in strip and a sticky Pay Now bar. Checkout itself is GoKwik's: [snippets/gokwik.liquid](snippets/gokwik.liquid) replaces every checkout and Buy Now button with GoKwik's, which opens in a popup. Its options are under Theme settings → Gokwik.

GoKwik's Buy Now reads only the variant and quantity, so it skips the theme's customisation properties and fee line. Add to cart → cart → checkout keeps them.

### Jewellery customiser

Design images are theme assets, and **the file name is the mapping**: `ring_<metal>_<gender>_<gem>_<design>_<view>.<ext>`, `pendant_<metal>_<gem>_<design>.<ext>`. The full rule is in [ASSET-NAMING.md](ASSET-NAMING.md).

- The page learns which designs exist from [assets/customizer-index.json](assets/customizer-index.json), which lists about 13,900 designs (rings, pendants, bracelets).
- [scripts/build_customizer_index.py](scripts/build_customizer_index.py) builds that file from the file names. The "Customizer design index" workflow re-runs it whenever design images change on `main`.
- Making charges per design are in [snippets/customisation-pricing.liquid](snippets/customisation-pricing.liquid) for panchdhatu, copper and silver. Gold, white gold and platinum take a flat advance set in the product section.
- To add designs: convert to WebP (max width 1200, quality 80), name them by the rule, push in batches of about 100 designs, and let the workflow rebuild the index.

### Currency

The store bills in rupees only. Shopify Payments is not offered in India, so Shopify Markets cannot show a second currency. US dollar prices for visitors abroad are therefore **display only**:

- Every price is rendered by [snippets/price-inr.liquid](snippets/price-inr.liquid) as `<span class="pc-money" data-paise="…">`.
- [assets/pc-currency.js](assets/pc-currency.js) finds the visitor's country, fetches a live INR→USD rate (with a fallback rate from Theme settings → Currency) and rewrites those spans. It also marks `<html data-pc-region="intl|home">`, which the cart uses to show the international delivery charge.
- Anything new that shows a price must use the same markup, or call `PCMoney.html()` from JavaScript.

Real charges belong in Shopify's shipping and payment settings, never in theme code.

### SEO and structured data

Built over three projects in autumn 2026 (see [records](#one-off-projects-and-their-records)):

- **Titles and descriptions** are composed in `theme.liquid`; product descriptions are generated from metafields ([snippets/product-meta-description.liquid](snippets/product-meta-description.liquid)).
- **Canonical.** A collection can point its canonical at a preferred collection through the `custom.canonical_url` metafield (for example Purple Sapphire → Khooni Neelam). Internal links follow the same preference.
- **Noindex.** [snippets/seo-robots.liquid](snippets/seo-robots.liquid) emits `noindex, follow` for utility pages, from Shopify's `seo.hidden` metafield or a handle list.
- **Menu links** are checked at render time ([snippets/nav-link.liquid](snippets/nav-link.liquid)): a link to an unpublished collection or page is not printed, so a menu entry appears the day its page is published.
- **Image alt text** is generated from metafields wherever the admin alt is blank or a file name ([snippets/product-image-alt.liquid](snippets/product-image-alt.liquid)).
- **JSON-LD**: Organization, WebSite, Product with Offer, shipping and returns, BreadcrumbList, CollectionPage with ItemList, FAQPage, BlogPosting, Person, VideoObject.

### Theme settings

Online Store → Themes → Customize → Theme settings. Groups: Colors, Typography, Favicon, Social Media, Cart (fee product), Currency (US$ display, international shipping row), SEO (default meta description), Tracking (Bing UET tag id), Business details (brand name, homepage title, legal and contact details used in schema), Gokwik, Google Customer Reviews.

### Metafields the theme reads

| Owner | Metafields | Used for |
|---|---|---|
| Product | `custom.gem_type`, `weight_carats`, `weight_ratti`, `origin`, `treatment_status`, `shape_cut`, `dimensions`, `cert_lab`, `cert_number`, `cert_link`, `color_description`, `transparency`, `cutting_style` | Gem facts, filters, alt text, meta description, schema |
| Product | `custom.video`, `custom.video_meta` | Vimeo video and its schema fields |
| Product | `custom.primary_collection`, `custom.planetary_alignment`, `custom.energisation_video` | Breadcrumb, planetary block |
| Collection | `custom.parent_collection`, `custom.child_collections` | Hierarchy, breadcrumb, child tiles |
| Collection | `custom.body`, `custom.faq`, `custom.canonical_url` | Long copy, FAQ, canonical |
| Collection | `pc_data.stats` (JSON, written nightly by a job) | Live line under the title, tokens in the copy, price table: [marketing/collection-stats/](marketing/collection-stats/) |
| Article | `custom.byline_role` = `written` or `reviewed` | Byline wording for one article (default in the Article section settings) |
| Any | `seo.hidden` = 1 | Out of the sitemap and `noindex` |

Definitions and value formats: [marketing/seo-brief/metafield-definitions.md](marketing/seo-brief/metafield-definitions.md). `custom.gem_type` matters most: collections, filters, the customiser and the editorial copy all key off it.

## Tracking and ad platforms

| Platform | From the browser | From a server |
|---|---|---|
| **Meta** | Pixel loaded by Shopify's Facebook & Instagram app (page view, view content, add to cart). GoKwik's script adds InitiateCheckout and AddPaymentInfo. The theme sends `Contact` on WhatsApp clicks. | Shopify's Conversions API and GoKwik send copies of the same events. **Purchase** and five **order-status events** come from this repo's jobs. |
| **OpenAI Ads** (ChatGPT) | Pixel in `theme.liquid` (`page_viewed`, `contents_viewed`) and [assets/oaiq-events.js](assets/oaiq-events.js) (`items_added`, `checkout_started`). | `order_created` from this repo's job. |
| **Google** | GA4 and the Google tag through the Google & YouTube app; the theme carries no tag of its own. Google Customer Reviews badge (theme setting). | None |
| **Microsoft** | Clarity, written into `theme.liquid`. Bing UET runs from a Shopify custom pixel; [snippets/bing-uet.liquid](snippets/bing-uet.liquid) is the theme alternative and stays off while its theme setting is empty. | None |

### Purchases are weighted on purpose

Most cash-on-delivery orders are cancelled or returned, so the ad platforms are told that a COD order is worth less:

| Platform | Prepaid order | COD and partial COD | Set in |
|---|---|---|---|
| Meta `Purchase` | 100% of the total | 50% | `META_COD_VALUE_WEIGHT` in `meta-capi.yml` |
| OpenAI `order_created` | 100% | 70% | `OPENAI_COD_VALUE_WEIGHT` in `meta-capi.yml` |

Consequences to keep in mind:

- **Purchase value and ROAS in Meta Ads Manager are lower than real revenue, by design.** Compare revenue in Shopify.
- **Meta must receive exactly one Purchase per order.** GoKwik's own Purchase is unticked in GoKwik's dashboard, and the browser Purchase that GoKwik's script relays is dropped by [snippets/meta-pixel-guard.liquid](snippets/meta-pixel-guard.liquid). If either comes back, Meta counts the order twice.
- **The theme hands attribution to the order.** `oaiq-events.js` copies Meta's `_fbp` / `_fbc` cookies and OpenAI's click id onto the cart as attributes; GoKwik carries them onto the order, where the jobs read them. Keep that hand-off whatever else changes.
- **Meta also receives the order's later life**: `OrderConfirmed`, `OrderShipped`, `OrderDelivered`, `OrderCancelled`, `OrderRTO`.
- **A new custom event name is blocked by Meta until someone confirms it** in Events Manager (Settings → Data controls → Manage event blocking). The API still answers "received", so nothing in the logs shows the block.
- **Raw server event counts in Meta are about twice the pixel's** for cart and checkout events, because two servers each send a copy. Meta merges copies that share an event id. Compare funnels on pixel, GA4 or Shopify numbers.

Full rules, payloads and switch-on history: [marketing/meta-capi/README.md](marketing/meta-capi/README.md) and [marketing/openai-capi/README.md](marketing/openai-capi/README.md).

## Automation (GitHub Actions)

All four workflows were enabled when this guide was written (20 Dec 2026).

| Workflow | File | When it runs | What it does |
|---|---|---|---|
| Meta CAPI purchase sync | [meta-capi.yml](.github/workflows/meta-capi.yml) | Continuously (see below) | Sends each new GoKwik order to Meta as `Purchase` and to OpenAI as `order_created`, then tags the order `meta-capi-sent` / `oai-capi-sent` so it is never sent twice |
| Meta order-status events | [meta-order-stages.yml](.github/workflows/meta-order-stages.yml) | On a 5-minute schedule that GitHub honours only a few times a day | Sends the five order-status events; progress is stored on the order in the metafield `meta_capi.order_stages` |
| OpenAI product feed sync | [openai-feed.yml](.github/workflows/openai-feed.yml) | Hourly, on a `catalog-changed` dispatch, or by hand | Builds the catalogue CSV from the live store and uploads it over SFTP when it has changed |
| Customizer design index | [customizer-index.yml](.github/workflows/customizer-index.yml) | On a push to `main` that touches design images | Rebuilds `assets/customizer-index.json` and commits it |

**One run of "Meta CAPI purchase sync" is always in progress. That is intended.** GitHub starts scheduled workflows in this repo only a few times a day, and Meta wants a Purchase within the hour. So a run looks for new orders every 3 minutes for 55 minutes, then starts its successor and ends. The schedule only restarts the chain if it breaks. An order is sent once it is 2 minutes old, so it reaches Meta 2 to 6 minutes after it is placed.

Switches:

| To do this | Do this |
|---|---|
| Stop the Meta Purchase | `gh workflow disable meta-capi.yml`, then tick Purchase again in GoKwik's Meta Ads integration |
| Start it again | `gh workflow enable meta-capi.yml`, then `gh workflow run meta-capi.yml -f dry_run=false` |
| Stop only the OpenAI event | `gh variable delete OPENAI_CAPI_START` |
| See what would be sent | Run the workflow by hand with *dry run* ticked (the default) |

Repository variables: `META_CAPI_START` and `OPENAI_CAPI_START` hold the switch-on times; orders placed before them are never sent.

Repository secrets (names only): `SHOPIFY_SHOP`, `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`, `META_PIXEL_ID`, `META_CAPI_TOKEN`, `OPENAI_CAPI_KEY`, `OPENAI_ADS_API_KEY`, `OPENAI_ADS_FEED_ID`, `OPENAI_FEED_SFTP_HOST`, `OPENAI_FEED_SFTP_PORT`, `OPENAI_FEED_SFTP_USER`, `OPENAI_FEED_SFTP_PASSWORD`.

The Shopify credentials belong to a custom app named `preciouscarats`. The jobs exchange them for a 24-hour Admin API token on every run, so nothing expires.

## Product feeds

| Feed | How it is produced | State |
|---|---|---|
| **Meta catalogue** | Shopify's Facebook & Instagram app. Items are keyed on the bare Shopify variant id, which is why the events above send variant ids. | Live, managed by the app |
| **Google Merchant Center** | Shopify's Google & YouTube app | Live, managed by the app |
| **OpenAI Ads** | OpenAI does not fetch a feed; it must be pushed. [marketing/openai-feed/openai_feed.py](marketing/openai-feed/openai_feed.py) reads the theme's CSV view and uploads over SFTP. Item id = SKU. | Live. The hourly GitHub run is often throttled by Shopify (HTTP 429) and then uploads nothing. The README also describes a 15-minute job on a Mac as the primary path; confirm which machine runs it. |
| **Google supplemental feed** (treatment, ratti, certificate in titles and labels) | Theme TSV view plus [marketing/google-feed/google_supplemental_feed.py](marketing/google-feed/google_supplemental_feed.py) | Built on 8 Oct 2026; not registered in Merchant Center, and its template had not reached the live theme on 23 Nov 2026 |

## One-off projects and their records

Each folder under [marketing/](marketing/) has a README written as a dated log: what was asked, what was done, what was found, what is still open. Scripts and backups of changed store data sit beside it.

| Folder | Project | When |
|---|---|---|
| [seo-brief/](marketing/seo-brief/) | SEO developer brief v2: new header and footer, collection hierarchy, 70 variant collections deleted with 76 redirects, 47 collections created, structured data | Oct 2026 |
| [schema-fixes/](marketing/schema-fixes/) | Six structured-data fixes, and a script that fills each product's `custom.video_meta` from Vimeo | Oct 2026 |
| [seo-round2/](marketing/seo-round2/) | Second SEO round: sold gems hidden from collections, 92 articles with links repaired, alt text written to about 37,000 images, canonical consolidation | Nov 2026 |
| [collection-stats/](marketing/collection-stats/) | Nightly job that writes each collection's live numbers (`pc_data.stats`) for the collection page | Dec 2026 |
| [shopflo-removal/](marketing/shopflo-removal/) | Removal of the previous checkout (Shopflo) from the theme during the move to GoKwik | Oct 2026 |
| [meta-capi/](marketing/meta-capi/), [openai-capi/](marketing/openai-capi/), [openai-feed/](marketing/openai-feed/), [google-feed/](marketing/google-feed/) | The jobs and feeds described above | ongoing |
| [bing-uet-setup.md](marketing/bing-uet-setup.md) | Microsoft Ads UET tag and enhanced conversions | Sep 2026 |
| [claude-marketing-playbook.md](marketing/claude-marketing-playbook.md) | Brand context, voice guide, claim rules (what may and may not be said about gemstones under Indian advertising law) and prompt templates for marketing work | Aug 2026 |

Status lines in these READMEs are true for their date. Where one disagrees with this guide, check the live store.

## Other tools in the repo

| Tool | What it does | Needs |
|---|---|---|
| [clarity-mcp/](clarity-mcp/) | A local MCP server that exposes Microsoft Clarity's data export (traffic, scroll depth, rage clicks) to an AI coding assistant. Registered in `.mcp.json`. | `npm install` inside the folder; `CLARITY_API_TOKEN` in `.env`. Clarity allows 10 requests a day. |
| [shopify-files-upload.js](shopify-files-upload.js) | Uploads every image in a folder to Shopify Files and records the CDN URLs. Resumable. | Node 18+; `SHOPIFY_SHOP`, `SHOPIFY_TOKEN` (`write_files`) |
| [workers/gupshup-proxy.js](workers/gupshup-proxy.js) | Cloudflare Worker template that would send a WhatsApp image through Gupshup. | Not deployed; nothing in the theme on `main` calls it |

## Branches

| Branch | Purpose |
|---|---|
| `main` | The live theme. Everything in this guide describes `main`. |
| `product-sheet-data` | Data only; **do not merge**. CSV exports of the catalogue that feed the "Product Metafields" Google Sheet, and the product list used by the Vimeo script. Last updated 13 Oct 2026. |
| `gem-assistant-chat` | An AI chat assistant for the storefront (Cloudflare Worker plus a theme widget). Built in Nov 2026, **not deployed**. Its README is in `workers/gem-bot/` on that branch. |
| `gokwik-theme-sync` | Snapshot used when the theme was moved to GoKwik (Oct 2026). Historical. |
| `backup/main-2026-10-13` | Backup of `main` before the schema fixes. |
| `fix/collection-faq`, `fix/faq-aliases` | Finished fix branches (19 Dec 2026); the same changes are in `main`. |
| `balance-icon-fix` | An old line of work from July 2026 that split from `main` and was never merged back. Historical; do not merge. |

## Working locally

```bash
git clone https://github.com/preciouscaratsopsteam-code/precious-carat.git   # large: 1.5 GB of images
cd precious-carat
git pull                                   # always, before editing: Shopify commits to main too
```

Scripts need only Python 3; there is nothing to install. Credentials go in a `.env` file at the repo root, which is git-ignored. Use the same names as the GitHub secrets above.

Rule checks that run without network access or credentials (all three passed on 20 Dec 2026):

```bash
python3 marketing/meta-capi/test_capi_sync.py
python3 marketing/meta-capi/test_order_stages.py
python3 marketing/openai-capi/test_capi_sync.py
```

Rebuild the customiser index by hand:

```bash
python3 scripts/build_customizer_index.py --assets-dir assets -o assets/customizer-index.json
```

Access a new team member will need, depending on the work: the GitHub repository, Shopify admin, the GoKwik dashboard, Meta Business (Events Manager and Ads Manager), OpenAI Ads Manager, Google Merchant Center and GA4, Microsoft Advertising and Clarity, Shiprocket, and GoDaddy for DNS.

## Known limits and open items

| Item | Detail |
|---|---|
| **Courier logins are visible on the Track page** | `/pages/track` calls Shiprocket's and Blue Dart's APIs from the shopper's browser, so the API login it uses is in the page source and in the section settings. The sections say so themselves. Treat those logins as public: they should belong to a tracking-only API user, and the lasting fix is a small server-side proxy. |
| **No international checkout** | GoKwik is India-only and US$ prices are display only. A visitor abroad can browse in dollars but cannot pay through the normal flow. An "International" shipping zone exists in Shopify. |
| **Order-status events can be hours late** | That job depends on GitHub's schedule alone. The event time sent to Meta is still the real time, and nothing is lost unless no run happens for 7 days. |
| **The Purchase chain uses one GitHub runner around the clock** | Free for a public repository. If GitHub ever limits it, the fallback is a Shopify Flow trigger, described in the Meta README; it is not set up. |
| **Alt text for new products** | Newly uploaded product images get their file name as alt text in admin. The storefront still shows generated alt text, but feeds read the admin value. Re-run `marketing/seo-round2/alt_text_backfill.py --apply` after each catalogue upload. |
| **Unused theme files** | Not referenced by any template: sections `header`, `footer`, `ring-customizer`, `pendant-customizer`, `newsletter`, `main-customer`; snippets `shopflo-sso-add-button` (an empty stub), `cms-content` and `cms-metafield-sync.js` (an abandoned CMS prototype); assets `ring-designs.js`, `pendant-designs.js` (loaded only by the two unused customizer sections). Most of these sections can still be added from the theme editor, so check there before removing any, and remove one push at a time. |
| **Unused design images** | About 2,000 files in `assets/` follow older naming and are never shown by the customiser (counted 15 Nov 2026). |
| **Flow alternatives are not weighted** | Each of `meta-capi/` and `openai-capi/` contains a Shopify Flow request body that sends the full order value. Do not switch either on next to the jobs. |
| **OpenAI's official Shopify app** | Planned, not installed as of 8 Dec 2026. Because of GoKwik it can cover page, product and cart events only; the theme's `checkout_started` and the server `order_created` must stay. |
| **Content still owed** | The gemmologist's photo for the Our gemmologists page, own text for the child collection pages (with tokens), per-collection SEO descriptions, the final list of certification labs. Listed in the SEO READMEs. |

## Glossary

| Term | Meaning |
|---|---|
| Navratna | The nine planetary gemstones of Vedic astrology (ruby, pearl, emerald, red coral, blue sapphire, yellow sapphire, white sapphire, hessonite, cat's eye) |
| Upratna | Secondary gemstones used as alternatives (amethyst, citrine, turquoise and others) |
| Ratti | Traditional Indian unit of gem weight; the store shows it next to carats |
| COD / partial COD | Cash on delivery; partial COD means a token paid upfront and the rest on delivery |
| RTO | Return to origin: a parcel that was refused or undeliverable and came back |
| PDP / PLP | Product page / collection (listing) page |
| GoKwik | The Indian checkout provider that replaces Shopify's checkout on this store |
| CAPI | Conversions API: reporting an event to an ad platform from a server, not from the browser |
| Pixel guard | The small script that stops a second, unweighted Purchase from reaching Meta |
| Fee product | A Shopify product used as a cart line for certificate and making charges |
