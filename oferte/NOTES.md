# Oferte: what the ProfitShare API really gives (Phase 0)

The app was built against `tests/fixtures/feed_sample.json`, an invented sample
feed. Field names in `scripts/oferte_feed.py` → `ALIASES` are educated guesses
until the probe has run against the real API. Fill this in from its output.

## How to run the probe

Locally (keys in your shell only, output to a scratch folder, never committed):

```bash
export PROFITSHARE_API_USER=… PROFITSHARE_API_KEY=…
python3 scripts/oferte_probe.py --out /tmp/oferte-probe
```

The probe prints field names, counts and one public sample product per shop. It
never prints commission values. Do not run it with `--out` in CI.

## Results (probe of 2026-12-25, GitHub Actions runs 51804108840 and 51804561991)

| Question | Answer |
|---|---|
| Approved advertisers | 56 |
| Shops with a product feed | 27. Tech: **PCMadd** (22 pages × 20), **CITGrup** (792, mostly refurbished PCs and monitors), **Dwyn** (452), **Vexio** (444), **Vonmag** (685, mostly electrical), Streamstore (4). Gadgets/appliances: Mindblower, Hotpick, Alecoair. |
| No feed | **eMAG** (HTTP 400), plus 11 others with HTTP 400; **ABDComputer, ForIT, Techstar** return empty feeds (17 shops). |
| Product link | `link` = the shop's own URL; `affiliate_link` = tracked, protocol-relative (`//app.profitshare.ro/lps/…`). No `create_link` call needed. |
| Prices | `price` = **without VAT**; `price_vat` = with VAT (ratio 1.21; some feeds 1.19, some 1.0); `price_discounted` = sale price **without VAT** or `""`. Shopper's sale price = `price_discounted × price_vat / price`. PCMadd's ratio varies (1.0–2.34): rows outside 1.0–1.25 are skipped. |
| Shop "discounts" | CITGrup marks 19/20 products about −37 %: exactly what *Discount not confirmed* is for. |
| EAN / part number | No EAN. `brand_name` and `part_number` on almost every row (part numbers may be shop codes, so few cross-shop matches). |
| Stock | No stock field: products in the feed are treated as available. |
| Images | `image` (140×140) and `image_original`, http but served over https too. |
| Campaigns | `id, advertiser_id, name, commissionType, startDate, endDate, url, banners`. No voucher field. Named via the advertiser list; only shops the app covers are shown. |
| Commissions | 0 rows in the last 90 days, so field names are still unknown: the owner report uses aliases. |
| Sub-ID / channel tag | Not confirmed. `create_link` returns `url, name, ps_url, final_url, tracking_template, suffix_url`. Check ProfitShare's docs for a subid parameter. |
| Promotion channel | Check in the ProfitShare account that `mariuspcs.github.io/my-website/` is registered. |
| Rate limits | None hit (about 120 requests, 1–2 s apart). |

## Price checks against the shops' own pages (2026-12-25)

| Product | Our price | Shop page | Result |
|---|---|---|---|
| Dwyn: Samsung Galaxy Tab Active 3 | 3,183.99 | 3,183.99 "TVA inclus" | ✅ exact |
| PCMadd: Mouse HP Z5000 | 84.70 | 85 | ✅ after ×1.21 (feed sends net prices) |
| PCMadd: Monitor Dell P2314Ht | 359.37 | 359 normal, 299 promo | ✅ normal price; promos aren't in the feed |
| Hotpick: Aeroterma Camry CR7743 | – | 179.99 labelled "Fără TVA" | skipped: VAT unclear |
| CITGrup: Dell OptiPlex 5050 / HP EliteOne 840 G9 | 1,369.72 / 6,382.00 (was 10,211.19) | HTTP 403 to automated fetches | ⚠️ **check in a browser**: the sale-price formula (`price_discounted × VAT ratio`) is only verified by arithmetic |

Live dry runs: 46 requests, no 429 at 3–4.5 s spacing; ~107 tech products from 60 pages; 66 rows skipped as "VAT unclear".

## Live data review (2026-12-26, 835 products)

What the first real runs showed, and the v2 fix for each:

| Found in live data | Fix |
|---|---|
| "Phones" held DECT landlines and an RJ11 wall socket | landline words excluded; phones need a mobile word and cost ≥ 100 lei |
| "Laptops" held PSUs, a USB lamp, RAM sticks and a stand | device proof (name or CPU + RAM specs) and a 400 lei floor; accessories go to peripherals |
| "Monitors & TV" held LED floodlights and kids' projector torches | "proiector" alone no longer means a projector; monitor stands and remotes are accessories |
| 96 exact duplicates, 273 same-name rows per shop | merged on shop + full name; the rest become variants with working links |
| Names cut at 160 characters lost RAM and storage | names kept up to 400 characters for specs, shown up to 160 |
| PCMadd writes "HDD: 256 GB" for any drive | storage shown without a type when only that label says it |
| RAM regex read "56" in "256 GB" | `specs()` with word boundaries, tested on real names |

## Decision: A + B

- **A, full feed** for the shops that have one, read by a **rolling crawl**: up to 60 pages per shop per run, continuing where the last run stopped (`cursor.json` on the data branch). A full pass over the biggest shop takes about 14 runs (3–4 days); the app shows "price checked N days ago" for products not re-read today.
- **B, eMAG**: no feed, so the Promos tab offers tracked links to eMAG's categories (from `affiliate-config.json`), and `picks.json` can hold hand-picked eMAG products.
- Scheduled runs stay off until the repo variable `OFERTE_ENABLED` is `true`. First check a dry run: Actions → *Oferte data* → Run workflow → tick *dry_run*.

## Secrets

| Secret | Used for |
|---|---|
| `PROFITSHARE_API_USER`, `PROFITSHARE_API_KEY` | feed, links, commissions (already set) |
| `OWNER_PASSPHRASE` | encrypts `owner.enc` for the Owner screen. Use a long passphrase (5+ random words). Without it the Owner screen says "no report yet". |

## Live data review, v3 (2026-12-26, 729 products)

| Found in live data | Fix |
|---|---|
| Vexio (444 pages) read 8 pages in a day: shops were read one after another and a 429 stopped the run before the last ones | `crawl_in_turns()`: one page per shop in turns, rotating start, two 429 waits |
| PCMadd's brand field is "DELL" for all 113 of its products (HP mice, Epson projectors) | `brand_of()`: the brand the name says; unknown if the name doesn't say one |
| Help me choose in Peripherals picked a 12.99 lei USB lamp and a 13 lei mouse; in Monitors an intercom screen | product types (`ty`), a type step in Help, picks per type, the cheapest 10 % never picked; intercom screens → smart home |
| "Monitor Dell 24'" and "24\"" were two products | inch marks normalised (″) in names and in the merge key |
| 189 of 1,012 stored products are configurations of one HP all-in-one, names cut at 160 characters before v2 | shown as "N configurations · min – max" with the first 5 and "Show all"; labels say what differs once the crawl re-reads the full names |
| "Multifunctional" matched a hair styler, a massager, a toaster, a corkscrew | keyword narrowed to multifunction printers; kitchen and personal-care words excluded; stored rows re-checked |
| Vonmag names end in barcodes, Dwyn's in "duplicat-…" | `clean_name()` |
