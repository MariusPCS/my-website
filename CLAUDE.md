# TechPicks — Project Guide for Claude Code

## What This Project Is
A **premium, modern** automated **bilingual (Romanian + English)** tech review blog hosted on GitHub Pages, monetized via ProfitShare.ro affiliate links. Every push to `main` triggers a full pipeline that validates links, fetches fresh affiliate data, and deploys the site.

The look and feel must read as a polished, trustworthy editorial product — on par with sites like The Verge, Wirecutter, or Linear's marketing pages — never as a template or hobby blog. Visual quality is a first-class requirement, not an afterthought.

**Live URL:** `https://mariuspcs.github.io/my-website/`

---

## Language: Romanian + English (REQUIRED)

The site must be available in **both Romanian (`ro`) and English (`en`)**. ProfitShare.ro is a Romanian affiliate network, so Romanian is the primary market; English broadens reach.

**Structure: a `/ro/` mirror.** English lives at the site root; Romanian mirrors it under `ro/`:
| English (root) | Romanian (`ro/` mirror) |
|----------------|--------------------------|
| `index.html` | `ro/index.html` |
| `about.html` | `ro/about.html` |
| `articles/<slug>.html` | `ro/articles/<slug>.html` |

- A **language switcher** (`.lang-switch` in the header) toggles EN ↔ RO on every page.
- Set the correct `<html lang="ro">` or `<html lang="en">` per page.
- Add `hreflang` alternates in every page's `<head>`:
  ```html
  <link rel="alternate" hreflang="en" href="https://mariuspcs.github.io/my-website/articles/<slug>.html" />
  <link rel="alternate" hreflang="ro" href="https://mariuspcs.github.io/my-website/ro/articles/<slug>.html" />
  <link rel="alternate" hreflang="x-default" href="https://mariuspcs.github.io/my-website/ro/articles/<slug>.html" />
  ```
- Relative paths differ by depth: root article → `../style.css`; `ro/articles/` → `../../style.css`.
- `articles.json` carries `title`/`title_ro`, `description`/`description_ro`, and `category_ro` fields.
- Affiliate CTAs are translated ("View on eMAG" / "Vezi pe eMAG") but use the **same** `{{PRODUCT_SLUG}}` placeholder in both versions.

---

## Development Workflow: Use Claude Skills

When building or improving the site, **prefer Claude Code skills over ad-hoc work**:

**Project skills (in `.claude/skills/`):**
- **`web-design`** — enforces the premium design system + workflow when designing/restyling pages or components. Use for any visual/layout work.
- **`preview`** — builds `_preview/` with resolved affiliate links, starts the local static server, and lists URLs to validate in a browser (light/dark/mobile).

**Built-in skills:**
- **`run` / `verify`** — launch the site in a real browser, screenshot, or run Lighthouse.
- **`code-review`** — run before pushing significant changes.
- **`simplify`** — tidy up CSS/HTML/scripts.
- **`security-review`** — run when touching the affiliate pipeline, secrets, or workflows.

---

## Local Preview (Source-Safe)

**Never** run `inject-links.py` against the source tree. Instead build into `_preview/` (gitignored):

```bash
export PROFITSHARE_API_USER=... PROFITSHARE_API_KEY=...
python3 scripts/resolve-links.py    # writes products.json
python3 scripts/preview-build.py    # copies site → _preview/, injects links there
(lsof -ti:8000 | xargs kill -9 2>/dev/null; true)
cd _preview && nohup python3 -m http.server 8000 >/tmp/tp.log 2>&1 &
```

Source HTML always keeps `{{SLUG}}` placeholders. `git checkout -- .` is never needed after a preview.

---

## Design System — Premium Modern Look (REQUIRED)

Every page and component must meet this bar. Choose restraint, whitespace, and consistency over decoration.

### Core principles
- **Generous whitespace** — let content breathe; never cram.
- **Restraint** — one accent color, a tight type scale, consistent spacing.
- **Consistency** — every spacing, radius, shadow, and color comes from the design tokens below.
- **Depth, subtly** — soft, low-opacity shadows and hairline borders for elevation.
- **Motion with purpose** — smooth, fast micro-interactions (150–250ms ease) on hover/focus.

