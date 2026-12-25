#!/usr/bin/env python3
"""Phase 0 probe for the Oferte app: what does the ProfitShare API really return?

Prints, for every approved advertiser:
  - the product feed's field names, page count and product count (if any),
  - one sample product (public data: name, price, link, image…),
  - whether the product link is already a tracked ProfitShare link,
plus the field names of campaigns and commissions.

Commission VALUES are never printed: this repo is public, so its Actions logs
are too. Only field names and counts are shown. With --out <dir> (local runs
only) the raw first pages are saved there for a closer look.

    PROFITSHARE_API_USER=… PROFITSHARE_API_KEY=… python3 scripts/oferte_probe.py --out /tmp/x
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
from datetime import date, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from profitshare import ProfitShare  # noqa: E402


def shape(value, depth: int = 0):
    """Field names and value types, without the values themselves."""
    if isinstance(value, dict):
        if depth > 2:
            return "{…}"
        return {k: shape(v, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, list):
        return [shape(value[0], depth + 1)] if value else []
    return type(value).__name__


def find_list(payload):
    """The first list of dicts in a payload (where the products live)."""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("products", "items", "data", "campaigns", "commissions"):
            if isinstance(payload.get(key), list):
                return payload[key]
        for v in payload.values():
            if isinstance(v, list) and v and isinstance(v[0], dict):
                return v
    return []


def call(label, fn, *args):
    try:
        return fn(*args)
    except urllib.error.HTTPError as e:
        print(f"  {label}: HTTP {e.code} {e.reason}")
        if e.code in (403, 429, 503):
            print(f"  rate/limit headers: { {k: v for k, v in e.headers.items() if 'limit' in k.lower() or k.lower() == 'retry-after'} }")
    except Exception as e:  # noqa: BLE001
        print(f"  {label}: {type(e).__name__}: {e}")
    return None


def num(v):
    try:
        return float(str(v).replace(",", "."))
    except (TypeError, ValueError):
        return None


def stats(client, advertisers):
    """What do price, price_vat and price_discounted mean, shop by shop?"""
    import statistics as st
    for adv_id, adv in advertisers.items():
        cat = adv.get("category", "") if isinstance(adv, dict) else ""
        url = adv.get("url", "") if isinstance(adv, dict) else ""
        page = call("products", client.get_products, adv_id, 1)
        time.sleep(1.2)
        rows = find_list(page) if page is not None else []
        head = f"{adv.get('name', adv_id)} | {cat} | {url}"
        if not rows:
            print(f"{head} | no feed")
            continue
        vat_ratio, disc_ratio, disc_vs_vat, with_disc = [], [], [], 0
        for r in rows:
            p, pv, pd = num(r.get("price")), num(r.get("price_vat")), num(r.get("price_discounted"))
            if p and pv:
                vat_ratio.append(round(pv / p, 3))
            if pd:
                with_disc += 1
                if p:
                    disc_ratio.append(round(pd / p, 3))
                if pv:
                    disc_vs_vat.append(round(pd / pv, 3))
        med = lambda xs: st.median(xs) if xs else None  # noqa: E731
        cats = sorted({str(r.get("category_name", ""))[:30] for r in rows})[:6]
        print(f"{head} | pages {page.get('total_pages')} | vat/price med {med(vat_ratio)} "
              f"min {min(vat_ratio, default=None)} max {max(vat_ratio, default=None)} | "
              f"discounted {with_disc}/{len(rows)} disc/price med {med(disc_ratio)} disc/vat med {med(disc_vs_vat)} | "
              f"brand {sum(1 for r in rows if r.get('brand_name'))}/{len(rows)} "
              f"part# {sum(1 for r in rows if r.get('part_number'))}/{len(rows)} | cats {cats}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", help="local folder for raw first pages (never use in CI)")
    ap.add_argument("--stats", action="store_true",
                    help="per shop: category, domain, price-field ratios and category names (no samples)")
    args = ap.parse_args()
    if args.out and os.environ.get("CI"):
        sys.exit("--out is for local runs only: raw pages must not end up in public CI artifacts.")

    client = ProfitShare(os.environ.get("PROFITSHARE_API_USER", ""),
                         os.environ.get("PROFITSHARE_API_KEY", ""))
    out = Path(args.out) if args.out else None
    if out:
        out.mkdir(parents=True, exist_ok=True)

    advertisers = call("advertisers", client.get_advertisers) or {}
    items = advertisers.items() if isinstance(advertisers, dict) else enumerate(advertisers)
    print(f"Approved advertisers: {len(advertisers)}")
    first = next(iter(advertisers.values()), None) if isinstance(advertisers, dict) else None
    if first:
        print(f"Advertiser fields: {json.dumps(shape(first))}")

    if args.stats:
        return stats(client, advertisers)

    for adv_id, adv in items:
        name = adv.get("name", adv_id) if isinstance(adv, dict) else adv_id
        print(f"\n== {name} (id {adv_id})")
        page = call("products", client.get_products, adv_id, 1)
        time.sleep(1.5)
        if page is None:
            continue
        products = find_list(page)
        meta = {k: v for k, v in page.items() if not isinstance(v, (list, dict))} if isinstance(page, dict) else {}
        print(f"  page meta: {meta}")
        print(f"  products on page 1: {len(products)}")
        if products:
            sample = products[0]
            print(f"  product fields: {json.dumps(shape(sample))}")
            print(f"  sample: {json.dumps(sample, ensure_ascii=False)[:900]}")
            link = str(sample.get("link") or sample.get("url") or "")
            print(f"  link already tracked: {'profitshare' in link or 'psid' in link or 'l.profitshare.ro' in link}")
        if out:
            (out / f"products-{adv_id}.json").write_text(json.dumps(page, ensure_ascii=False, indent=1))

    print("\n== campaigns")
    camp = call("campaigns", client.get_campaigns, 1)
    if camp is not None:
        rows = find_list(camp)
        print(f"  count on page 1: {len(rows)}")
        if rows:
            print(f"  fields: {json.dumps(shape(rows[0]))}")
        if out:
            (out / "campaigns.json").write_text(json.dumps(camp, ensure_ascii=False, indent=1))

    print("\n== commissions (field names only)")
    today = date.today()
    com = call("commissions", client.get_commissions,
               (today - timedelta(days=90)).isoformat(), today.isoformat(), 1)
    if com is not None:
        rows = find_list(com)
        print(f"  rows on page 1 (last 90 days): {len(rows)}")
        if rows:
            print(f"  fields: {json.dumps(shape(rows[0]))}")
        if out:
            (out / "commissions.json").write_text(json.dumps(com, ensure_ascii=False, indent=1))

    print("\n== sub-ID check")
    probe = call("create_link", client.create_link,
                 "https://www.emag.ro/laptopuri/c?ref=oferte_probe", "oferte-probe")
    if probe:
        print(f"  link fields: {json.dumps(shape(probe))}")
        print(f"  final_url: {probe.get('final_url') or probe.get('ps_url')}")
    print("  Sub-IDs: check the ProfitShare docs / account for a 'subid' or channel parameter;")
    print("  record the answer in oferte/NOTES.md.")


if __name__ == "__main__":
    main()
