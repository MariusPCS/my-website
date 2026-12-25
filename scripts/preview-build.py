#!/usr/bin/env python3
"""Build a local preview into ./_preview without mutating source files.

Copies the static site into _preview/ and injects affiliate links there, so the
committed source keeps its {{SLUG}} placeholders. Serve _preview/ to validate
the fully-resolved site locally:

    python scripts/resolve-links.py        # needs PROFITSHARE_* env vars
    python scripts/preview-build.py
    (cd _preview && python3 -m http.server 8000)
"""

import json
import re
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).parent.parent
BUILD = ROOT / "_preview"
PRODUCTS = ROOT / "products.json"
PLACEHOLDER_RE = re.compile(r"\{\{([A-Z0-9_]+)\}\}")

COPY = ["index.html", "about.html", "404.html", "robots.txt",
        "sitemap.xml", "feed.xml", "style.css", "articles", "ro", "assets",
        "articles.json", "oferte", "go"]


def main():
    if BUILD.exists():
        shutil.rmtree(BUILD)
    BUILD.mkdir()

    for item in COPY:
        src = ROOT / item
        if not src.exists():
            continue
        dst = BUILD / item
        if src.is_dir():
            shutil.copytree(src, dst)
        else:
            shutil.copy2(src, dst)

    products = json.loads(PRODUCTS.read_text()) if PRODUCTS.exists() else {}

    unresolved = set()
    for path in BUILD.rglob("*.html"):
        text = path.read_text()
        for slug in set(PLACEHOLDER_RE.findall(text)):
            if slug in products:
                text = text.replace(f"{{{{{slug}}}}}", products[slug])
            else:
                unresolved.add(slug)
        path.write_text(text)

    if unresolved:
        print(f"WARNING: unresolved placeholders (no products.json entry): {', '.join(sorted(unresolved))}")
    print(f"Preview built in {BUILD.relative_to(ROOT)}/ — serve it with:")
    print("  (cd _preview && python3 -m http.server 8000)")


if __name__ == "__main__":
    main()