### Design tokens (defined on `:root` in `style.css`)
```css
--color-bg: #ffffff;
--color-surface: #f7f8fa;
--color-border: #e8eaed;
--color-text: #0f1115;
--color-muted: #5f6571;
--color-accent: #4f46e5;        /* indigo */
--color-accent-hover: #4338ca;

--font-sans: "Inter", system-ui, -apple-system, "Segoe UI", sans-serif;

/* Spacing scale (4px base) */
--space-1: 0.25rem; --space-2: 0.5rem; --space-3: 0.75rem;
--space-4: 1rem;    --space-6: 1.5rem; --space-8: 2rem;
--space-12: 3rem;   --space-16: 4rem;  --space-24: 6rem;

/* Radius & elevation */
--radius-sm: 8px; --radius-md: 12px; --radius-lg: 16px; --radius-full: 999px;
--shadow-sm: 0 1px 2px rgba(15,17,21,0.04), 0 1px 3px rgba(15,17,21,0.06);
--shadow-md: 0 4px 12px rgba(15,17,21,0.06), 0 2px 4px rgba(15,17,21,0.04);
--shadow-lg: 0 12px 32px rgba(15,17,21,0.10);
```

### SVG Icons
Use **inline SVG with `class="icon"`** — stroke-based, `fill: none`, `stroke: currentColor`, `stroke-width: 2`. Never use icon fonts or external icon libraries. The `.icon` class in `style.css` applies all defaults; just provide the `viewBox` and path data. Example:

```html
<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">
  <rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/>
</svg>
```

Icons are used in: hero badge, category tags on cards, "Read review →" links, category tile icons, affiliate CTA buttons, RSS footer link.

### Component standards
- **Featured card** (`.article-card.featured`) — first card in the article grid; full-width with image and text in a side-by-side grid at ≥768px.
- **Cards** — `--radius-md`, `--shadow-sm` at rest, lift to `--shadow-md` + `translateY(-2px)` on hover, hairline border. Category tag with inline SVG icon. "Read review →" link with animated arrow (`card-readmore`).
- **Category tiles** (`.category-tile`) — icon in a rounded chip, title, short description; hover lifts + shows accent left border. Each tile links to an eMAG category using a `{{SLUG}}` placeholder.
- **Affiliate buttons** (`.btn-affiliate`) — `inline-flex`, shopping-bag + arrow SVG icons, solid accent fill.
- **Hero** — `.hero-badge` pill with shield-check SVG for trust signal; large headline; subhead.
- **Header** — sticky, translucent with `backdrop-filter: blur(12px)`, logo left, nav + language switcher right.
- **Footer** — `.footer-inner` two-column layout, RSS icon link, disclaimer.

### Dark mode (REQUIRED)
`@media (prefers-color-scheme: dark)` with parallel token set: dark surface `#0f1115`, elevated `#1a1d23`, text `#e6e8eb`.

### Hard rules
- No pure black (`#000`) or pure-saturated colors for large areas.
- No more than one accent color in active use.
- No inline styles for layout — everything through `style.css` tokens.
- Every interactive element has a visible focus state and meets WCAG AA contrast (≥4.5:1).
- Mobile-first, fully responsive; test at 360px, 768px, and 1280px.

---

## Images

Article images are **auto-generated** by `scripts/generate-placeholders.py` (Pillow):
- 1200×675px (16:9) JPEG, quality 88
- Per-category gradient palette + soft depth blobs
- Large translucent device glyph on the right (laptop / phone / headphones / tablet)
- TechPicks wordmark top-left, category label, word-wrapped article title bottom-left

To use a real photo instead, drop `assets/images/<slug>.jpg` — `optimize-images.py` converts it to WebP automatically. Always use `<picture>` with WebP + JPG fallback:

```html
<picture>
  <source srcset="assets/images/<slug>.webp" type="image/webp" />
  <img src="assets/images/<slug>.jpg" alt="..." loading="lazy" width="400" height="225" />
</picture>
```

---

## Affiliate Link System

### `affiliate-config.json` — single source of truth
Maps placeholder slugs to destination URLs. `resolve-links.py` reads this file and calls the ProfitShare HMAC API to create a tracked link for each destination. Source HTML uses `{{SLUG}}`; real URLs only appear in the deployed build.

