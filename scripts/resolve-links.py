#!/usr/bin/env python3
"""Resolve affiliate placeholder slugs to live ProfitShare tracking links.

Reads `affiliate-config.json` (slug → destination URL), converts each
destination into a tracking link via the ProfitShare API, and writes
`products.json` (slug → tracking URL) for inject-links.py to consume.

Resilience:
  - No credentials  → fall back to cache, else raw destination URLs (links
    still work, just without commission tracking).
  - API/network error or unapproved advertiser → fall back to cached value,
    else the raw destination URL. A warning is logged; the build never fails
    just because a single link could not be tracked.
"""

import json
import os
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from profitshare import ProfitShare, ProfitShareError  # noqa: E402

ROOT = Path(__file__).parent.parent
CONFIG = ROOT / "affiliate-config.json"
OUTPUT = ROOT / "products.json"
CACHE = ROOT / "products_cache.json"


def load_config() -> dict:
    if not CONFIG.exists():
        print(f"ERROR: {CONFIG.name} not found.")
        sys.exit(1)
    return json.loads(CONFIG.read_text()).get("links", {})


def load_cache() -> dict:
    if CACHE.exists():
        try:
            return json.loads(CACHE.read_text())
        except json.JSONDecodeError:
            return {}
    return {}


def main():
    config = load_config()
    cache = load_cache()
    api_user = os.environ.get("PROFITSHARE_API_USER", "")
    api_key = os.environ.get("PROFITSHARE_API_KEY", "")

    products: dict[str, str] = {}

    # No credentials: best-effort with cache, then raw destinations.
    if not api_user or not api_key:
        print("WARNING: ProfitShare credentials not set — links will not be commission-tracked.")
        for slug, dest in config.items():
            products[slug] = cache.get(slug, dest)
        OUTPUT.write_text(json.dumps(products, indent=2))
        print(f"Wrote {len(products)} links (untracked) → {OUTPUT.name}")
        return

    client = ProfitShare(api_user, api_key)
    tracked = 0
    fell_back = 0

    for slug, dest in config.items():
        try:
            link = client.create_link(dest, name=slug.lower())
            final = link.get("final_url") or link.get("ps_url")
            if final:
                products[slug] = final
                tracked += 1
            else:
                raise ProfitShareError("no URL in response")
        except ProfitShareError as e:
            products[slug] = cache.get(slug, dest)
            fell_back += 1
            print(f"  WARNING [{slug}]: {e} — using {'cache' if slug in cache else 'raw URL'}")
        except Exception as e:  # network/transient
            products[slug] = cache.get(slug, dest)
            fell_back += 1
            print(f"  WARNING [{slug}]: {type(e).__name__}: {e} — using {'cache' if slug in cache else 'raw URL'}")

    OUTPUT.write_text(json.dumps(products, indent=2))
    # Only refresh cache with values we actually tracked this run.
    merged_cache = {**cache, **{k: v for k, v in products.items() if k in config}}
    CACHE.write_text(json.dumps(merged_cache, indent=2))
    print(f"Resolved {len(products)} links → {OUTPUT.name} ({tracked} tracked, {fell_back} fallback)")


if __name__ == "__main__":
    main()
