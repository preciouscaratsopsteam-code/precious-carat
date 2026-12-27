# Collection numbers (pc_data.stats)

Job 2 of the SEO developer note of 9 Dec 2026: every collection page shows live numbers from its
own stock, and nobody edits them by hand.

## How it works

```
Products (Shopify) ──> collection_stats.py, once a night ──> collection metafield pc_data.stats (JSON)
                                                                       │
                              collection page (snippets/collection-stats.liquid) reads it
```

1. **The job** ([collection_stats.py](collection_stats.py), run by
   [.github/workflows/collection-stats.yml](../../.github/workflows/collection-stats.yml) at about
   02:00 India time) reads every active product once, then each collection's members, and writes
   one metafield per collection: namespace `pc_data`, key `stats`, type `json`.
   (The SEO note names the namespace `pc`. Shopify refuses a namespace shorter than three
   characters, so it is `pc_data`.)
2. **The theme** prints it in three places:
   - a line under the page title: stock count, weight range, price range per ratti, labs, date;
   - tokens in the collection description, the `custom.body` copy and the FAQ field;
   - on stone pages, a price table in the Pricing & origins tab, in place of the typed
     market-rate table.

## What counts

A product counts when it is active, published, has inventory above 0 and a price, and is not the
fee product. Strands count on strand collections only, as on the page. Sanctum counts stones of
₹10 lakh and above and Sacred Essentials stones up to ₹50,000, the same limits the theme applies.

| Key | How it is worked out |
|---|---|
| `stock_count` | Products that count, in this collection |
| `price_min_ct`, `price_max_ct` | Lowest and highest price ÷ carats |
| `price_min_ratti`, `price_max_ratti` | Lowest and highest price ÷ (carats ÷ 0.90) |
| `weight_min_ct`, `weight_max_ct` | Lightest and heaviest stone |
| `labs` | Labs (`custom.cert_lab`) with at least one stone here, most used first |
| `pct_unheated` | Share of stones whose `custom.treatment_status` says unheated, untreated or "no indication", whole number |
| `price_p25_ct`, `price_median_ct`, `price_p75_ct` | Percentiles of price per carat; `null` below 8 stones |
| `price_p25_ratti`, `price_median_ratti`, `price_p75_ratti` | The same per ratti (per carat × 0.90) |
| `updated` | Date of the run, India time |
| `display` | The same values as text ready to print: Indian digit grouping, labs as a sentence, date as "9 Dec 2026" |

Ratti is never read from the stored `custom.weight_ratti`: it is always carats ÷ 0.90. Rupees are
rounded to the nearest ₹10 below ₹10,000 and to the nearest ₹100 from there up. A stone without a
carat weight is counted in `stock_count` and left out of the per-carat figures.

## Tokens for the writer

Type these in a collection's description or FAQ in Shopify admin. Prices come without the ₹ sign.

`{{stock_count}}` `{{price_min_ratti}}` `{{price_max_ratti}}` `{{price_min_ct}}` `{{price_max_ct}}`
`{{weight_min_ct}}` `{{weight_max_ct}}` `{{weight_min_ratti}}` `{{weight_max_ratti}}` `{{labs}}`
`{{pct_unheated}}` `{{price_p25_ct}}` `{{price_median_ct}}` `{{price_p75_ct}}` `{{price_p25_ratti}}`
`{{price_median_ratti}}` `{{price_p75_ratti}}` `{{updated}}`

Example: `We hold {{stock_count}} certified rubies today, from ₹{{price_min_ratti}} to
₹{{price_max_ratti}} per ratti.`

A sentence whose token has no value is left out of the page: a collection with no stock, a
percentile on a collection with fewer than 8 stones, or a misspelt token. So write one fact per
sentence. Tokens are not replaced in the SEO title and meta description fields.

## Safety

- The theme treats numbers older than 7 days as missing: the line, the table and every sentence
  with a token disappear. A stopped job never leaves old prices on the site.
- The line is left out on a filtered view (`?filter…`), where it would describe more stones than
  the grid shows.
- To switch the job off, disable the workflow. To switch the page parts off, delete the
  metafield or let it age.

## Running it

```
python3 marketing/collection-stats/test_collection_stats.py     # unit tests, no store access
python3 marketing/collection-stats/collection_stats.py          # dry run: prints, writes nothing
python3 marketing/collection-stats/collection_stats.py --only ruby --only emerald
python3 marketing/collection-stats/collection_stats.py --apply  # writes pc_data.stats
```

Credentials: `SHOPIFY_SHOP`, `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` in the environment or in
`.env` (the same app as the Meta jobs; it needs `read_products` and `write_products`). On GitHub:
Actions → Collection stats → Run workflow, with "dry run" ticked to look first.

The dry run also prints the product data check of the note's step 1: how many in-stock products
miss a weight, price, lab, report number, treatment or origin, and every treatment wording with
whether it counts as unheated.