**Approved advertisers** (as of 2026-06-13): eMAG.ro, ABDComputer.ro, ForIT.ro, ITGalaxy.ro, PCMadd.com, Techstar.ro. Run `python3 scripts/profitshare.py` to list current approved advertisers.

### Current slugs
| Slug | Destination |
|------|-------------|
| `{{EMAG_HOME}}` | https://www.emag.ro/ |
| `{{EMAG_LAPTOPS}}` | https://www.emag.ro/laptopuri/c |
| `{{EMAG_PHONES}}` | https://www.emag.ro/telefoane-mobile/c |
| `{{EMAG_HEADPHONES}}` | https://www.emag.ro/casti/c |
| `{{EMAG_TABLETS}}` | https://www.emag.ro/tablete/c |
| `{{EMAG_SMARTWATCH}}` | https://www.emag.ro/smartwatch/c |

To add a new slug: add it to `affiliate-config.json` and use `{{NEW_SLUG}}` in any article. The pipeline resolves it automatically.

### Required link attributes (always)
```html
<a href="{{EMAG_PHONES}}" target="_blank" rel="sponsored nofollow noopener" class="btn-affiliate">
  <svg class="icon" ...><!-- shopping-bag --></svg>
  View on eMAG
  <svg class="icon" ...><!-- arrow --></svg>
</a>
```

### Fallback behavior
If API credentials are missing or the API is down:
1. Uses `products_cache.json` (last successful run, restored by GitHub Actions cache)
2. Falls back to the raw destination URL from `affiliate-config.json`
3. Build never fails due to API downtime — link still works, just without a tracking cookie

---

## ProfitShare API (HMAC-SHA1)

**Base URL:** `https://api.profitshare.ro`

**Auth:** HMAC-SHA1 signature over `METHOD + endpoint + "/?" + query_string + "/" + api_user + date`. See `scripts/profitshare.py` for the exact implementation (pure stdlib, no external deps).

**Key script:** `scripts/profitshare.py` — importable module used by `resolve-links.py`. Can also be run directly to test credentials: `python3 scripts/profitshare.py`.

---

## GitHub Secrets Required

| Secret | Purpose |
|--------|---------|
| `PROFITSHARE_API_USER` | ProfitShare API username |
| `PROFITSHARE_API_KEY` | ProfitShare API key (HMAC secret) |

Set at: GitHub repo → Settings → Secrets and variables → Actions → New repository secret.

**Never commit these values to the repo.**

---

## Pipeline (runs on every push to `main`)

1. `audit-links.py` — checks every `{{SLUG}}` in HTML has an entry in `affiliate-config.json`; hard-fails if any are missing
2. `check-internal.py` — verifies all internal HTML links resolve; fails build on broken links
3. `generate-placeholders.py` — generates article artwork (Pillow) for any article missing an image
4. `optimize-images.py` — converts PNG/JPG to WebP, resizes if > 1200px wide
5. `resolve-links.py` — reads `affiliate-config.json`, calls ProfitShare API → writes `products.json`
6. `generate-meta.py` — regenerates `sitemap.xml`, `feed.xml`, EN + RO homepage article grids from `articles.json`
7. `inject-links.py` — replaces `{{SLUG}}` placeholders in deployed HTML with live tracking URLs
8. Deploy to GitHub Pages

**Weekly audit:** `.github/workflows/audit.yml` runs every Monday at 08:00 UTC — health-checks affiliate links (warning only, no site modifications).

---

## File Structure

```
/
├── index.html              # EN homepage (article grid auto-generated)
├── about.html              # About page
├── 404.html                # Custom error page
├── style.css               # All styles — single file, token-based
├── robots.txt              # Crawler config
├── sitemap.xml             # Auto-generated by generate-meta.py
├── feed.xml                # Auto-generated RSS by generate-meta.py
├── articles.json           # Master article manifest — source of truth
├── affiliate-config.json   # Slug → destination URL mapping (slugs only, no tracking URLs)
├── requirements.txt        # Python deps: Pillow, requests
├── articles/               # English articles (one .html per article)
├── ro/                     # Romanian mirror
│   ├── index.html
│   ├── about.html
│   └── articles/           # Romanian articles
├── assets/images/          # JPG + WebP images (originals gitignored)
├── scripts/
│   ├── new-article.py          # Scaffold new article + update articles.json
│   ├── profitshare.py          # ProfitShare HMAC-SHA1 API client
│   ├── resolve-links.py        # Reads affiliate-config.json → calls API → writes products.json
│   ├── preview-build.py        # Copies site to _preview/, injects links (source stays pristine)
│   ├── audit-links.py          # Health-check: verify all {{SLUG}} are configured
│   ├── check-internal.py       # Verify all internal HTML links resolve
│   ├── inject-links.py         # Replace {{SLUG}} with live URLs in deploy copy
│   ├── generate-placeholders.py # Generate Pillow artwork for articles without images
│   ├── optimize-images.py      # PNG/JPG → WebP conversion
│   └── generate-meta.py        # Regenerate sitemap, RSS, EN+RO homepage grids
├── _preview/               # Local preview build (gitignored)
└── .github/workflows/
    ├── deploy.yml          # Full 8-step pipeline on push to main
    └── audit.yml           # Weekly link health check (Monday 08:00 UTC)
```

