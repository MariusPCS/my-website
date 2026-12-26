#!/usr/bin/env python3
"""Build the data of the Oferte app (oferte/) from the ProfitShare API.

    python3 scripts/oferte_feed.py                      # live: needs PROFITSHARE_* env
    python3 scripts/oferte_feed.py --fixture tests/fixtures/feed_sample.json \
        --out _preview/oferte/data                      # offline, sample data

The output folder is also the state: price history, the link cache and the last
index are read from it and written back, so each run builds on the previous one.
In CI that folder lives on the orphan `data` branch (see oferte-data.yml).

Files written (all JSON unless noted):
  meta.json            when, from where, per-store counts, ok/partial
  index.json           slim product list for the app (cards, search, Help me choose)
  links.json           product id → tracked link, the allowlist used by /go/
  history/<x>.json     price history, sharded by the id's first character
  changes.json         per-run changelog: new, price drops, back in stock, gone
  promos.json          current campaigns and vouchers
  owner.enc            encrypted owner report (needs OWNER_PASSPHRASE)
  rss/<cat>.xml        good deals per category
  linkcache.json       destination URL → tracked link, so each link is made once

Be polite to the API: 1–2 s between requests, stop on HTTP 403/429/503, and a
cap on pages per store and on new links per run. If a run fetches nothing, the
previous files are left untouched and the script exits non-zero.
"""

from __future__ import annotations

import argparse
import base64
import hashlib
import json
import os
import random
import re
import statistics
import sys
import time
import unicodedata
import urllib.error
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlparse
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "oferte" / "data"
PICKS = ROOT / "oferte" / "picks.json"
APP_URL = "https://mariuspcs.github.io/my-website/oferte/"

PAGES_PER_RUN = int(os.environ.get("OFERTE_PAGES_PER_RUN", "60"))   # cap per shop; the crawl rolls on
# ProfitShare answered HTTP 429 after ~55 requests at 1–2 s spacing (dry run 2026-12-25):
# keep 3–4.5 s between requests and a budget per run, shared out by shop size.
REQUESTS_PER_RUN = int(os.environ.get("OFERTE_REQUESTS_PER_RUN", "150"))
GAP = (3.0, 4.5)
MAX_RETRY_AFTER = 120         # wait for a 429's Retry-After up to this many seconds
MAX_WAITS = 2                 # live runs hit 429 at ~64 and ~125 requests: wait twice, then stop
MAX_NEW_LINKS = int(os.environ.get("OFERTE_MAX_NEW_LINKS", "300"))
MAX_PER_CATEGORY = 400
EXPIRE_DAYS = 21              # a product not seen in a full crawl cycle (~4–5 days) + margin is gone
# Only these ProfitShare advertiser categories are crawled (probe of 2026-12-25).
FEED_ADVERTISER_CATEGORIES = {"IT&C", "Retail", "Cadouri & Flori"}
# eMAG has no product feed through the API: the app offers its categories instead.
SHORTCUT_LABELS = {
    "EMAG_LAPTOPS": ("Laptopuri", "Laptops"), "EMAG_PHONES": ("Telefoane", "Phones"),
    "EMAG_TABLETS": ("Tablete", "Tablets"), "EMAG_HEADPHONES": ("Căști", "Headphones"),
    "EMAG_SMARTWATCH": ("Smartwatch", "Smartwatches"), "EMAG_HOME": ("Toate ofertele eMAG", "All eMAG deals"),
}
HISTORY_DAYS = 120
MIN_HISTORY_DAYS = 7          # no verdict before a week of our own data
GOOD_PRICE = 0.95             # ≥5 % under the 30-day median
CHANGE_RUNS_KEPT = 30
STOP_CODES = (403, 429, 503)

# Owner "make a link" accepts only approved ProfitShare advertisers. The live list comes
# from the API on each run (meta.json → approved); this is the fallback.
APPROVED_DOMAINS = ["emag.ro", "abdcomputer.ro", "forit.ro", "pcmadd.com", "techstar.ro", "citgrup.ro",
                    "dwyn.ro", "vexio.ro", "vonmag.ro"]

CATEGORIES = ["laptops", "desktops", "phones", "tablets", "audio", "monitors-tv", "peripherals", "smart-home"]

# Accessories are left out: a phone case is not a phone deal.
EXCLUDE = ["husa", "folie", "cablu", "incarcator", "adaptor", "suport", "carcasa",
           "case for", "screen protector", "charger", "cable", "stylus", "skin ",
           # parts and bags are not deals on the device (dry run 2026-12-25)
           "tastatura laptop", "tastatura pentru laptop", "baterie laptop", "acumulator", "display laptop",
           "ecran laptop", "balama", "piesa", "piese", "rucsac", "geanta", "cooler laptop", "dock",
           "secret santa", "pachet cadou", "cutie cadou", "manusi", "alimentator", "sursa laptop",
           "pentru smartphone", "pentru telefon", "pentru laptop", "pentru tableta",
           # landline phones, wall sockets, servers, upgrade kits, torches (live data 2026-12-26)
           "dect", "telefon fix", "rj11", "rj45", "priza telefon", "server", "upgrade kit", "lanterna",
           "voip", "telefon ip", "ip phone", "telefon analogic", "telefon fara fir", "telefon desktop",
           # personal care that calls itself "multifunctional"
           "coafat", "masaj", "epilator", "aparat de ras", "uscator de par", "placa de par",
           # kitchen appliances (a "multifunctional" toaster sat among printers, 2026-12-26)
           "toaster", "toasting", "prajitor", "friteuza", "blender", "cafetiera", "espressor", "fierbator", "gratar electric"]

KEYWORDS = [
    ("tablets", ["tableta", "tablet", "ipad"]),
    ("laptops", ["laptop", "notebook", "ultrabook", "macbook", "chromebook"]),
    ("desktops", ["calculator", "desktop pc", "sistem pc", "mini pc", "all-in-one", "all in one",
                  "workstation", "pc gaming", "unitate pc"]),
    ("phones", ["telefon", "smartphone", "iphone", "smartwatch", "ceas inteligent",
                "bratara fitness", "phone"]),
    ("audio", ["casti", "headphone", "earbuds", "boxe", "boxa", "speaker", "soundbar",
               "headset", "microfon"]),
    # not plain "proiector": in Romanian that is also an LED floodlight or a kids' torch (live data 2026-12-26)
    ("monitors-tv", ["monitor", "televizor", "smart tv", "led tv", "oled", "qled", "videoproiector",
                     "proiector video", "proiector multimedia"]),
    # not plain "multifunctional": a hair styler and a scalp massager are "multifunctional" too (live data 2026-12-26)
    ("peripherals", ["mouse", "tastatura", "keyboard", "imprimanta", "multifunctional laser", "multifunctional inkjet",
                     "multifunctionala laser", "multifunctionala inkjet", "echipament multifunctional",
                     "webcam", "camera web", "router", "mesh", "ssd", "hdd", "memorie ram", "placa video",
                     "gamepad", "controller"]),
    ("smart-home", ["smart home", "bec inteligent", "priza inteligenta", "camera supraveghere",
                    "aspirator robot", "robot aspirator", "termostat inteligent", "termostat smart", "termostat wifi", "sonerie video",
                    "alexa", "google home", "google nest"]),
]

# keywords that matched non-tech things and were narrowed (live data 2026-12-26)
RETIRED_RE = re.compile(r"multifunctional|proiector")
REFURB_RE = re.compile(r"refurbished|recondition|resigilat|open box|second[ -]hand|folosit|(^|[^a-z0-9])sh([^a-z0-9]|$)")

# ProfitShare field names, confirmed by scripts/oferte_probe.py (see oferte/NOTES.md).
# Each list is tried in order; the first non-empty value wins.
ALIASES = {
    "name": ["name", "title", "product_name"],
    "url": ["link", "url", "product_url", "deeplink"],
    "affiliate": ["affiliate_link", "tracking_link"],
    "image": ["image", "image_url", "img", "picture", "image_link"],
    "brand": ["brand_name", "brand", "manufacturer", "producer"],
    "category": ["category_name", "category", "categories", "category_path"],
    "ean": ["ean", "gtin", "ean13", "barcode"],
    "mpn": ["mpn", "part_number", "product_code", "model"],
    "stock": ["in_stock", "availability", "stock", "available"],
}


# Shops whose `price_vat` is really the price WITHOUT VAT, verified against their pages
# (2026-12-25: PCMadd mouse HP Z5000 feed 70 → page 85 lei; monitor Dell P2314Ht 297 → 359).
VAT_NET_SHOPS = {"PCMadd.com": 1.21}


def ps_prices(raw: dict, store: str = "") -> tuple[float | None, float | None, str]:
    """The shopper's price and the shop's own pre-discount price, both WITH VAT.

    Confirmed by the probe on 27 shops (2026-12-25):
      price             without VAT
      price_vat         with VAT (price × 1.21; a few feeds still use 1.19, some send 1.0)
      price_discounted  the sale price WITHOUT VAT, or "" when there is no sale
    So the sale price with VAT is price_discounted × price_vat / price.

    Only a ratio of 1.1–1.25 (19 % or 21 % VAT) is trusted. Around 1.0 the shop sends
    net prices in both fields (Hotpick's own page even labels them "Fără TVA"), so the
    shopper's price is unknown: skip, unless the shop is in VAT_NET_SHOPS (checked by
    hand). Anything else is inconsistent. → (price, old, "" or reason skipped)
    """
    net, gross, disc = parse_price(raw.get("price")), parse_price(raw.get("price_vat")), parse_price(raw.get("price_discounted"))
    if store in VAT_NET_SHOPS:
        base = gross or net
        return (round(base * VAT_NET_SHOPS[store], 2), None, "") if base else (None, None, "no price")
    if not gross:
        return None, None, "no price"
    if not net:
        return None, None, "VAT unclear"
    ratio = gross / net
    if 0.995 <= ratio < 1.1:
        return None, None, "VAT unclear"
    if not 1.1 <= ratio <= 1.25:
        return None, None, "inconsistent VAT"
    if disc and disc < net * 0.995:
        return round(disc * ratio, 2), gross, ""
    return gross, None, ""


