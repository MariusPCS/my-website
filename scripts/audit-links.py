#!/usr/bin/env python3
"""Affiliate link health check.

Because links are re-resolved fresh from the ProfitShare API on every deploy
(source HTML only ever contains {{SLUG}} placeholders), "auditing" means
verifying the link system is healthy — not rewriting built HTML.

Checks:
  1. Every {{SLUG}} placeholder used in any HTML file has an entry in
     affiliate-config.json.  (Hard failure — would ship a dead button.)
  2. Every configured destination still resolves to a tracked ProfitShare
     link, i.e. the advertiser is still approved.  (Warning — falls back to an
     untracked link, so the button still works but earns no commission.)

Runs in the deploy pipeline and on the weekly schedule. Exits non-zero only
for problems that need human attention, which surfaces as a GitHub notification.
"""

import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from profitshare import ProfitShare, ProfitShareError  # noqa: E402

ROOT = Path(__file__).parent.parent
CONFIG = ROOT / "affiliate-config.json"
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")


def used_slugs() -> dict[str, list[str]]:
    """Map each placeholder slug to the files that use it."""
    usage: dict[str, list[str]] = {}
    for path in ROOT.rglob("*.html"):
        for slug in PLACEHOLDER_RE.findall(path.read_text()):
            usage.setdefault(slug, []).append(str(path.relative_to(ROOT)))
    return usage


def main():
    config = json.loads(CONFIG.read_text()).get("links", {})
    usage = used_slugs()

    problems: list[str] = []

    # 1. Every used slug must be configured.
    for slug, files in usage.items():
        if slug not in config:
            problems.append(f"Placeholder {{{{{slug}}}}} used in {files} but missing from affiliate-config.json")

    print(f"Placeholders in use: {len(usage)} | configured slugs: {len(config)}")

    # 2. Verify configured destinations still resolve to tracked links.
    api_user = os.environ.get("PROFITSHARE_API_USER", "")
    api_key = os.environ.get("PROFITSHARE_API_KEY", "")
    if api_user and api_key:
        client = ProfitShare(api_user, api_key)
        untracked = []
        for slug, dest in config.items():
            if slug.startswith("_"):
                continue
            try:
                link = client.create_link(dest, name=f"audit-{slug.lower()}")
                if not (link.get("final_url") or link.get("ps_url")):
                    untracked.append(slug)
            except ProfitShareError:
                untracked.append(slug)
            except Exception as e:  # transient network — don't fail the audit
                print(f"  NOTE [{slug}]: could not verify ({type(e).__name__})")
        if untracked:
            print(f"  WARNING: {len(untracked)} destination(s) not commission-tracked (advertiser not approved?): {', '.join(untracked)}")
        else:
            print("  All configured destinations resolve to tracked links.")
    else:
        print("  Skipping live verification (no ProfitShare credentials).")

    if problems:
        print("\nERROR: affiliate link health check failed:")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)

    print("\nAffiliate link health check passed.")


if __name__ == "__main__":
    main()
