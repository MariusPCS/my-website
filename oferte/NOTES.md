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

## Results (to fill in)

| Question | Answer |
|---|---|
| Date of the probe | |
| Shops with a product feed (`affiliate-products`) | |
| Products per shop / pages | |
| Product link already tracked? | |
| Price fields: current / old (with VAT?) | |
| EAN / part number present? | |
| Stock field | |
| Campaign fields (dates, voucher) | |
| Commission fields (names only) | |
| Sub-ID / channel tag supported on links? | |
| Promotion channel registered for `mariuspcs.github.io/my-website/` (incl. `/oferte/`)? | |
| Rate limits seen (429 / headers) | |

## Decision

- [ ] **A. Full feed**: the shops have product feeds. Adjust `ALIASES` if needed, run
  `scripts/oferte_feed.py` once locally into a scratch folder, check sizes.
- [ ] **B. Curated**: no usable feed (for eMAG or others). Fill `oferte/picks.json`
  with hand-picked products and reasons; the feed still runs for shops that have one.

## Secrets

| Secret | Used for |
|---|---|
| `PROFITSHARE_API_USER`, `PROFITSHARE_API_KEY` | feed, links, commissions (already set) |
| `OWNER_PASSPHRASE` | encrypts `owner.enc` for the Owner screen. Use a long passphrase (5+ random words). Without it the Owner screen says "no report yet". |