# ── small helpers ────────────────────────────────────────────────────────────

def fold(text: str) -> str:
    """Lowercase without diacritics, so 'Căști' and 'casti' match."""
    text = unicodedata.normalize("NFKD", str(text or ""))
    return "".join(c for c in text if not unicodedata.combining(c)).lower()


def parse_price(value) -> float | None:
    """'1.299,99 lei', '1299.99', 1299 → 1299.99. None when not a price."""
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value) if value > 0 else None
    s = re.sub(r"[^\d,.]", "", str(value))
    if not s:
        return None
    if "," in s and "." in s:           # the last separator is the decimal one
        if s.rfind(",") > s.rfind("."):
            s = s.replace(".", "").replace(",", ".")
        else:
            s = s.replace(",", "")
    elif "," in s:
        head, _, tail = s.rpartition(",")
        s = f"{head.replace(',', '')}.{tail}" if len(tail) <= 2 else s.replace(",", "")
    elif s.count(".") > 1 or (s.count(".") == 1 and len(s.rpartition(".")[2]) == 3):
        s = s.replace(".", "")          # 1.299 = thousands
    try:
        v = round(float(s), 2)
    except ValueError:
        return None
    return v if v > 0 else None


def pick(raw: dict, field: str):
    for key in ALIASES[field]:
        v = raw.get(key)
        if v not in (None, "", [], {}):
            return v
    return None


def is_tracked(url: str) -> bool:
    u = (url or "").lower()
    return "profitshare" in u or "psid=" in u


def canonical_url(url: str) -> str:
    p = urlparse(url or "")
    return f"{p.netloc.lower().removeprefix('www.')}{p.path.rstrip('/')}"


def stable_id(store: str, ean: str | None, mpn: str | None, url: str, name: str) -> str:
    """Same product at the same store → same id on every run (keeps /go/ links alive)."""
    key = (f"e:{ean}" if ean else f"m:{fold(mpn)}" if mpn
           else f"u:{canonical_url(url)}" if url and not is_tracked(url) else f"n:{fold(name)}")
    digest = hashlib.sha1(f"{fold(store)}|{key}".encode()).digest()
    return base64.b32encode(digest).decode().lower()[:10]


def clean_ean(value) -> str | None:
    digits = re.sub(r"\D", "", str(value or ""))
    digits = digits.lstrip("0")
    return digits if len(digits) >= 8 else None


NAME_TYPE_CHARS = 30   # "HP EliteDesk … SSD 256": spec words late in a name don't say what it is


def categorize(category_text: str, name: str) -> str | None:
    """Product names start with what the thing is ("Laptop DELL…", "Webcam cu microfon…"),
    so the name decides first and the type word that appears earliest in it wins. The
    shop's category is the fallback (PCMadd's "Desktop PC & Monitoare" is too broad)."""
    cat, nm = fold(category_text), fold(name)
    if any(x in nm for x in EXCLUDE):
        return None
    for text, limit in ((nm, NAME_TYPE_CHARS), (cat, 10_000)):
        best = None
        for key, words in KEYWORDS:
            for w in words:
                m = re.search(rf"(^|[^a-z]){re.escape(w)}", text)
                if m and m.start() <= limit and (best is None or m.start() < best[0]):
                    best = (m.start(), key)
        if best:
            return best[1]
    return None


# ── device proof, clean names, specs (v2, live data review 2026-12-26) ───────

# A device category needs proof: the name says early on what the thing is, or it carries
# CPU + RAM specs. Otherwise a lamp, a PSU or a RAM stick lands in "laptops".
DEVICE_WORDS = {
    "laptops": ["laptop", "notebook", "ultrabook", "macbook", "chromebook"],
    "desktops": ["calculator", "desktop", "sistem pc", "mini pc", "all-in-one", "all in one", "workstation",
                 "unitate pc", "imac", "mac mini", "pc gaming"],
    "tablets": ["tableta", "tablet", "ipad"],
    # not plain "telefon": VoIP, analogue and cordless desk phones are not phone deals (live data 2026-12-26)
    "phones": ["telefon mobil", "smartphone", "iphone", "galaxy", "redmi", "pixel", "smartwatch", "ceas inteligent",
               "bratara fitness"],
    "monitors-tv": ["monitor", "televizor", "tv", "videoproiector", "proiector", "display", "oled", "qled"],
}
WHOLE_WORD_CATS = ("monitors-tv",)      # "monitorizare" (a relay) is not a monitor
DEVICE_WORD_CHARS = 12          # "Apple MacBook", "Mini Telefon Mobil": the device word comes first
ACCESSORY_RE = re.compile(r"(^|[^a-z])(memorie|memory|dram|sodimm|udimm|psu|sursa|power supply|lampa|lamp|stand|"
                          r"upgrade|baterie|battery|docking|replicator|cooler|ventilator|telecomanda|stativ|brat)([^a-z]|$)")
CPU_RE = re.compile(r"(intel|amd |ryzen|core ?i[3579]|xeon|celeron|pentium|apple m\d|snapdragon|exynos|"
                    r"helio|dimensity|athlon|core ultra)")
PRICE_FLOOR = {"laptops": 400, "desktops": 300, "tablets": 200, "phones": 100, "monitors-tv": 150}


def refine_category(name: str, cat: str | None, price: float | None) -> str | None:
    """Second look at a category, from the name and price alone, so it also works on stored
    products: device categories need proof, accessories move to peripherals, junk is dropped."""
    if not cat:
        return None
    nm = fold(name)
    if any(x in nm for x in EXCLUDE):
        return None
    if cat == "monitors-tv" and re.search(r"interfon|commax", nm):
        return "smart-home"                   # an intercom's screen is not a monitor (live data 2026-12-26)
    if cat in DEVICE_WORDS:
        if cat in WHOLE_WORD_CATS:
            early = any((m := re.search(rf"(^|[^a-z]){re.escape(w)}([^a-z]|$)", nm)) and m.start() <= DEVICE_WORD_CHARS
                        for w in DEVICE_WORDS[cat])
        else:
            early = any(0 <= nm.find(w) <= DEVICE_WORD_CHARS for w in DEVICE_WORDS[cat])
        has_specs = bool(CPU_RE.search(nm)) and bool(specs(name).get("r"))
        accessory = bool(ACCESSORY_RE.search(nm)) and not CPU_RE.search(nm)
        if accessory or not (early or has_specs):
            return "peripherals" if accessory and cat in ("laptops", "desktops", "monitors-tv") else None
    if cat == "monitors-tv":
        if "proiector" in nm and not re.search(r"videoproiector|proiector (video|multimedia)|ansi|1080p|full hd|4k", nm):
            return None                       # LED floodlights and kids' torches, not projectors
        if ACCESSORY_RE.search(nm):
            return "peripherals"              # monitor stands and arms
    if price is not None and price < PRICE_FLOOR.get(cat, 0):
        return None
    return cat


KEEP_UPPER = {"HDMI", "NVME", "QLED", "OLED", "WQHD", "DECT", "ANSI", "GDDR", "LPDDR", "UEFI", "NFC", "SATA",
              "ASUS", "MSI", "AOC", "BENQ", "JBL", "AKG", "WIFI", "UDIMM", "SODIMM", "DIMM", "MIMO"}
ACRONYMS = {"HP", "LG", "TV", "SSD", "HDD", "USB", "LED", "RAM", "AMD", "GB", "TB", "IPS", "LCD", "FHD", "UHD", "QHD",
            "SFF", "DVD", "CPU", "GPU", "PC", "AIO", "ROG", "NFC", "GSM", "SIM", "LTE", "OS", "ANC", "BT", "IR",
            "UPS", "DDR", "VGA", "DVI", "RGB", "PSU", "ITX", "ATX", "SAS", "SD", "MB", "KB", "TWS", "HD", "AI", "IP",
            "MSI", "AOC", "JBL", "AKG", "TUF", "ZTE", "TCL", "OLED", "XL", "XXL", "II", "III", "IV"}
STYLE = {"NVME": "NVMe", "WIFI": "WiFi", "BENQ": "BenQ"}


INCH_RE = re.compile(r"(\d)\s?(?:''|'|”|″|\")(?=[\s,.;)]|$)")


