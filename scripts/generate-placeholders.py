#!/usr/bin/env python3
"""Generate modern, branded artwork for any article that lacks a real photo.

For each article in articles.json, if assets/images/<slug>.jpg is missing,
render a premium 16:9 image: a category-tinted gradient with soft depth blobs,
a large translucent device glyph, the TechPicks wordmark, the category, and the
title. Drop a real photo in to override the placeholder at any time.

Requires Pillow. Runs before optimize-images.py in the pipeline.
"""

import json
import sys
from pathlib import Path

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ImportError:
    print("Pillow not installed; skipping placeholder generation.")
    sys.exit(0)

ROOT = Path(__file__).parent.parent
IMAGES = ROOT / "assets" / "images"
MANIFEST = ROOT / "articles.json"

W, H = 1200, 675  # 16:9

# Category → (gradient top-left, gradient bottom-right, glyph)
THEMES = {
    "laptops":    ((49, 46, 129),  (79, 70, 229),  "laptop"),
    "phones":     ((67, 56, 202),  (124, 58, 237), "phone"),
    "audio":      ((30, 58, 138),  (37, 99, 235),  "headphones"),
    "tablets":    ((55, 48, 163),  (109, 40, 217), "tablet"),
    "smart-home": ((30, 64, 175),  (79, 70, 229),  "home"),
    "default":    ((49, 46, 129),  (99, 102, 241), "spark"),
}

FONT_BOLD = [
    "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
]
FONT_REG = [
    "/System/Library/Fonts/Supplemental/Arial.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
]


def font(paths, size):
    for p in paths:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def gradient(c1, c2):
    base = Image.new("RGB", (W, H), c1)
    top = Image.new("RGB", (W, H), c2)
    mask = Image.new("L", (W, H))
    md = ImageDraw.Draw(mask)
    for y in range(H):
        for_val = int(255 * (y / H))
        md.line([(0, y), (W, y)], fill=for_val)
    return Image.composite(top, base, mask)


def add_blobs(img):
    """Soft translucent circles for depth."""
    layer = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    d.ellipse([W - 360, -160, W + 120, 320], fill=(255, 255, 255, 28))
    d.ellipse([-140, H - 300, 260, H + 160], fill=(255, 255, 255, 20))
    layer = layer.filter(ImageFilter.GaussianBlur(50))
    img.paste(layer, (0, 0), layer)
    return img


def draw_glyph(img, kind):
    """Large translucent device glyph, right side."""
    g = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    d = ImageDraw.Draw(g)
    col = (255, 255, 255, 42)
    cx, cy = int(W * 0.72), int(H * 0.52)

    if kind == "laptop":
        d.rounded_rectangle([cx - 150, cy - 110, cx + 150, cy + 50], radius=14, outline=col, width=10)
        d.polygon([(cx - 200, cy + 95), (cx + 200, cy + 95), (cx + 165, cy + 55), (cx - 165, cy + 55)], outline=col, width=10)
    elif kind == "phone":
        d.rounded_rectangle([cx - 70, cy - 130, cx + 70, cy + 130], radius=26, outline=col, width=10)
        d.line([cx - 22, cy + 100, cx + 22, cy + 100], fill=col, width=10)
    elif kind == "headphones":
        d.arc([cx - 130, cy - 140, cx + 130, cy + 120], start=180, end=360, fill=col, width=12)
        d.rounded_rectangle([cx - 150, cy - 20, cx - 100, cy + 110], radius=18, fill=col)
        d.rounded_rectangle([cx + 100, cy - 20, cx + 150, cy + 110], radius=18, fill=col)
    elif kind == "tablet":
        d.rounded_rectangle([cx - 110, cy - 140, cx + 110, cy + 140], radius=20, outline=col, width=10)
    elif kind == "home":
        d.polygon([(cx, cy - 140), (cx + 150, cy - 10), (cx - 150, cy - 10)], outline=col, width=10)
        d.rounded_rectangle([cx - 110, cy - 10, cx + 110, cy + 140], radius=10, outline=col, width=10)
    else:  # spark / generic
        for r in (40, 90, 140):
            d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=col, width=8)

    img.paste(g, (0, 0), g)
    return img


def make(slug, title, category):
    c1, c2, glyph = THEMES.get(category, THEMES["default"])
    img = gradient(c1, c2)
    img = add_blobs(img)
    img = draw_glyph(img, glyph)

    d = ImageDraw.Draw(img)
    brand_f = font(FONT_BOLD, 30)
    cat_f = font(FONT_REG, 26)
    title_f = font(FONT_BOLD, 58)

    # wordmark + divider
    d.text((64, 56), "TechPicks", font=brand_f, fill=(255, 255, 255))
    d.line([(64, 104), (190, 104)], fill=(255, 255, 255), width=3)

    # category pill text
    d.text((64, 132), category.replace("-", " ").upper(), font=cat_f, fill=(199, 210, 254))

    # word-wrapped title, lower-left
    words, lines, cur = title.split(), [], ""
    for w in words:
        t = (cur + " " + w).strip()
        if d.textlength(t, font=title_f) > W * 0.62:
            lines.append(cur); cur = w
        else:
            cur = t
    lines.append(cur)
    lines = lines[:4]

    y = H - 80 - (len(lines) * 66)
    for ln in lines:
        d.text((64, y), ln, font=title_f, fill=(255, 255, 255))
        y += 66

    IMAGES.mkdir(parents=True, exist_ok=True)
    out = IMAGES / f"{slug}.jpg"
    img.save(out, "JPEG", quality=88)
    print(f"  Generated artwork: {out.relative_to(ROOT)} [{category}]")


def main():
    if not MANIFEST.exists():
        print("articles.json not found; nothing to do.")
        return
    articles = json.loads(MANIFEST.read_text())
    created = 0
    for art in articles:
        slug = art["slug"]
        if (IMAGES / f"{slug}.jpg").exists() or (IMAGES / f"{slug}.webp").exists():
            continue
        make(slug, art.get("title", slug), art.get("category", "default"))
        created += 1
    print(f"Placeholder generation complete ({created} created, {len(articles)} articles).")


if __name__ == "__main__":
    main()