---

## articles.json Schema

```json
{
  "slug": "kebab-case-url-slug",
  "title": "Full Article Title (English)",
  "title_ro": "Titlul articolului (Română)",
  "description": "One sentence, max 160 chars (English)",
  "description_ro": "O propoziție, max 160 caractere (Română)",
  "category": "laptops",
  "category_ro": "Laptopuri",
  "published": "YYYY-MM-DD",
  "updated": "YYYY-MM-DD",
  "products": ["EMAG_LAPTOPS"],
  "rating": 4.5
}
```

**Categories:** `laptops`, `phones`, `tablets`, `peripherals`, `smart-home`, `audio`

---

## How to Publish a New Article

Ask Claude: *"Write an article about [topic]"* — Claude will:

1. Run `python3 scripts/new-article.py "Article Title" category` to scaffold the file
2. Write the article content in `articles/<slug>.html` and `ro/articles/<slug>.html`
3. Update the description in `articles.json` (both `title`/`title_ro`, `description`/`description_ro`, `category_ro`)
4. Validate locally with `preview-build.py`
5. Commit and push once validated

The site deploys automatically in ~2 minutes with fresh, validated affiliate links.

---

## SEO Checklist (per article)

- [ ] `<title>` includes keyword + " | TechPicks", under 60 chars
- [ ] `<meta name="description">` unique, under 160 chars, includes keyword
- [ ] `<link rel="canonical">` points to the correct URL
- [ ] `og:title`, `og:description`, `og:image`, `og:url` all set
- [ ] `theme-color` meta tags (light + dark)
- [ ] JSON-LD `Review` or `Article` schema present
- [ ] `AggregateRating` included if article is a review
- [ ] All images have descriptive `alt` attributes and `loading="lazy"`
- [ ] `hreflang` alternates for both `ro` and `en` + `x-default`
- [ ] Both language versions exist (`articles/<slug>.html` + `ro/articles/<slug>.html`)
- [ ] Language switcher in header links correctly between versions

---

## Deployment

Push to `main` → GitHub Actions → live in ~2 minutes.

GitHub Pages source must be set to **GitHub Actions**:
Repo → Settings → Pages → Source → GitHub Actions

---

## Oferte app (`oferte/`): deals for shoppers' phones

An installable one-page app at `https://mariuspcs.github.io/my-website/oferte/` (built like `#apps/elicitatii`). Shoppers see real price drops, get three picks for their budget ("Help me choose"), and tap **Buy**. The owner opens `#owner` (or taps the logo 5×) and enters `OWNER_PASSPHRASE` to see commissions, link health and to make links.