def display_name(name: str) -> str:
    """Readable shop text: no ALL-CAPS shouting, no "model:" or ";" noise, no doubled halves.
    Model codes (anything with a digit) and short acronyms (HP, LG, SSD) stay as they are."""
    s = re.sub(r"\s+", " ", str(name or "")).strip()
    s = INCH_RE.sub(r"\1″", s)                            # 24' / 24'' / 24" → 24″
    s = re.sub(r"(?i)\bmodel\s*(?::\s*|\s+(?=\S*\d))", "", s).replace(";", ",")   # "model: Z5000", "model P2314Ht"
    s = re.sub(r"\s+,", ",", s)
    s = re.sub(r",(?=[^\s\d])", ", ", s).strip(" ,")     # "13,3\"" keeps its decimal comma
    words = s.split(" ")
    half = len(words) // 2
    if len(words) % 2 == 0 and half >= 2 and words[:half] == words[half:]:
        words = words[:half]

    letters = [ch for ch in "".join(words) if ch.isalpha()]
    shouting = len(letters) > 0 and sum(ch.isupper() for ch in letters) / len(letters) > 0.6

    def fix(w: str) -> str:
        core = re.sub(r"[^A-Za-zĂÂÎȘȚŞŢăâîșțşţ]", "", w)
        if any(ch.isdigit() for ch in w) or not core.isupper() or core in ACRONYMS:
            return w
        if len(core) < 4 and not (shouting and len(core) >= 2):
            return w
        if core in KEEP_UPPER:
            return w.replace(core, STYLE.get(core, core))
        return re.sub(r"[A-Za-zĂÂÎȘȚŞŢăâîșțşţ]+", lambda m: m.group(0)[0] + m.group(0)[1:].lower(), w)
    return " ".join(fix(w) for w in words)


_RAM_PATTERNS = [
    re.compile(r"\bram\s*:?\s*(\d{1,3})\s?gb\b"),
    re.compile(r"(?<![\d.,])(\d{1,3})\s?gb\s*(?:ram|ddr\d|lpddr\d|memorie|unified)\b"),
    re.compile(r"\bmemorie(?: ram)?\s*:?\s*(\d{1,3})\s?gb\b"),
]
_STORAGE_RE = re.compile(r"(?<![\d.,])(\d{1,4}(?:[.,]\d)?)\s?(tb|gb)\b")
_STORAGE_TYPES = (("nvme", "SSD"), ("ssd", "SSD"), ("emmc", "eMMC"), ("hdd", "HDD"))
_SCREEN_RE = re.compile(r"(?<![\d.,])(\d{1,3}(?:[.,]\d{1,2})?)\s?(?:\"|”|″|''|'|inch|inchi|inci|\binch\b)")
_CPU_PATTERNS = [
    (re.compile(r"(?i)\bcore\s*ultra\s*([579])\s*(\d{3}[a-z]{0,2})?"), lambda m: f"Ultra {m.group(1)} {m.group(2) or ''}".strip()),
    (re.compile(r"(?i)\b(?:core\s*)?(i[3579])(?:[\s-]+(\d{4,5}[a-z]{0,2}\d?))?\b"),
     lambda m: f"{m.group(1).lower()}-{m.group(2).upper()}" if m.group(2) else m.group(1).lower()),
    (re.compile(r"(?i)\bryzen\s*([3579])(?:\s*pro)?\s*(\d{4}[a-z]{0,2})?"), lambda m: f"Ryzen {m.group(1)} {(m.group(2) or '').upper()}".strip()),
    (re.compile(r"(?i)\bxeon\s+(?:(?:dual|quad|hexa|octa|six|eight)[\s-]core\s+)?(?:gold\s+|silver\s+|bronze\s+|w-)?([a-z]?\d?-?\d{4}[a-z]?(?:\s+v\d)?)"), lambda m: f"Xeon {m.group(1).upper()}"),
    (re.compile(r"(?i)\bapple\s+m(\d{1,2})(\s+(?:pro|max|ultra))?"), lambda m: f"M{m.group(1)}{(m.group(2) or '').title()}"),
    (re.compile(r"(?i)\b(celeron|pentium|athlon)\s*([a-z]?\d{3,5}[a-z]?)?"), lambda m: f"{m.group(1).title()} {m.group(2) or ''}".strip()),
    (re.compile(r"(?i)\b(snapdragon|exynos|helio|dimensity)\s*([a-z]?\d{2,4}[a-z+]*)?"), lambda m: f"{m.group(1).title()} {m.group(2) or ''}".strip()),
]
SPEC_CATS = ("laptops", "desktops", "tablets", "phones", "monitors-tv")


def specs(name: str, cat: str = "") -> dict:
    """Compact specs from the name: c CPU, r RAM GB, s storage GB, t storage type, in screen inches.
    Word boundaries everywhere: "256 GB" must never read as 56 GB of RAM."""
    nm = fold(name)
    out: dict = {}
    for rx, fmt in _CPU_PATTERNS:
        m = rx.search(name)
        if m:
            out["c"] = fmt(m)
            break
    ram = None
    for rx in _RAM_PATTERNS:
        m = rx.search(nm)
        if m and 1 <= int(m.group(1)) <= 512:
            ram = int(m.group(1))
            break
    phone = re.search(r"(?<![\d.,])(\d{1,2})\s?(?:gb)?\s?/\s?(\d{1,4})\s?(gb|tb)\b", nm)   # "8/256GB", "/24GB/1TB"
    slash = bool(phone) and (cat in ("phones", "tablets") or "gb" in nm[phone.start():phone.end() - 2])
    if ram is None and slash:
        ram = int(phone.group(1))
    if ram:
        out["r"] = ram
    best = None
    for m in _STORAGE_RE.finditer(nm):
        gb = float(m.group(1).replace(",", ".")) * (1024 if m.group(2) == "tb" else 1)
        if gb < 32 or (ram and gb == ram):
            continue
        around = nm[max(0, m.start() - 12):m.end() + 12]
        if re.search(r"ddr|ram|gddr|memorie|video|vram", nm[max(0, m.start() - 8):m.end() + 8]) and not re.search(r"ssd|hdd|nvme|emmc", around):
            continue
        kind = next((v for k, v in _STORAGE_TYPES if k in around.replace("hdd:", "")), "")   # "HDD:" is only PCMadd's label
        if kind == "HDD" and "ssd" in around:       # PCMadd writes "HDD: 256 GB SSD"
            kind = "SSD"
        labelled = "hdd:" in nm[max(0, m.start() - 8):m.start()]       # PCMadd: "HDD: 256 GB" (type unknown)
        if not kind and not labelled and cat not in ("phones", "tablets") and not (slash and phone.start(2) <= m.start() < phone.end()):
            continue
        if not kind and "apple" in nm:
            kind = "SSD"
        if best is None or gb > best[0]:
            best = (gb, kind)
    if best:
        out["s"] = int(best[0])
        if best[1]:
            out["t"] = best[1]
    m = _SCREEN_RE.search(nm)
    if m:
        inches = float(m.group(1).replace(",", "."))
        if 5 <= inches <= 120:
            out["in"] = inches
    return out


def merge_duplicates(items: list) -> list:
    """One entry per shop + name: the cheapest (in stock first) stays and lists the others as
    variants [id, price, label]. The label says what differs ("16 GB · 512 GB SSD"), when the
    names say it. Their ids stay buyable, so shared /go/ links keep working."""
    groups: dict = {}
    for e in items:
        full = e.pop("_full", None) or e["n"]
        e["_f"] = full
        key = re.sub(r"\s+", " ", INCH_RE.sub(r"\1\"", fold(full))).strip()   # the full name: configs differ late
        groups.setdefault((e["s"], key), []).append(e)
    out = []
    for rows in groups.values():
        rows.sort(key=lambda e: (0 if e["st"] else 1, e["p"]))
        main = rows[0]
        if len(rows) > 1:
            main["vr"] = [[e["id"], e["p"], variant_label(main["_f"], e["_f"], e.get("c", ""))] for e in rows[1:]]
        out.append(main)
    for e in items:
        e.pop("_f", None)
    return out


def variant_label(main: str, other: str, cat: str = "") -> str:
    """What a variant has that the main row has not: its specs if they differ, else its extra words."""
    a, b = specs(main, cat), specs(other, cat)
    diff = [k for k in ("c", "r", "s") if b.get(k) and b.get(k) != a.get(k)]
    if diff:
        parts = []
        if b.get("c") and "c" in diff:
            parts.append(b["c"])
        if b.get("r"):
            parts.append(f"{b['r']} GB")
        if b.get("s"):
            parts.append(f"{b['s'] // 1024} TB" if b["s"] >= 1024 and b["s"] % 1024 == 0 else f"{b['s']} GB")
        return " · ".join(parts)
    wa = set(fold(display_name(main)).split())
    extra = [w for w in display_name(other).split() if fold(w) not in wa]
    return " ".join(extra)[:40]


# ── v3: brands, short titles, product types, more specs (live data review 2026-12-26) ──

