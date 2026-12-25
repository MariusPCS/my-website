#!/usr/bin/env python3
"""Regenerate tests/fixtures/feed_sample.json: an offline SAMPLE feed for the Oferte app.

Names are generic ("Sample …") on purpose: these prices are invented and must
never look like real offers. Fixed seed, so the file is reproducible.
"""
import json, random, sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
from oferte_feed import normalize  # noqa: E402

random.seed(7)
TODAY = date(2026, 12, 25)
SPECS = {
    "laptops": ("Laptopuri", ["Sample Laptop 14 Ryzen 5 16GB 512GB SSD", "Sample Laptop 15 Core i5 8GB 256GB SSD",
                              "Sample Laptop 16 Core i7 32GB 1TB SSD", "Sample Ultrabook 13 Core Ultra 7 16GB 1TB",
                              "Sample Laptop Gaming 15 RTX 16GB 512GB", "Sample Chromebook 14 8GB 128GB"], (1500, 7000)),
    "phones": ("Telefoane mobile", ["Sample Telefon A5 128GB 6GB RAM", "Sample Telefon A7 256GB 8GB RAM",
                                   "Sample Telefon Pro 256GB 12GB RAM", "Sample Telefon Lite 64GB 4GB RAM",
                                   "Sample Smartwatch Fit 2"], (500, 5000)),
    "tablets": ("Tablete", ["Sample Tableta 11 128GB Wi-Fi", "Sample Tableta 8 64GB LTE"], (600, 3000)),
    "audio": ("Căști și boxe", ["Sample Căști wireless ANC", "Sample Căști in-ear True Wireless",
                               "Sample Boxă portabilă 20W", "Sample Soundbar 2.1"], (150, 1800)),
    "monitors-tv": ("Monitoare", ["Sample Monitor 27 QHD 165Hz", "Sample Televizor 55 OLED 4K",
                                  "Sample Monitor 24 FHD IPS"], (600, 6000)),
    "desktops": ("Calculatoare", ["Sample Calculator Desktop SFF Core i5 16GB 512GB SSD Refurbished",
                                  "Sample Mini PC Ryzen 7 32GB 1TB"], (900, 4000)),
    "peripherals": ("Periferice", ["Sample Mouse wireless", "Sample Tastatură mecanică", "Sample Router Wi-Fi 6 mesh",
                                   "Sample SSD NVMe 1TB"], (80, 900)),
    "smart-home": ("Smart home", ["Sample Robot aspirator cu mop", "Sample Bec inteligent RGB (4 buc)",
                                  "Sample Cameră supraveghere Wi-Fi"], (90, 2200)),
}
STORES = ["PCMadd.com", "CITGrup.ro", "Dwyn.ro", "Vexio.ro"]
ADVERTISERS = {str(59438 + i): {"name": n, "category": "IT&C", "url": f"https://www.{n.lower()}"}
               for i, n in enumerate(STORES)}
ADVERTISERS["35"] = {"name": "eMAG.ro", "category": "Retail", "url": "https://www.emag.ro"}
ADVERTISERS["88736"] = {"name": "FashionDays.ro", "category": "Fashion", "url": "https://www.fashiondays.ro/"}
VAT = 1.21
stores = {s: [] for s in STORES}
history = {}
n = 0
for cat, (cat_name, names, (lo, hi)) in SPECS.items():
    for name in names:
        n += 1
        base = round(random.uniform(lo, hi), -1) - 0.01
        ean = f"594{n:010d}"
        for si, store in enumerate(random.sample(STORES, random.choice([1, 1, 2, 3]))):
            usual = round(base * random.uniform(0.97, 1.05), 2)
            scenario = random.choice(["good", "low90", "normal", "normal", "unconf", "new"])
            price = {"good": usual * 0.9, "low90": usual * 0.86, "normal": usual,
                     "unconf": usual, "new": usual}[scenario]
            old = {"unconf": usual * 1.35, "good": usual}.get(scenario)
            # the real API's shape (probe of 2026-12-25): price = without VAT, price_vat = with VAT,
            # price_discounted = sale price WITHOUT VAT or "", affiliate_link protocol-relative
            gross = round(old if old else price, 2)
            row = {"name": name, "link": f"https://example.invalid/{store.lower()}/p{n}",
                   "affiliate_link": f"//app.profitshare.ro/lps/sample{n}/50C/?redirect=https%3A%2F%2Fexample.invalid%2Fp{n}",
                   "price": round(gross / VAT, 2), "price_vat": gross,
                   "price_discounted": f"{price / VAT:.2f}" if old else "",
                   "category_name": cat_name, "brand_name": "Sample", "part_number": f"SMP-{n:04d}",
                   "image": "", "description": ""}
            stores[store].append(row)
            p = normalize(row, store)
            if scenario != "new":
                days = 60 if scenario != "low90" else 100
                history[p["id"]] = [[(TODAY - timedelta(days=d)).isoformat(),
                                     round(usual * random.uniform(0.97, 1.04), 2)] for d in range(days, 0, -3)]
                if scenario == "good":   # an older, deeper dip: good price, but not a 90-day low
                    history[p["id"]].insert(0, [(TODAY - timedelta(days=70)).isoformat(), round(usual * 0.82, 2)])
            else:
                history[p["id"]] = [[(TODAY - timedelta(days=2)).isoformat(), round(usual, 2)]]

# one row whose VAT ratio makes no sense: it must be skipped, not shown
stores["PCMadd.com"].append({"name": "Sample Monitor 22 inconsistent VAT", "link": "https://example.invalid/bad",
                             "price": 100.0, "price_vat": 234, "price_discounted": "", "category_name": "Monitoare",
                             "brand_name": "Sample", "part_number": "SMP-BAD"})

fixture = {
    "_comment": "SAMPLE DATA for local development and tests only. Invented prices; never publish.",
    "advertisers": ADVERTISERS,
    "stores": stores,
    "history": history,
    "campaigns": [
        {"name": "Sample: reduceri la laptopuri", "advertiser_id": 35, "startDate": "2026-12-20",
         "endDate": "2027-01-05", "url": "https://example.invalid/promo1"},
        {"name": "Sample: voucher 10% periferice", "advertiser_id": 59438, "startDate": "2026-12-01",
         "endDate": "2026-12-31", "voucher": "SAMPLE10", "url": "https://example.invalid/promo2"},
        {"name": "Sample: fashion campaign (not a tech shop)", "advertiser_id": 88736, "endDate": "2027-02-01",
         "url": "https://example.invalid/promo3"},
        {"name": "Sample: expired campaign", "advertiser_id": 35, "endDate": "2026-11-30"},
    ],
    "commissions": [
        {"date": "2026-12-03", "status": "approved", "commission": "42,50", "advertiser_name": "eMAG", "order_id": "X1"},
        {"date": "2026-12-11", "status": "pending", "commission": 18.2, "advertiser_name": "ForIT", "order_id": "X2"},
        {"date": "2026-11-21", "status": "paid", "commission": 77, "advertiser_name": "eMAG", "order_id": "X3"},
    ],
}
out = ROOT / "tests" / "fixtures" / "feed_sample.json"
out.write_text(json.dumps(fixture, ensure_ascii=False, indent=1))
print(f"wrote {out} ({sum(len(v) for v in stores.values())} rows)")