**Tabs:** Deals · Search · Saved · Promos (plus the hidden Owner screen), kept separate on purpose. Deals has a search field, Help me choose, category tiles, "Popular types" chips (one tap to e.g. Audio → Headphones), "Recently viewed" and the honest ladder (confirmed deals → drops we measured → the date verdicts start). Search filters: category, type, budget, wireless, new/refurbished, RAM, brand (top 4 as chips, all in "Filters"), shop; sort sits in the toolbar; all in the URL (`c t b wl k ram br s sort q`). With no query or category, Search shows recent searches and popular types instead of budget chips. "Recommended" without a query puts typical products of their type first (`typical()`: near the type's median price, known brand, photo, specs), not the cheapest odds and ends. Help me choose asks the type where a category mixes kinds, offers Wireless where it matters, and picks per type (devices: best specs for the money; monitors: most screen for the money; others: known brand at the lowest price, the best of the budget from a known brand, the cheapest real one; the cheapest 10 % of a type are never picked). A link opened while the app is open is followed (`hashchange` → `route()`); the app's own Back steps are marked by `ownBack()`. The install hint is a fixed card on Deals only. Saved has Compare (2–3 items side by side). The product sheet adds a history entry, so the phone's Back closes it. RO/EN follows the phone; dark mode follows the system.

**Link source (do not change):** every Buy button goes to `go/?p=<id>`, a page on this registered site that looks the id up in `oferte/data/links.json` (an allowlist) and forwards with `location.replace`. Never redirect to a URL taken from the query; never route clicks through other sites to disguise their source. Affiliate links use `rel="sponsored nofollow noopener"` (no `noreferrer`, so ProfitShare sees the real origin), and every page sets `<meta name="referrer" content="strict-origin-when-cross-origin">`.

**Data:** `scripts/oferte_feed.py` (ProfitShare → JSON) reads the shops' product feeds with a rolling crawl (60 pages per shop per run; eMAG has no feed, so the app links its categories instead). Prices: `price` is net, `price_vat` gross, `price_discounted` a net sale price — see `ps_prices()` and `oferte/NOTES.md`. It runs every 6 h (once the repo variable `OFERTE_ENABLED=true`) in `.github/workflows/oferte-data.yml`, writes to the orphan `data` branch (force-pushed, one commit), then calls `deploy.yml`. `oferte/data/` is gitignored on `main`. The field mapping lives in `ALIASES`; see `oferte/NOTES.md` for what the API really returns.

**Data quality (v2, 2026-12-26):** a device category (laptops, desktops, tablets, phones) needs proof — the name says early on what it is, or carries CPU + RAM specs — and a price floor (`refine_category()`); accessories move to peripherals, landlines, servers, LED floodlights and torches are dropped. The same shop + full name is one product (`merge_duplicates()`); the other rows become `vr` variants and keep their `/go/` links. `display_name()` cleans ALL-CAPS feed text, `specs()` fills `sp` (CPU, RAM, storage, screen) for the cards, filters and "Help me choose". `dm` is a price drop **we measured** (vs our highest price in 30 days), shown from day 2 as "−X% since we started tracking". These rules also run over stored products, so a rule change cleans the whole catalogue on the next run.

**v3 (2026-12-26):** the crawl reads shops **in turns** (`crawl_in_turns()`, one page each, the starting shop rotates via `cursor["_turn"]`), so a 429 cuts every shop's share instead of starving the last ones; two 429 waits per run. `brand_of()` takes the brand from the name (PCMadd's brand field says "DELL" for everything). `clean_name()` drops barcodes, "duplicat-" and a trailing "Sh"; `short_title()` gives devices a short card title `t` ("Laptop Dell Vostro 3400") because their specs show on their own line. `product_type()` sets `ty` inside a category (headphones/speakers/microphones, mice/keyboards/printers…, monitors/TVs/projectors, AIO/mini/tower), `extra_specs()` adds monitor resolution/Hz, graphics cards and wireless/ANC. Variants are `[id, price, label]`, the label saying what differs. Stored products keep the shop's category (`sc`) so new keyword rules can re-sort them; names that only matched a retired keyword (`RETIRED_RE`) are re-checked by name. Dry runs print a few example names per rejection reason (public product names only).

**Verdicts** come from our own price history, never from the shop's crossed-out price: *Lowest in 90 days*, *Good price* (≥5 % under the 30-day median), *Usual price*, *Discount not confirmed*, *New* (< 7 days of history). Ranking never uses commission. "Same product at other shops" uses exact matches only (EAN, or brand + part number).

**Public logs:** this repo is public. Scripts print counts only — never links, the owner report or commission values.

**Local preview with sample data** (invented prices, banner says so; never written to `oferte/data/`):
```bash
python3 scripts/preview-build.py
python3 scripts/oferte_feed.py --fixture tests/fixtures/feed_sample.json --out _preview/oferte/data
(cd _preview && python3 -m http.server 8000)   # → http://localhost:8000/oferte/
```

**Tests:** `python3 -m unittest discover tests` (the encryption test needs `pip install cryptography`).