# Shops' brand fields can't be trusted (PCMadd labels every product "DELL"): the brand is the one
# the name says, else the feed's if the name contains it, else unknown. Not Intel/AMD/NVIDIA:
# in a name they are parts. Not words that are also ordinary words ("well", "cat", "muse").
BRAND_LIST = """Apple Dell HP Lenovo ASUS Acer MSI Samsung LG Xiaomi Huawei Honor Sony Philips AOC BenQ ViewSonic
iiyama Eizo Gigabyte Logitech Razer Corsair SteelSeries HyperX JBL Sennheiser Bose Edifier Marshall Panasonic
Epson Brother Canon Kyocera Lexmark Xerox Zebra TP-Link D-Link Netgear MikroTik Ubiquiti Imou Tenda Mercusys Cudy
Shelly Sonoff Aqara SwitchBot Tuya Hikvision HiLook Dahua Ezviz Reolink Tapo Gosund NiteBird Yeelight Meross
Nokia Motorola Oppo Realme Google OnePlus Microsoft Kingston Crucial Seagate SanDisk Transcend ADATA Intenso
Verbatim Serioux Sandberg Trust Genius A4Tech Delux Redragon Marvo Esperanza Tracer Kruger&Matz Sencor Pioneer
BoomTone Ibiza V-Tac XO TED Kensington Wozinsky Elo Commax Nedis Hama Baseus Anker Ugreen Jabra Plantronics
Polycom Grandstream Yealink Zotac Alecoair Finder Eaton APC Mustek Poco Blackview Ulefone Doogee Oukitel Allview
TCL Hisense Vortex Telefunken Thomson Toshiba Fujitsu Gigaset Kodak Nikon Fujifilm DJI GoPro Garmin Amazfit
Fitbit Polar Suunto Haylou QCY Soundcore Skullcandy Audio-Technica AKG Beyerdynamic Shure Rode Fifine Maono
Behringer Yamaha Denon Sonos Akai Blaupunkt Grundig Sharp Hyundai Vivitek Optoma NEC Koorui Uniview Mediatech
Hoco Remax Tellur Spacer Cooler-Master NZXT be-quiet Arctic Noctua Thermaltake Deepcool Lian-Li Fractal
Kingstar Patriot Lexar PNY Teamgroup G.Skill WD Wacom Xtrfy Glorious Endgame Roccat Turtle-Beach Cougar
Hyte Konig Lamax Niceboy Evolveo Vention Orico Ewent Gembird Manhattan Equip Lindy Targus Moki Smartwares
Ring Arlo Nest Bosch Siemens Netatmo Fibaro Somfy Eufy Roborock Dreame Ecovacs iRobot Tefal Rowenta"""
BRANDS = {fold(b): b for b in BRAND_LIST.split()}
BRANDS.update({"western digital": "WD", "harman kardon": "Harman Kardon", "ultimate ears": "Ultimate Ears",
               "cooler master": "Cooler Master", "be quiet": "be quiet!", "turtle beach": "Turtle Beach",
               "lian li": "Lian Li", "hewlett packard": "HP"})


def _word_at(text: str, word: str):
    return re.search(rf"(^|[^a-z0-9]){re.escape(word)}([^a-z0-9]|$)", text)


def brand_of(name: str, feed_brand: str = "") -> str:
    nm, fb = fold(name), re.sub(r"\s+", " ", fold(feed_brand)).strip()
    best = None
    for key, disp in BRANDS.items():
        m = _word_at(nm, key)
        if m and (best is None or m.start() < best[0]):
            best = (m.start(), disp)
    if best and best[0] <= 80:
        return best[1]
    if fb and _word_at(nm, fb):
        raw = re.sub(r"\s+", " ", str(feed_brand)).strip()
        return BRANDS.get(fb) or (raw.title() if raw.isupper() and len(raw) > 3 else raw)
    return ""


EAN_RE = re.compile(r"\s*(?:/\s*)?(?<![\w-])\d{8,14}(?![\w-])")
SPEC_CUT_RE = re.compile(
    r"(?i)[\s,(:]*(?:\b(?:intel|amd|procesor\w*|processor|core\s?i[3579]|core\s?ultra|ryzen|xeon|celeron|pentium|athlon|"
    r"apple\s+m\d|snapdragon|exynos|helio|dimensity|mediatek|unisoc)\b|\d+(?:[.,]\d+)?\s?ghz|\b(?:ram|hdd|ssd|cpu)\s*:|"
    r"(?<![\w.,])\d{1,4}\s?(?:gb|tb)\b|\bdisplay\b|\bvideo\s*:|(?<![\w.,])\d{1,2}(?:[.,]\d)?\s?(?:\"|″|''|inch\b))")
SHORT_TITLE_CATS = ("laptops", "desktops", "tablets", "phones")


def clean_name(name: str) -> str:
    """Shop noise out: a "duplicat-" prefix, barcodes, a trailing "Sh" (the refurbished tag shows it)."""
    s = re.sub(r"(?i)^\s*duplicat\s*-\s*", "", str(name or ""))
    s = EAN_RE.sub("", s)
    s = re.sub(r"(?i)[\s,]+sh\s*$", "", s)
    return re.sub(r"\s+", " ", s).strip(" ,/|-")


def short_title(display: str, cat: str) -> str:
    """For devices the specs go on their own line, so the title is what comes before them:
    "Laptop Dell, Vostro 3400, Intel Core i5…" → "Laptop Dell Vostro 3400". "" when it can't be shorter."""
    if cat not in SHORT_TITLE_CATS:
        return ""
    m = SPEC_CUT_RE.search(display)
    if not m or m.start() < 6:
        return ""
    t = re.sub(r"\s*,\s*", " ", display[:m.start()]).strip(" ,;:-/(")
    return t if 6 <= len(t) < len(display) - 8 else ""


# Product types inside a category, from the first words of the name: "Căști" vs "Boxe" in Audio.
TYPES = {
    "audio": [("headphones", ["casti", "casca", "headphone", "headset", "earbuds", "earphone", "handsfree", "airpods"]),
              ("speakers", ["boxa", "boxe", "speaker", "soundbar", "sistem audio", "difuzor"]),
              ("microphones", ["microfon", "statie"])],
    "peripherals": [("mousepads", ["mouse pad", "mousepad", "mouse mat", "mouse-pad", "covor mouse"]),
                    ("keyboards", ["tastatura", "keyboard", "kit tastatura"]), ("mice", ["mouse", "mouse-ul"]),
                    ("printers", ["imprimanta", "multifunctional", "printer", "scanner", "plotter"]),
                    ("ink", ["toner", "cartus", "cerneala", "unitate cilindru", "tus", "tus imprimanta", "hartie", "paper", "rola"]),
                    ("storage", ["ssd", "hdd", "hard disk", "memorie", "stick", "card de memorie", "card microsd",
                                 "flash drive", "unitate ssd"]),
                    ("network", ["router", "mesh", "extender", "repetor", "access point", "switch", "placa de retea",
                                 "adaptor wireless", "acces point", "antena wireless", "nanostation", "nanobeam", "wi-fi", "wifi"]),
                    ("webcams", ["webcam", "camera web"]), ("gaming", ["gamepad", "controller", "joystick", "volan"]),
                    ("accessories", ["stand", "stativ", "suport", "brat", "psu", "sursa", "telecomanda", "piedestal",
                                     "lampa", "memorie ram", "memory", "dram", "sodimm", "udimm", "docking", "hub usb"])],
    "smart-home": [("cameras", ["camera", "sonerie", "videointerfon", "interfon", "doorbell", "monitor", "incuietoare",
                                "yala"]),
                   ("plugs", ["priza", "prelungitor"]),
                   ("switches", ["releu", "intrerupator", "comutator", "dimmer", "switch", "modul", "siguranta", "rulou",
                                  "roller", "kit de automatizare", "motor"]),
                   ("sensors", ["senzor", "sensor", "detector", "termometru", "higrometru", "humidity", "temperatura"]),
                   ("lighting", ["bec", "becuri", "banda led", "plafoniera", "lampa", "iluminat", "lumina", "led strip", "veioza",
                                 "aplica", "spot"]),
                   ("hubs", ["hub", "gateway", "panou", "display", "bridge", "telecomanda", "amplificator semnal"]),
                   ("vacuums", ["aspirator"]), ("thermostats", ["termostat", "cap termostatic"])],
    "monitors-tv": [("projectors", ["videoproiector", "proiector"]), ("tvs", ["televizor", "smart tv", "led tv", "tv"]),
                    ("monitors", ["monitor"])],
    "desktops": [("aio", ["all in one", "all-in-one", "aio", "imac", "eliteone"]),
                 ("mini", ["mini pc", "mac mini", "tiny", "micro", "nuc", "sff", "usff"])],
    "phones": [("watches", ["smartwatch", "ceas", "bratara"]),
               ("smartphones", ["telefon", "smartphone", "iphone", "galaxy", "redmi", "pixel"])],
}
DEFAULT_TYPE = {"desktops": "towers", "monitors-tv": "monitors"}
TYPE_CHARS = 70          # earliest word wins, so a late "router" only counts when nothing came before


TYPE_OVERRIDE = {"peripherals": ("ink", re.compile(r"(^|[^a-z])(hartie|paper|rola)([^a-z]|$)"))}   # "Canon Plotter … Paper"


def product_type(name: str, cat: str) -> str:
    """The earliest type word in the name wins; a longer word wins a tie ("mouse pad" over "mouse")."""
    nm = fold(name)
    if cat in TYPE_OVERRIDE and TYPE_OVERRIDE[cat][1].search(nm):
        return TYPE_OVERRIDE[cat][0]
    best = None
    for ty, words in TYPES.get(cat, []):
        for w in words:
            m = _word_at(nm, w) if len(w) <= 4 else re.search(rf"(^|[^a-z]){re.escape(w)}", nm)
            if m and m.start() <= TYPE_CHARS:
                k = (m.start(), -len(w))
                if best is None or k < best[0]:
                    best = (k, ty)
    if best:
        return best[1]
    if cat == "desktops" and re.search(r"\b(sff|usff|mini|micro|tiny)\b", nm):
        return "mini"
    return DEFAULT_TYPE.get(cat, "")


