#!/usr/bin/env python3
"""Regenerate sitemap.xml, feed.xml, and both homepage grids from articles.json.

Bilingual aware:
  - sitemap.xml lists EN and RO URLs, each with hreflang alternates.
  - feed.xml is the English feed (RSS readers pick one language).
  - The article grid is regenerated in both index.html and ro/index.html.
"""

import json
import re
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).parent.parent
BASE_URL = "https://mariuspcs.github.io/my-website"

# Static pages: (en_path, ro_path, changefreq, priority)
STATIC_PAGES = [
    ("index.html", "ro/index.html", "weekly", "1.0"),
    ("about.html", "ro/about.html", "monthly", "0.5"),
]


def load_articles() -> list:
    p = ROOT / "articles.json"
    return json.loads(p.read_text()) if p.exists() else []


# ── Sitemap (with hreflang alternates) ────────────────────────────────────────

XHTML = "http://www.w3.org/1999/xhtml"
SMNS = "http://www.sitemaps.org/schemas/sitemap/0.9"


def _add_url(urlset, en_loc, ro_loc, lastmod, changefreq, priority, default="ro"):
    """Add two <url> entries (EN + RO) that cross-reference each other."""
    for loc in (en_loc, ro_loc):
        url = ET.SubElement(urlset, f"{{{SMNS}}}url")
        ET.SubElement(url, f"{{{SMNS}}}loc").text = loc
        if lastmod:
            ET.SubElement(url, f"{{{SMNS}}}lastmod").text = lastmod
        ET.SubElement(url, f"{{{SMNS}}}changefreq").text = changefreq
        ET.SubElement(url, f"{{{SMNS}}}priority").text = priority
        for hreflang, href in (("en", en_loc), ("ro", ro_loc),
                               ("x-default", ro_loc if default == "ro" else en_loc)):
            link = ET.SubElement(url, f"{{{XHTML}}}link")
            link.set("rel", "alternate")
            link.set("hreflang", hreflang)
            link.set("href", href)


def generate_sitemap(articles: list) -> None:
    ET.register_namespace("", SMNS)
    ET.register_namespace("xhtml", XHTML)
    urlset = ET.Element(f"{{{SMNS}}}urlset")

    for en_path, ro_path, freq, priority in STATIC_PAGES:
        en_loc = f"{BASE_URL}/" if en_path == "index.html" else f"{BASE_URL}/{en_path}"
        _add_url(urlset, en_loc, f"{BASE_URL}/{ro_path}", None, freq, priority)

    for a in articles:
        slug = a["slug"]
        _add_url(
            urlset,
            f"{BASE_URL}/articles/{slug}.html",
            f"{BASE_URL}/ro/articles/{slug}.html",
            a.get("updated", a["published"]),
            "monthly",
            "0.8",
        )

    tree = ET.ElementTree(urlset)
    ET.indent(tree, space="  ")
    out = ROOT / "sitemap.xml"
    tree.write(out, xml_declaration=True, encoding="utf-8")
    print(f"Generated: {out.name} ({len(articles)} articles × 2 langs + static)")


# ── RSS Feed (English) ────────────────────────────────────────────────────────

def generate_feed(articles: list) -> None:
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = "TechPicks"
    ET.SubElement(channel, "link").text = BASE_URL
    ET.SubElement(channel, "description").text = "Honest tech reviews and buying guides"
    ET.SubElement(channel, "language").text = "en"
    ET.SubElement(channel, "lastBuildDate").text = datetime.now(timezone.utc).strftime(
        "%a, %d %b %Y %H:%M:%S +0000"
    )
    for a in articles[:20]:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = a["title"]
        ET.SubElement(item, "link").text = f"{BASE_URL}/articles/{a['slug']}.html"
        ET.SubElement(item, "description").text = a.get("description", "")
        ET.SubElement(item, "pubDate").text = datetime.fromisoformat(
            a["published"]
        ).strftime("%a, %d %b %Y 00:00:00 +0000")
        ET.SubElement(item, "guid").text = f"{BASE_URL}/articles/{a['slug']}.html"
        ET.SubElement(item, "category").text = a.get("category", "")

    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    out = ROOT / "feed.xml"
    tree.write(out, xml_declaration=True, encoding="utf-8")
    print(f"Generated: {out.name} ({min(len(articles), 20)} items)")