_RES = [(r"5120\s*x\s*1440|dqhd", "DQHD"), (r"3440\s*x\s*1440|uwqhd", "UWQHD"),
        (r"3840\s*x\s*2160|\b4k\b|\buhd\b|2160p|ultra hd", "4K"), (r"2560\s*x\s*1440|\bw?qhd\b|1440p|\b2k\b", "QHD"),
        (r"1920\s*x\s*1200|wuxga", "WUXGA"), (r"1920\s*x\s*1080|full\s?hd|\bfhd\b|1080p", "FHD"),
        (r"1366\s*x\s*768|1280\s*x\s*720|\bhd ready\b", "HD")]
_GPU_RE = re.compile(r"(?i)\b(?:(?:geforce|nvidia)\s+)?(rtx|gtx)\s?(\d{3,4})(\s?ti)?\b|\bradeon\s+(rx\s?\d{3,4})|\b(quadro\s+\w+)|\b(mx\s?\d{3})\b|\barc\s+(a\d{3})")
WIRELESS_RE = re.compile(r"wireless|bluetooth|(^|[^a-z])bt([^a-z]|$)|fara fir|(^|[^a-z])tws([^a-z]|$)|2[.,]4\s?ghz|lightspeed")
ANC_RE = re.compile(r"(^|[^a-z])anc([^a-z]|$)|noise cancel|anulare (activa )?a zgomot")


def extra_specs(name: str, cat: str, ty: str) -> dict:
    """Specs shoppers filter by, beyond CPU/RAM/storage: monitors (resolution, Hz), graphics
    cards (laptops, desktops), wireless and noise cancelling (audio, mice, keyboards)."""
    nm, out = fold(name), {}
    if cat == "monitors-tv":
        res = next((label for rx, label in _RES if re.search(rx, nm)), "")
        if res:
            out["res"] = res
        hz = [int(h) for h in re.findall(r"(?<!\d)(\d{2,3})\s?hz\b", nm) if 50 <= int(h) <= 540]
        if hz:
            out["hz"] = max(hz)
    if cat in ("laptops", "desktops"):
        m = _GPU_RE.search(name)
        if m:
            if m.group(1):
                out["g"] = f"{m.group(1).upper()} {m.group(2)}{' Ti' if m.group(3) else ''}"
            else:
                out["g"] = next(g for g in m.groups()[3:] if g).upper().replace("QUADRO", "Quadro")
    if (cat == "audio" and ty in ("headphones", "speakers", "microphones")) or (cat == "peripherals" and ty in ("mice", "keyboards", "gaming")):
        if WIRELESS_RE.search(nm):
            out["wl"] = 1
        if ty == "headphones" and ANC_RE.search(nm):
            out["anc"] = 1
    return out


def to_bool(value) -> bool:
    if value is None:
        return True
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value > 0
    s = fold(value).strip()
    if s in ("0", "false", "nu", "no", "n"):
        return False
    return not any(x in s for x in ("out of stock", "outofstock", "stoc epuizat", "indisponibil",
                                    "nu este in stoc", "epuizat"))


SKIPPED: dict[str, int] = {}     # rows dropped for price reasons, reported in meta.json
REJECTED: dict[str, dict] = {}   # shop → why rows were not tech products (counts only), for dry runs
REJECTED_SAMPLES: dict[str, dict] = {}   # shop → reason → a few public product names, printed by dry runs only


def reject_reason(name: str, first: str | None) -> str:
    """Why a priced row is not in the app: the exclusion word, no category, or the device check."""
    nm = fold(name)
    word = next((x for x in EXCLUDE if x in nm), None)
    if word:
        return f"excluded '{word.strip()}'"
    return "no tech category" if not first else f"not a real {first} (accessory, price or proof)"


def normalize(raw: dict, store: str) -> dict | None:
    """One raw feed row → our product, or None if it isn't a usable tech product."""
    if not isinstance(raw, dict):
        return None
    name = str(pick(raw, "name") or "").strip()
    url = str(pick(raw, "url") or "").strip()
    if "_price" in raw:                       # curated picks: a price typed in by hand
        price, old, why = parse_price(raw["_price"]), None, ""
    else:
        price, old, why = ps_prices(raw, store)
    if why:
        SKIPPED[why] = SKIPPED.get(why, 0) + 1
    if not name or not url or not price:
        return None
    category = pick(raw, "category")
    if isinstance(category, list):
        category = " / ".join(map(str, category))
    hint = raw.get("_cat")
    first = None if hint in CATEGORIES else categorize(str(category or ""), name)
    cat = hint if hint in CATEGORIES else refine_category(name, first, price)
    if not cat:
        why = reject_reason(name, first)
        REJECTED.setdefault(store, {})[why] = REJECTED.get(store, {}).get(why, 0) + 1
        seen = REJECTED_SAMPLES.setdefault(store, {}).setdefault(why, [])
        if len(seen) < 4 and random.random() < 0.3:
            seen.append(name[:90])
        return None
    ean = clean_ean(pick(raw, "ean"))
    mpn = str(pick(raw, "mpn") or "").strip() or None
    image = str(pick(raw, "image") or "").strip()
    if isinstance(pick(raw, "image"), list):
        image = str(pick(raw, "image")[0])
    brand = str(pick(raw, "brand") or "").strip()
    aff = str(pick(raw, "affiliate") or "").strip()
    if aff.startswith("//"):
        aff = "https:" + aff                  # the feed gives protocol-relative tracked links
    return {
        "id": stable_id(store, ean, mpn, url, name),
        "store": store,
        "name": re.sub(r"\s+", " ", name)[:400],     # specs often come late; the app shows ≤160
        "brand": brand[:40],
        "cat": cat,
        "sc": str(category or "")[:80],          # the shop's category: lets stored products be re-sorted by new rules
        "price": price,
        "old": old,
        "img": ("https://" + image[7:]) if image.startswith("http://") else image if image.startswith("https://") else "",
        "ean": ean,
        "mpn": mpn,
        "stock": to_bool(pick(raw, "stock")),
        "url": url,
        "aff": aff if aff.startswith("https://") and is_tracked(aff) else "",
        "rf": bool(REFURB_RE.search(fold(name))),
    }


# ── price history and verdicts ───────────────────────────────────────────────

def update_history(history: dict, products: list, today: str) -> dict:
    """Add today's price (one point per day, the latest wins) and trim old points."""
    cutoff = (date.fromisoformat(today) - timedelta(days=HISTORY_DAYS)).isoformat()
    for p in products:
        points = [pt for pt in history.get(p["id"], []) if pt[0] != today]
        points.append([today, p["price"]])
        history[p["id"]] = points
    for pid in list(history):
        history[pid] = [pt for pt in history[pid] if pt[0] >= cutoff]
        if not history[pid]:
            del history[pid]
    return history


def verdict(points: list, price: float, old: float | None, today: str) -> tuple[str, int]:
    """Plain-word verdict from OUR OWN price history, and the measured discount in %.

    new    fewer than MIN_HISTORY_DAYS since we first saw it
    low90  today's price is the lowest of the last 90 days, and below the usual price
    good   at least 5 % under its 30-day median
    unconf the shop shows an old price we never saw it sell at
    normal anything else
    """
    t = date.fromisoformat(today)
    past = [(date.fromisoformat(d), v) for d, v in points if d < today]
    if not past or (t - min(d for d, _ in past)).days < MIN_HISTORY_DAYS:
        return "new", 0
    last30 = [v for d, v in past if (t - d).days <= 30] or [past[-1][1]]
    last90 = [v for d, v in past if (t - d).days <= 90]
    median30 = statistics.median(last30)
    discount = max(0, round((median30 - price) / median30 * 100)) if median30 else 0
    if last90 and price <= min(last90) and price < median30 * 0.99:
        return "low90", discount
    if price <= median30 * GOOD_PRICE:
        return "good", discount
    if old and not any(v >= old * 0.98 for _, v in past):
        return "unconf", 0
    return "normal", discount


def measured_drop(points: list, price: float, today: str) -> int:
    """% under the highest price WE saw in the last 30 days (before today). Our own
    observation, so it is honest from day 2, unlike the shop's crossed-out price."""
    t = date.fromisoformat(today)
    past = [v for d, v in points if d < today and (t - date.fromisoformat(d)).days <= 30]
    if not past or max(past) <= price:
        return 0
    return round((max(past) - price) / max(past) * 100)


# ── matching, changes, promos ────────────────────────────────────────────────

def match_groups(products: list) -> dict:
    """id → group key, only for exact matches (EAN, or brand + part number)
    seen at two or more different stores."""
    buckets: dict[str, set] = {}
    for p in products:
        keys = []
        if p.get("ean"):
            keys.append(f"e{p['ean']}")
        # the brand the name says, not the shop's field (PCMadd says "DELL" for everything)
        brand = brand_of(p["name"], p.get("brand", "")) if p.get("name") else p.get("brand", "")
        if p.get("mpn") and brand:
            keys.append(f"m{fold(brand)}:{re.sub(r'[^a-z0-9]', '', fold(p['mpn']))}")
        for k in keys:
            buckets.setdefault(k, set()).add(p["id"])
    by_id = {p["id"]: p for p in products}
    groups = {}
    for key, ids in buckets.items():
        if len({by_id[i]["store"] for i in ids}) < 2:
            continue
        gid = hashlib.sha1(key.encode()).hexdigest()[:8]
        for i in ids:
            groups.setdefault(i, gid)
    return groups


def diff_runs(prev: dict, cur: dict, at: str) -> dict:
    """Changelog entry between two indexes keyed by id."""
    entry = {"at": at, "new": [], "drop": [], "back": [], "gone": []}
    for pid, p in cur.items():
        q = prev.get(pid)
        if q is None:
            entry["new"].append(pid)
            continue
        if p["p"] <= q["p"] * 0.99:
            entry["drop"].append({"id": pid, "from": q["p"], "to": p["p"]})
        if p.get("st", 1) and not q.get("st", 1):
            entry["back"].append(pid)
    for pid, q in prev.items():
        if pid not in cur:
            entry["gone"].append({"id": pid, "n": q["n"], "s": q["s"]})
    for k in ("new", "drop", "back", "gone"):
        entry[k] = entry[k][:200]
    return entry


def safe_url(value) -> str:
    """Only http(s) links reach the page: no javascript: or data: URLs from a feed."""
    url = str(value or "").strip()
    return url if re.match(r"^https?://[^\s\"'<>]+$", url) else ""


def normalize_campaigns(rows: list, today: str, advertisers: dict | None = None,
                        keep_ids: set | None = None) -> list:
    """Current campaigns. With keep_ids, only those of the shops the app covers."""
    advertisers = advertisers or {}
    out = []
    for r in rows or []:
        if not isinstance(r, dict):
            continue
        end = str(r.get("endDate") or r.get("end_date") or r.get("end") or "")[:10]
        if end and end < today:
            continue
        adv_id = str(r.get("advertiser_id", ""))
        if keep_ids is not None and adv_id and adv_id not in keep_ids:
            continue
        adv = (advertisers.get(adv_id, {}).get("name") if adv_id else None) or r.get("advertisers") \
            or r.get("advertiser_name") or r.get("advertiser") or ""
        if isinstance(adv, list):
            adv = ", ".join(str(a.get("name", a)) if isinstance(a, dict) else str(a) for a in adv)
        elif isinstance(adv, dict):
            adv = adv.get("name", "")
        out.append({
            "name": str(r.get("name") or r.get("title") or "")[:140],
            "store": str(adv)[:60],
            "start": str(r.get("startDate") or r.get("start_date") or r.get("start") or "")[:10],
            "end": end,
            "code": str(r.get("voucher") or r.get("code") or r.get("voucher_code") or "")[:40],
            "url": safe_url(r.get("url") or r.get("link")),
        })
    return [c for c in out if c["name"]]


# ── owner report (encrypted) ─────────────────────────────────────────────────

def owner_report(commissions: list, link_stats: dict, run: dict) -> dict:
    """Totals only. Order ids, products bought and anything about shoppers are
    dropped here, before anything is written or encrypted."""
    def num(r, keys):
        for k in keys:
            v = parse_price(r.get(k))
            if v:
                return v
        return 0.0

    by_status: dict[str, float] = {}
    by_month: dict[str, dict] = {}
    by_store: dict[str, float] = {}
    for r in commissions or []:
        if not isinstance(r, dict):
            continue
        amount = num(r, ["commission", "commission_value", "amount", "value"])
        status = fold(r.get("status") or r.get("commission_status") or "unknown")
        status = ("approved" if "approv" in status or "aprob" in status else
                  "paid" if "paid" in status or "plat" in status else
                  "rejected" if "reject" in status or "respins" in status or "cancel" in status else
                  "pending")
        month = str(r.get("date") or r.get("created") or r.get("order_date") or "")[:7] or "unknown"
        store = str(r.get("advertiser_name") or r.get("advertiser") or "?")[:60]
        by_status[status] = round(by_status.get(status, 0) + amount, 2)
        m = by_month.setdefault(month, {})
        m[status] = round(m.get(status, 0) + amount, 2)
        m["count"] = m.get("count", 0) + 1
        by_store[store] = round(by_store.get(store, 0) + amount, 2)
    return {
        "generated": run["at"],
        "commissions": {"by_status": by_status, "by_month": dict(sorted(by_month.items())),
                        "by_store": dict(sorted(by_store.items(), key=lambda kv: -kv[1])),
                        "count": len(commissions or [])},
        "links": link_stats,
        "run": run,
    }


def encrypt(obj: dict, passphrase: str, iterations: int = 600_000) -> dict:
    """AES-256-GCM with a PBKDF2-SHA256 key; the app decrypts it with WebCrypto."""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM  # CI: requirements.txt

    salt, iv = os.urandom(16), os.urandom(12)
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), salt, iterations, 32)
    ct = AESGCM(key).encrypt(iv, json.dumps(obj, ensure_ascii=False).encode(), None)
    b64 = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return {"v": 1, "kdf": "PBKDF2-SHA256", "it": iterations, "salt": b64(salt), "iv": b64(iv), "ct": b64(ct)}


def decrypt(blob: dict, passphrase: str) -> dict:
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM

    d = base64.b64decode
    key = hashlib.pbkdf2_hmac("sha256", passphrase.encode(), d(blob["salt"]), blob["it"], 32)
    return json.loads(AESGCM(key).decrypt(d(blob["iv"]), d(blob["ct"]), None))


# ── output ───────────────────────────────────────────────────────────────────

def write_json(path: Path, obj) -> None:
    """Atomic write, so a half-written file is never served."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, separators=(",", ":")))
    os.replace(tmp, path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return default


def rank_key(p: dict):
    order = {"low90": 0, "good": 1, "new": 3, "normal": 3, "unconf": 4}
    return (0 if p.get("pk") else 1, order.get(p["v"], 3), 0 if p["st"] else 1,
            0 if p["i"] else 1, -p["d"])


def rss(cat: str, items: list, at: str) -> str:
    rows = []
    for p in items[:50]:
        link = f"{APP_URL}#p={p['id']}"
        rows.append(f"<item><title>{escape(p['n'])} – {p['p']:.0f} lei ({escape(p['s'])})</title>"
                    f"<link>{escape(link)}</link><guid isPermaLink=\"false\">{p['id']}-{p['p']:.0f}</guid>"
                    f"<description>{escape('-' + str(p['d']) + '% vs the usual price' if p['d'] else 'Lowest price in 90 days')}</description></item>")
    return ("<?xml version=\"1.0\" encoding=\"UTF-8\"?><rss version=\"2.0\"><channel>"
            f"<title>TechPicks Oferte – {cat}</title><link>{APP_URL}</link>"
            f"<description>Real price drops, measured by TechPicks</description><lastBuildDate>{at}</lastBuildDate>"
            + "".join(rows) + "</channel></rss>")


# ── fetching ─────────────────────────────────────────────────────────────────

class Stop(Exception):
    """The API asked us to back off (403/429/503): stop all requests this run."""


def polite_sleep():
    time.sleep(random.uniform(*GAP))


def page_budget(cursor: dict, shops: list, budget: int) -> dict:
    """Pages per shop this run: the budget shared by each shop's size (its total pages,
    remembered in the cursor), at least 3 and at most PAGES_PER_RUN, so every shop
    finishes a full cycle in about the same number of runs."""
    sizes = {s: max(1, int(cursor.get(f"{s}:total", 20))) for s in shops}
    total = sum(sizes.values()) or 1
    return {s: max(3, min(PAGES_PER_RUN, round(budget * sizes[s] / total))) for s in shops}


def crawl_in_turns(guarded, client, cursor: dict, shops: list, pages: dict, advertisers: dict,
                   stores: dict, today) -> None:
    """Read the shops' feeds in turns, one page each, starting with a different shop every run.
    A 429 or 403 stops the whole crawl, so reading one shop after another starved the shops
    at the end of the list (Vexio: 8 of 444 pages after a day, live data 2026-12-26)."""
    if not shops:
        return
    start = int(cursor.get("_turn", 0)) % len(shops)
    order = shops[start:] + shops[:start]
    cursor["_turn"] = (start + 1) % len(shops)
    left = {s: pages[s] for s in order}
    rows: dict = {s: [] for s in order}
    try:
        while any(left.values()):
            for adv_id in order:
                if not left[adv_id]:
                    continue
                left[adv_id] -= 1
                page = int(cursor.get(adv_id, 1))
                payload = guarded(client.get_products, adv_id, page)
                if payload is None:          # HTTP 400: this shop has no feed; skip it for a week
                    cursor[f"{adv_id}:nofeed"] = today.isoformat()
                    left[adv_id] = 0
                    continue
                from oferte_probe import find_list  # same list-finding logic as the probe
                batch = find_list(payload)
                rows[adv_id].extend(batch)
                total = int(payload.get("total_pages") or 1) if isinstance(payload, dict) else 1
                cursor[f"{adv_id}:total"] = total
                cursor[adv_id] = page + 1 if page < total else 1
                if not batch or cursor[adv_id] == 1:   # wrapped: a full cycle is done
                    left[adv_id] = 0
    finally:
        for adv_id, got in rows.items():
            if got:
                stores[advertisers[adv_id].get("name") or adv_id] = got


def fetch_live(client, cursor: dict) -> tuple[dict, list, list, list, dict]:
    """→ ({store: [raw rows]}, campaigns, commissions, notes, advertisers).

    The small calls first (advertisers, campaigns, commissions), then a rolling crawl
    of the product feeds: each shop continues where the last run stopped (`cursor`,
    updated in place) and wraps around. On HTTP 429 we wait for Retry-After (up to
    MAX_WAITS times), then stop; on 403/503 we stop at once. Shops are read in turns (crawl_in_turns).
    """

    from oferte_probe import find_list  # same list-finding logic as the probe

    notes, stores = [], {}
    state = {"waits": 0, "requests": 0}

    def guarded(fn, *args):
        while True:
            polite_sleep()
            state["requests"] += 1
            try:
                return fn(*args)
            except urllib.error.HTTPError as e:
                if e.code == 429 and state["waits"] < MAX_WAITS:
                    wait = int(e.headers.get("Retry-After") or 60) if str(e.headers.get("Retry-After") or "60").isdigit() else 60
                    if wait <= MAX_RETRY_AFTER:
                        state["waits"] += 1
                        notes.append(f"HTTP 429 after {state['requests']} requests: waited {wait}s")
                        time.sleep(wait)
                        continue
                if e.code in STOP_CODES:
                    raise Stop(f"HTTP {e.code} after {state['requests']} requests") from e
                return None

    advertisers, campaigns, commissions = {}, [], []
    try:
        raw_adv = guarded(client.get_advertisers) or {}
        if isinstance(raw_adv, list):
            raw_adv = {str(a.get("id", i)): a for i, a in enumerate(raw_adv)}
        advertisers = {str(k): v for k, v in raw_adv.items() if isinstance(v, dict)}
        campaigns = find_list(guarded(client.get_campaigns, 1) or {})
        today = date.today()
        for page in range(1, 6):
            payload = guarded(client.get_commissions, (today - timedelta(days=365)).isoformat(),
                              today.isoformat(), page)
            batch = find_list(payload) if payload is not None else []
            commissions.extend(batch)
            if not batch or (isinstance(payload, dict) and page >= int(payload.get("total_pages") or 1)):
                break

        shops = [k for k, v in advertisers.items()
                 if v.get("category") in FEED_ADVERTISER_CATEGORIES and not cursor.get(f"{k}:nofeed")]
        pages = page_budget(cursor, shops, max(0, REQUESTS_PER_RUN - state["requests"]))
        crawl_in_turns(guarded, client, cursor, shops, pages, advertisers, stores, today)
    except Stop as e:
        notes.append(f"stopped early: {e}")
    # forget "no feed" marks after a week, in case the shop adds one
    week_ago = (date.today() - timedelta(days=7)).isoformat()
    for k in [k for k, v in cursor.items() if k.endswith(":nofeed") and str(v) < week_ago]:
        del cursor[k]
    notes.append(f"{state['requests']} requests")
    return stores, campaigns, commissions, notes, advertisers


def make_links(client, products: list, cache: dict, stats: dict) -> None:
    """Give every product a tracked link: the feed's own, the cache, or a new one."""
    made = 0
    for p in products:
        url = p["url"]
        if p.get("aff"):
            p["link"] = p["aff"]
            stats["tracked"] += 1
            continue
        if is_tracked(url):
            p["link"] = url
            stats["tracked"] += 1
            continue
        if url in cache:
            p["link"] = cache[url]
            stats["tracked"] += 1
            continue
        if client is not None and made < MAX_NEW_LINKS:
            try:
                polite_sleep()
                link = client.create_link(url, name=f"oferte-{p['id']}")
                final = link.get("final_url") or link.get("ps_url")
                made += 1
                if final:
                    cache[url] = final
                    p["link"] = final
                    stats["tracked"] += 1
                    stats["created"] += 1
                    continue
            except urllib.error.HTTPError as e:
                if e.code in STOP_CODES:
                    client = None
                stats["failed"] += 1
            except Exception:  # noqa: BLE001
                stats["failed"] += 1
        p["link"] = url            # still works for the shopper, just untracked
        stats["untracked"] += 1