# ── Homepage grids (EN + RO) ──────────────────────────────────────────────────

# Inline SVG icons (stroke = currentColor, set via .icon in CSS)
CATEGORY_ICONS = {
    "laptops": '<rect x="3" y="4" width="18" height="12" rx="2"/><path d="M2 20h20"/>',
    "phones": '<rect x="7" y="2" width="10" height="20" rx="2"/><path d="M11 18h2"/>',
    "audio": '<path d="M4 14v-2a8 8 0 0 1 16 0v2"/><rect x="2" y="14" width="4" height="6" rx="1"/><rect x="18" y="14" width="4" height="6" rx="1"/>',
    "tablets": '<rect x="4" y="2" width="16" height="20" rx="2"/><path d="M11 18h2"/>',
    "smart-home": '<path d="M3 11 12 3l9 8"/><path d="M5 10v10h14V10"/>',
    "default": '<circle cx="12" cy="12" r="9"/><path d="m9 12 2 2 4-4"/>',
}
ARROW = '<path d="M5 12h14"/><path d="m13 6 6 6-6 6"/>'


def _svg(paths: str) -> str:
    return f'<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">{paths}</svg>'


def card(article: dict, lang: str, featured: bool = False) -> str:
    slug = article["slug"]
    rating = article.get("rating", 0)
    stars = "&#9733;" * int(rating) + "&#9734;" * (5 - int(rating))
    published = article.get("published", "")
    cat_key = article.get("category", "default")
    cat_icon = _svg(CATEGORY_ICONS.get(cat_key, CATEGORY_ICONS["default"]))

    if lang == "ro":
        title = article.get("title_ro", article["title"])
        desc = article.get("description_ro", article.get("description", ""))
        cat = article.get("category_ro", article.get("category", "")).title()
        link = f"articles/{slug}.html"          # within ro/
        img = f"../assets/images/{slug}"
        rating_label = f"Notă: {rating} din 5"
        readmore = "Citește recenzia"
    else:
        title = article["title"]
        desc = article.get("description", "")
        cat = article.get("category", "").title()
        link = f"articles/{slug}.html"
        img = f"assets/images/{slug}"
        rating_label = f"Rating: {rating} out of 5"
        readmore = "Read review"

    cls = "article-card featured" if featured else "article-card"
    return f"""        <article class="{cls}">
          <a href="{link}">
            <picture>
              <source srcset="{img}.webp" type="image/webp" />
              <img src="{img}.jpg" alt="{title}" loading="lazy" width="400" height="225" />
            </picture>
          </a>
          <div class="card-body">
            <span class="category-tag">{cat_icon}{cat}</span>
            <h2><a href="{link}">{title}</a></h2>
            <p>{desc}</p>
            <div class="card-footer">
              <span class="star-rating" aria-label="{rating_label}">{stars}</span>
              <time datetime="{published}">{published}</time>
            </div>
            <a class="card-readmore" href="{link}">{readmore} {_svg(ARROW)}</a>
          </div>
        </article>"""


def update_grid(path: Path, articles: list, lang: str) -> None:
    if not path.exists():
        print(f"WARNING: {path} not found; skipping grid update.")
        return
    content = path.read_text()
    if "<!-- ARTICLE_GRID_START -->" not in content:
        print(f"WARNING: no grid markers in {path}; skipping.")
        return
    cards = "\n".join(card(a, lang, featured=(i == 0 and len(articles) > 1)) for i, a in enumerate(articles))
    block = f"      <!-- ARTICLE_GRID_START -->\n{cards}\n      <!-- ARTICLE_GRID_END -->"
    content = re.sub(
        r"<!-- ARTICLE_GRID_START -->.*?<!-- ARTICLE_GRID_END -->",
        block,
        content,
        flags=re.DOTALL,
    )
    path.write_text(content)
    print(f"Updated grid: {path.relative_to(ROOT)} ({len(articles)} articles, {lang})")


def main():
    articles = load_articles()
    generate_sitemap(articles)
    generate_feed(articles)
    update_grid(ROOT / "index.html", articles, "en")
    update_grid(ROOT / "ro" / "index.html", articles, "ro")


if __name__ == "__main__":
    main()