# ── owner actions (run from the workflow's inputs) ───────────────────────────

def approved_url(url: str) -> bool:
    p = urlparse(url or "")
    host = p.netloc.lower().split(":")[0]
    return p.scheme == "https" and any(host == d or host.endswith("." + d) for d in APPROVED_DOMAINS)


def made_link_id(url: str) -> str:
    return "m" + base64.b32encode(hashlib.sha1(url.encode()).digest()).decode().lower()[:9]


def make_owner_link(client, url: str, out: Path) -> str:
    """Owner's 'new URL → tracked short link'. Returns the short id."""
    try:
        live = {domain(a.get("url", "")) for a in (client.get_advertisers() or {}).values() if isinstance(a, dict)}
        if live - {""}:
            APPROVED_DOMAINS[:] = sorted(live - {""})
    except Exception:  # noqa: BLE001  (fall back to the built-in list)
        pass
    if not approved_url(url):
        raise SystemExit(f"Refused: only https links to {', '.join(APPROVED_DOMAINS)} are allowed.")
    link = client.create_link(url, name="oferte-owner")
    final = link.get("final_url") or link.get("ps_url")
    if not final:
        raise SystemExit("ProfitShare returned no tracked link for that URL.")
    made = read_json(out / "made.json", {})
    mid = made_link_id(url)
    made[mid] = {"url": url, "link": final, "at": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")}
    write_json(out / "made.json", made)
    return mid


def toggle_featured(pid: str, out: Path) -> bool:
    if not re.fullmatch(r"[a-z2-7]{10}", pid or ""):
        raise SystemExit("Not a product id.")
    featured = set(read_json(out / "featured.json", []))
    on = pid not in featured
    featured.symmetric_difference_update({pid})
    write_json(out / "featured.json", sorted(featured))
    return on


# ── main ─────────────────────────────────────────────────────────────────────

def shortcuts(client, cache: dict) -> list:
    """Tracked links to eMAG's categories (eMAG has no feed): from affiliate-config.json."""
    config = read_json(ROOT / "affiliate-config.json", {}).get("links", {})
    out = []
    for slug, (ro, en) in SHORTCUT_LABELS.items():
        dest = config.get(slug)
        if not dest:
            continue
        link = cache.get(dest)
        if not link and client is not None:
            try:
                polite_sleep()
                made = client.create_link(dest, name=f"oferte-{slug.lower()}")
                link = made.get("final_url") or made.get("ps_url")
                if link:
                    cache[dest] = link
            except Exception:  # noqa: BLE001
                link = None
        out.append({"store": "eMAG", "ro": ro, "en": en, "url": safe_url(link or dest), "tracked": bool(link)})
    return out


def domain(url: str) -> str:
    host = urlparse(url or "").netloc.lower().split(":")[0]
    return host[4:] if host.startswith("www.") else host


def build(stores: dict, campaigns: list, commissions: list, notes: list, out: Path,
          today: str, client=None, sample: bool = False, seed_history: dict | None = None,
          advertisers: dict | None = None, dry_run: bool = False) -> dict:
    at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    advertisers = advertisers or {}

    # product state: every tech product seen in the last EXPIRE_DAYS (the crawl rolls,
    # so most products are not re-read on every run)
    state = read_json(out / "products.json", {})
    prev_state = {k: dict(v) for k, v in state.items()}
    seen_now, store_counts = {}, []
    SKIPPED.clear()
    REJECTED.clear()
    REJECTED_SAMPLES.clear()
    for store, rows in stores.items():
        n = 0
        for raw in rows:
            q = normalize(raw, store)
            if q and q["id"] not in seen_now:
                q["seen"] = today
                seen_now[q["id"]] = q
                n += 1
        store_counts.append({"name": store, "rows": len(rows), "products": n})

    picks_cfg = read_json(PICKS, {})
    for pk in picks_cfg.get("picks", []):
        q = normalize({"name": pk.get("name"), "link": pk.get("url"), "_price": pk.get("price"),
                       "_cat": pk.get("cat", ""), "image": pk.get("image"),
                       "brand_name": pk.get("brand")}, pk.get("store", "?"))
        if q:
            q["seen"] = pk.get("checked") or today
            q["pick"] = {"ro": pk.get("reason", ""), "en": pk.get("reason_en", pk.get("reason", "")),
                         "checked": pk.get("checked", "")}
            seen_now[q["id"]] = q
    featured = set(picks_cfg.get("featured", [])) | set(read_json(out / "featured.json", []))
    made = read_json(out / "made.json", {})

    if not seen_now and not state:
        raise SystemExit("No products this run: keeping the previous data untouched.")

    state.update(seen_now)
    cutoff = (date.fromisoformat(today) - timedelta(days=EXPIRE_DAYS)).isoformat()
    state = {k: v for k, v in state.items() if v.get("seen", today) >= cutoff or v.get("pick")}
    for k in list(state):                     # stored products get the current category rules too
        v = state[k]
        if v.get("pick"):
            continue
        if "sc" in v:
            first = categorize(v["sc"], v["name"])
        else:   # stored before v3: no shop category; a name that only matched a retired keyword is re-read by name
            first = categorize("", v["name"]) or (None if RETIRED_RE.search(fold(v["name"])) else v.get("cat"))
        cat = refine_category(v["name"], first, v.get("price"))
        if cat:
            v["cat"] = cat
        else:
            del state[k]
    plist = list(state.values())

    cache = read_json(out / "linkcache.json", {})
    stats = {"tracked": 0, "untracked": 0, "created": 0, "failed": 0}
    make_links(client, plist, cache, stats)
    stats["skipped_price"] = dict(SKIPPED)

    history = {}
    for shard in (out / "history").glob("*.json"):
        history.update(read_json(shard, {}))
    for pid, pts in (seed_history or {}).items():
        history.setdefault(pid, pts)
    update_history(history, list(seen_now.values()), today)   # a point only when really seen
    history = {k: v for k, v in history.items() if k in state}

    groups = match_groups(plist)
    slim = []
    for q in plist:
        v, d = verdict(history.get(q["id"], []), q["price"], q["old"], today)
        first = min((pt[0] for pt in history.get(q["id"], [])), default=today)
        shown = display_name(clean_name(q["name"]))[:160]
        brand = brand_of(q["name"], q["brand"])
        ty = product_type(q["name"], q["cat"])
        e = {"id": q["id"], "n": shown, "b": brand, "c": q["cat"], "s": q["store"],
             "p": q["price"], "o": q["old"], "i": q["img"], "v": v, "d": d,
             "st": 1 if q["stock"] else 0, "fs": first, "sn": q.get("seen", today),
             "k": fold(f"{clean_name(q['name'])[:200]} {brand} {q['cat']} {q['store']}")}
        e["_full"] = q["name"]
        title = short_title(shown, q["cat"])
        if title:
            e["t"] = title
        if ty:
            e["ty"] = ty
        if q.get("rf"):
            e["rf"] = 1
        sp = specs(q["name"], q["cat"]) if q["cat"] in SPEC_CATS else {}
        if q["cat"] == "monitors-tv":
            sp = {k: v for k, v in sp.items() if k == "in"}
        sp.update(extra_specs(q["name"], q["cat"], ty))
        if sp:
            e["sp"] = sp
        dm = measured_drop(history.get(q["id"], []), q["price"], today)
        if dm:
            e["dm"] = dm
        if q["id"] in groups:
            e["g"] = groups[q["id"]]
        if q.get("pick"):
            e["pk"] = q["pick"]
        if q["id"] in featured:
            e["f"] = 1
        if not is_tracked(q["link"]):
            e["ut"] = 1
        slim.append(e)

    slim = merge_duplicates(slim)
    # cap each category, best first, so the phone never downloads the whole shop
    slim.sort(key=rank_key)
    kept, per_cat = [], {}
    for e in slim:
        if per_cat.get(e["c"], 0) < MAX_PER_CATEGORY or e.get("pk") or e.get("f"):
            kept.append(e)
            per_cat[e["c"]] = per_cat.get(e["c"], 0) + 1
    kept_ids = {e["id"] for e in kept}
    buyable = kept_ids | {v[0] for e in kept for v in e.get("vr", [])}

    # changelog over the whole state, so falling out of the per-category cap is not "gone"
    def brief(d):
        return {k: {"p": v["price"], "st": 1 if v.get("stock", True) else 0, "n": v["name"], "s": v["store"]}
                for k, v in d.items()}
    changes = read_json(out / "changes.json", [])
    if prev_state:
        entry = diff_runs(brief(prev_state), brief(state), at)
        entry["drop"] = [x for x in entry["drop"] if x["id"] in seen_now]
        changes = ([entry] + changes)[:CHANGE_RUNS_KEPT]

    keep_adv = {k for k, v in advertisers.items() if v.get("category") in FEED_ADVERTISER_CATEGORIES}
    keep_adv |= {k for k, v in advertisers.items() if domain(v.get("url", "")) == "emag.ro"}
    promos = {"campaigns": normalize_campaigns(campaigns, today, advertisers, keep_adv if advertisers else None),
              "shortcuts": shortcuts(client, cache)}
    approved = sorted({domain(v.get("url", "")) for v in advertisers.values() if v.get("url")}) or APPROVED_DOMAINS
    meta = {"updated": at, "today": today, "sample": sample, "stores": store_counts,
            "counts": per_cat, "notes": notes, "partial": any("stopped" in n for n in notes),
            "links": stats, "approved": approved, "products_total": len(state),
            "rejected": {k: dict(sorted(v.items(), key=lambda x: -x[1])[:6]) for k, v in REJECTED.items()}}
    since = min((e["fs"] for e in kept), default=today)
    meta["since"] = since
    meta["verdicts_from"] = (date.fromisoformat(since) + timedelta(days=MIN_HISTORY_DAYS)).isoformat()
    meta["cats"] = {}
    for e in kept:
        if e["st"]:
            c = meta["cats"].setdefault(e["c"], {"n": 0, "min": e["p"]})
            c["n"] += 1
            c["min"] = min(c["min"], e["p"])

    if dry_run:
        for e in kept:                      # the shop's own public product URL, for spot checks
            e["_url"] = state[e["id"]]["url"]
        return {**meta, "_kept": kept}

    shards: dict[str, dict] = {}
    for pid, pts in history.items():
        shards.setdefault(pid[0], {})[pid] = pts
    for shard in (out / "history").glob("*.json"):
        if shard.stem not in shards:
            shard.unlink()
    for key, data in shards.items():
        write_json(out / "history" / f"{key}.json", data)

    write_json(out / "products.json", state)
    write_json(out / "index.json", {"updated": at, "items": kept})
    links = {q["id"]: q["link"] for q in plist if q["id"] in buyable}
    links.update({mid: m["link"] for mid, m in made.items()})
    write_json(out / "links.json", links)
    write_json(out / "changes.json", changes)
    write_json(out / "promos.json", promos)
    write_json(out / "linkcache.json", cache)
    write_json(out / "meta.json", meta)
    (out / "rss").mkdir(parents=True, exist_ok=True)
    for cat in CATEGORIES:
        deals = [e for e in kept if e["c"] == cat and e["v"] in ("good", "low90") and e["st"]]
        (out / "rss" / f"{cat}.xml").write_text(rss(cat, deals, at))

    passphrase = os.environ.get("OWNER_PASSPHRASE", "")
    if passphrase:
        report = owner_report(commissions, stats, {"at": at, "stores": store_counts, "notes": notes,
                                                   "products": len(kept), "total": len(state)})
        report["made"] = made
        report["featured"] = sorted(featured)
        try:
            write_json(out / "owner.enc", encrypt(report, passphrase))
        except ImportError:
            print("WARNING: 'cryptography' not installed: owner.enc not written.")
    return meta


def print_dry_run(meta: dict) -> None:
    """Public, non-sensitive sanity table: shop counts and a price sample per category."""
    print(f"stores: {json.dumps(meta['stores'], ensure_ascii=False)}")
    print(f"per category: {meta['counts']} | total products {meta['products_total']}")
    print(f"links: {meta['links']} | notes: {meta['notes']}")
    for store, why in meta.get("rejected", {}).items():
        print(f"not shown, {store}: {why}")
        for reason, names in REJECTED_SAMPLES.get(store, {}).items():
            for nm in names:
                print(f"    e.g. {reason}: {nm}")
    by_cat: dict[str, list] = {}
    for e in meta["_kept"]:
        by_cat.setdefault(e["c"], []).append(e)
    for cat, items in by_cat.items():
        print(f"\n[{cat}]")
        for e in items[:6]:
            old = f" (was {e['o']:.2f})" if e["o"] else ""
            print(f"  {e['p']:>9.2f} lei{old:<18} {e['s'][:14]:<14} {'R ' if e.get('rf') else '  '}{e['n'][:70]}")
            print(f"            {e.get('_url', '')}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--fixture", help="offline sample feed (tests/fixtures/feed_sample.json)")
    ap.add_argument("--today", default=date.today().isoformat(), help="YYYY-MM-DD, for tests")
    ap.add_argument("--make-link", help="owner: a shop URL to turn into a tracked /go/ short link")
    ap.add_argument("--feature", help="owner: a product id to pin to (or unpin from) the top of Deals")
    ap.add_argument("--dry-run", action="store_true", help="fetch and print a sanity table; write nothing")
    args = ap.parse_args()
    out = Path(args.out).resolve()

    if args.feature:
        print(f"Featured {'on' if toggle_featured(args.feature.strip(), out) else 'off'}: {args.feature}")

    if args.fixture:
        if out == DEFAULT_OUT.resolve():
            sys.exit("Sample data must never go to oferte/data/: pass --out _preview/oferte/data")
        fx = read_json(Path(args.fixture), {})
        meta = build(fx.get("stores", {}), fx.get("campaigns", []), fx.get("commissions", []),
                     ["sample data"], out, args.today, sample=True,
                     seed_history=fx.get("history", {}), advertisers=fx.get("advertisers", {}),
                     dry_run=args.dry_run)
    else:
        from profitshare import ProfitShare  # noqa: E402

        user, key = os.environ.get("PROFITSHARE_API_USER", ""), os.environ.get("PROFITSHARE_API_KEY", "")
        if not user or not key:
            sys.exit("PROFITSHARE_API_USER / PROFITSHARE_API_KEY are not set.")
        client = ProfitShare(user, key)
        if args.make_link:
            mid = make_owner_link(client, args.make_link.strip(), out)
            print(f"Short link made: ../go/?p={mid}")   # the id only: the target stays out of the log
        cursor = read_json(out / "cursor.json", {})
        stores, campaigns, commissions, notes, advertisers = fetch_live(client, cursor)
        meta = build(stores, campaigns, commissions, notes, out, args.today, client=client,
                     advertisers=advertisers, dry_run=args.dry_run)
        if not args.dry_run:
            write_json(out / "cursor.json", cursor)

    if args.dry_run:
        print_dry_run(meta)
        return
    # Counts only: logs are public. Never print links or the owner report.
    print(f"Oferte data → {out}: {sum(meta['counts'].values())} shown of {meta['products_total']} "
          f"{meta['counts']}, links {meta['links']}, notes {meta['notes']}")


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).parent))
    main()
