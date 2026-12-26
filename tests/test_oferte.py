"""Unit tests for the Oferte data pipeline: python3 -m unittest discover tests"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import oferte_feed as f  # noqa: E402

try:
    import cryptography  # noqa: F401
    HAS_CRYPTO = True
except ImportError:
    HAS_CRYPTO = False


def hist(today, prices_by_days_ago):
    from datetime import date, timedelta
    t = date.fromisoformat(today)
    return [[(t - timedelta(days=d)).isoformat(), v] for d, v in sorted(prices_by_days_ago.items(), reverse=True)]


class Parsing(unittest.TestCase):
    def test_prices(self):
        for raw, want in [("1.299,99 lei", 1299.99), ("1299.99", 1299.99), (1299, 1299.0), ("1.299", 1299.0),
                          ("1,299.50", 1299.5), ("2.499 Lei", 2499.0), ("0", None), ("", None), (None, None),
                          (True, None), ("gratuit", None)]:
            self.assertEqual(f.parse_price(raw), want, raw)

    def test_fold(self):
        self.assertEqual(f.fold("Căști Șoc ÎNTÂI"), "casti soc intai")

    def test_categories(self):
        self.assertEqual(f.categorize("Telefoane mobile", "Telefon X 128GB"), "phones")
        self.assertEqual(f.categorize("", "Laptop Y 16GB"), "laptops")
        self.assertEqual(f.categorize("Căști", "Căști wireless"), "audio")
        self.assertIsNone(f.categorize("Accesorii telefoane", "Husă telefon X"))   # accessories excluded
        self.assertIsNone(f.categorize("Electrocasnice", "Frigider Z"))
        self.assertEqual(f.categorize("Tablete", "Tableta 11 128GB"), "tablets")
        # mistakes seen in the first live dry run
        self.assertIsNone(f.categorize("Laptop", "Tastatura Laptop Dell Inspiron 15"))
        self.assertIsNone(f.categorize("IT & Mobile", "Rucsac laptop HP Prelude 15.6'"))
        self.assertIsNone(f.categorize("Gadgeturi", "Pachet Secret Santa: Colegul care nu se desparte de telefon"))
        self.assertEqual(f.categorize("Desktop PC & Monitoare", "VIDEOPROIECTOR EPSON; model: EB-990U"), "monitors-tv")
        self.assertEqual(f.categorize("IT & Mobile", "WEBCAM CU MICROFON SANDBERG; Full HD"), "peripherals")
        self.assertEqual(f.categorize("Desktop PC & Monitoare", "HP EliteDesk 800 G4 Mini, Intel Core i5"), "desktops")
        self.assertEqual(f.categorize("IT & Mobile", "Laptop DELL, LATITUDE 5420, Intel Core i5"), "laptops")
        # second live dry run
        self.assertEqual(f.categorize("Desktop PC & Monitoare",
                                      "HP EliteDesk 800 G4 Mini 65W, Intel Core i5-8600, 16 GB DDR4, SSD 256"), "desktops")
        self.assertEqual(f.categorize("IT & Mobile", "SSD Samsung 980 1TB NVMe"), "peripherals")
        self.assertIsNone(f.categorize("Aparate de Incalzire", "Aeroterma ceramica Camry CR7743, 2400W, termostat"))
        self.assertIsNone(f.categorize("Cadouri", "Mănuși de Iarnă Touchscreen pentru Smartphone"))

    def test_stock(self):
        self.assertTrue(f.to_bool("10 in stock"))
        self.assertTrue(f.to_bool("in stoc"))
        self.assertFalse(f.to_bool("stoc epuizat"))
        self.assertFalse(f.to_bool("0"))
        self.assertTrue(f.to_bool(None))

    def test_profitshare_prices(self):
        # real rows from the probe: price = net, price_vat = gross, price_discounted = sale price, net
        self.assertEqual(f.ps_prices({"price": 2217.65, "price_vat": 2639, "price_discounted": "1774.12"}),
                         (2111.2, 2639.0, ""))                                    # 1774.12 × 1.19
        self.assertEqual(f.ps_prices({"price": 1000, "price_vat": 1210, "price_discounted": ""}), (1210.0, None, ""))
        self.assertEqual(f.ps_prices({"price": 50, "price_vat": 50, "price_discounted": "40"})[2], "VAT unclear")
        self.assertEqual(f.ps_prices({"price": 10.74, "price_vat": 25.1})[2], "inconsistent VAT")
        # PCMadd sends net prices: checked against its pages (70 → 85, 297 → 359)
        self.assertEqual(f.ps_prices({"price": 69.8, "price_vat": 70}, "PCMadd.com"), (84.7, None, ""))
        self.assertEqual(f.ps_prices({"price": 297, "price_vat": 297}, "PCMadd.com"), (359.37, None, ""))
        self.assertEqual(f.ps_prices({"price": 1000, "price_vat": 1210, "price_discounted": "1000"}),
                         (1210.0, None, ""))                                      # "sale" = full price: no sale

    def test_normalize_real_row(self):
        row = {"link": "https://www.dwyn.ro/tablete-pc/samsung/148587-tableta",
               "affiliate_link": "//app.profitshare.ro/lps/nMw/50C/?redirect=https%3A%2F%2Fwww.dwyn.ro%2Fx",
               "name": "Tableta Samsung Galaxy Tab Active 3, 8 inch, 4GB RAM, 64GB", "price_vat": 1452,
               "price": 1200, "price_discounted": "", "category_name": "Tablete", "brand_name": "Samsung",
               "part_number": "SM-T575N", "image": "http://static.profitshare.ro/x.jpg"}
        p = f.normalize(row, "Dwyn.ro")
        self.assertEqual((p["price"], p["old"], p["cat"], p["brand"], p["mpn"]),
                         (1452.0, None, "tablets", "Samsung", "SM-T575N"))
        self.assertTrue(p["aff"].startswith("https://app.profitshare.ro/lps/"))
        self.assertEqual(p["img"], "https://static.profitshare.ro/x.jpg")
        self.assertIsNone(f.normalize({"name": "Laptop", "link": "https://x"}, "S"))          # no price
        refurb = f.normalize({**row, "name": "Calculator Dell OptiPlex 5050 SFF, Refurbished",
                              "category_name": "Calculatoare"}, "CITGrup.ro")
        self.assertEqual((refurb["cat"], refurb["rf"]), ("desktops", True))
        flash = f.normalize({**row, "name": "Tableta 64GB flash, Wi-Fi"}, "Dwyn.ro")
        self.assertFalse(flash["rf"])                                           # "flash " is not "SH"
        sh = f.normalize({**row, "name": "Tableta Samsung 64GB; SH"}, "Dwyn.ro")
        self.assertTrue(sh["rf"])

    def test_page_budget_by_shop_size(self):
        cur = {"a:total": 800, "b:total": 20, "c:total": 2}
        got = f.page_budget(cur, ["a", "b", "c"], 150)
        self.assertEqual(got["c"], 3)                     # at least 3
        self.assertLessEqual(got["a"], f.PAGES_PER_RUN)   # at most the cap
        self.assertGreater(got["a"], got["b"])

    def test_stable_ids(self):
        a = f.stable_id("eMAG", "5941", None, "https://www.emag.ro/p/1?ref=a", "X")
        self.assertEqual(a, f.stable_id("emag", "5941", None, "https://emag.ro/p/2", "Y"))   # EAN wins
        u1 = f.stable_id("S", None, None, "https://www.shop.ro/p/1?utm=a", "X")
        self.assertEqual(u1, f.stable_id("S", None, None, "https://shop.ro/p/1/", "X"))      # query & www ignored
        self.assertNotEqual(u1, f.stable_id("T", None, None, "https://shop.ro/p/1", "X"))    # other store
        self.assertRegex(u1, r"^[a-z2-7]{10}$")


class Verdicts(unittest.TestCase):
    T = "2026-12-25"

    def test_new(self):
        self.assertEqual(f.verdict(hist(self.T, {3: 100}), 80, None, self.T)[0], "new")
        self.assertEqual(f.verdict([], 80, None, self.T)[0], "new")

    def test_low90(self):
        v, d = f.verdict(hist(self.T, {d: 100 for d in range(1, 60)}), 85, None, self.T)
        self.assertEqual((v, d), ("low90", 15))

    def test_good_not_lowest(self):
        h = {d: 100 for d in range(1, 30)}
        h[70] = 80
        self.assertEqual(f.verdict(hist(self.T, h), 94, None, self.T)[0], "good")

    def test_normal_and_unconfirmed(self):
        h = {d: 100 for d in range(1, 30)}
        self.assertEqual(f.verdict(hist(self.T, h), 99, 101, self.T)[0], "normal")   # 101 ≈ seen (within 2 %)
        self.assertEqual(f.verdict(hist(self.T, h), 100, 150, self.T)[0], "unconf")  # shop's old price never seen

    def test_today_point_is_ignored(self):
        h = hist(self.T, {d: 100 for d in range(1, 20)}) + [[self.T, 60]]
        self.assertEqual(f.verdict(h, 60, None, self.T)[0], "low90")

    def test_history_one_point_per_day_and_trim(self):
        h = {"a": [["2026-01-01", 5], ["2026-12-25", 9]]}
        f.update_history(h, [{"id": "a", "price": 7}], "2026-12-25")
        self.assertEqual(h["a"], [["2026-12-25", 7]])


class MatchingAndChanges(unittest.TestCase):
    def test_exact_matches_only_across_stores(self):
        ps = [{"id": "1", "store": "A", "ean": "123456789", "brand": "", "mpn": None},
              {"id": "2", "store": "B", "ean": "123456789", "brand": "", "mpn": None},
              {"id": "3", "store": "A", "ean": "999999999", "brand": "", "mpn": None},
              {"id": "4", "store": "A", "ean": "999999999", "brand": "", "mpn": None},   # same store: no group
              {"id": "5", "store": "C", "ean": None, "brand": "Acme", "mpn": "AB-12"},
              {"id": "6", "store": "D", "ean": None, "brand": "ACME", "mpn": "ab12"}]
        g = f.match_groups(ps)
        self.assertEqual(g["1"], g["2"])
        self.assertNotIn("3", g)
        self.assertEqual(g["5"], g["6"])

    def test_diff(self):
        prev = {"a": {"p": 100, "st": 1, "n": "A", "s": "S"}, "b": {"p": 50, "st": 0, "n": "B", "s": "S"},
                "c": {"p": 10, "st": 1, "n": "C", "s": "S"}}
        cur = {"a": {"p": 90, "st": 1}, "b": {"p": 50, "st": 1}, "d": {"p": 5, "st": 1}}
        e = f.diff_runs(prev, cur, "t")
        self.assertEqual(e["new"], ["d"])
        self.assertEqual(e["drop"], [{"id": "a", "from": 100, "to": 90}])
        self.assertEqual(e["back"], ["b"])
        self.assertEqual(e["gone"], [{"id": "c", "n": "C", "s": "S"}])

    def test_unsafe_urls_dropped(self):
        rows = [{"name": "A", "url": "javascript:alert(1)"}, {"name": "B", "url": "https://x.ro/p"}]
        self.assertEqual([c["url"] for c in f.normalize_campaigns(rows, "2026-12-25")], ["", "https://x.ro/p"])
        p = f.normalize({"name": "Laptop", "link": "https://x", "price": 1000, "price_vat": 1210, "image": "http://img/x.jpg"}, "S")
        self.assertEqual(p["img"], "https://img/x.jpg")

    def test_campaigns_named_and_limited_to_covered_shops(self):
        adv = {"35": {"name": "eMAG.ro"}, "9": {"name": "FashionDays.ro"}}
        rows = [{"name": "A", "advertiser_id": 35, "endDate": "2027-01-01"},
                {"name": "B", "advertiser_id": 9, "endDate": "2027-01-01"}]
        got = f.normalize_campaigns(rows, "2026-12-25", adv, {"35"})
        self.assertEqual([(c["name"], c["store"]) for c in got], [("A", "eMAG.ro")])

    def test_promos_drop_expired(self):
        rows = [{"name": "A", "endDate": "2026-12-01"}, {"name": "B", "endDate": "2027-01-01", "voucher": "X"}]
        self.assertEqual([c["name"] for c in f.normalize_campaigns(rows, "2026-12-25")], ["B"])


class Owner(unittest.TestCase):
    def test_report_has_no_order_details(self):
        rows = [{"date": "2026-12-03", "status": "approved", "commission": "42,50", "advertiser_name": "eMAG",
                 "order_id": "SECRET-1", "product_name": "Secret product", "customer": "x@y"}]
        r = f.owner_report(rows, {"tracked": 1}, {"at": "t"})
        text = json.dumps(r)
        for leaked in ("SECRET-1", "Secret product", "x@y"):
            self.assertNotIn(leaked, text)
        self.assertEqual(r["commissions"]["by_status"], {"approved": 42.5})

    @unittest.skipUnless(HAS_CRYPTO, "pip install cryptography")
    def test_encryption_round_trip(self):
        blob = f.encrypt({"a": "ăîș"}, "long passphrase here", iterations=1000)
        self.assertEqual(f.decrypt(blob, "long passphrase here"), {"a": "ăîș"})
        with self.assertRaises(Exception):
            f.decrypt(blob, "wrong")


class ExistingChecks(unittest.TestCase):
    def test_techpicks_checks_still_pass_with_the_app(self):
        env = {k: v for k, v in __import__("os").environ.items() if not k.startswith("PROFITSHARE")}
        for script in ("check-internal.py", "audit-links.py"):
            r = subprocess.run([sys.executable, str(ROOT / "scripts" / script)], capture_output=True, text=True,
                               cwd=ROOT, env=env)
            self.assertEqual(r.returncode, 0, script + r.stdout + r.stderr)

    def test_no_noreferrer_on_affiliate_links(self):
        for path in list(ROOT.glob("*.html")) + list(ROOT.glob("ro/**/*.html")) + list(ROOT.glob("articles/*.html")):
            self.assertNotIn("noreferrer", path.read_text(), path)


class OwnerActions(unittest.TestCase):
    def test_only_approved_shops(self):
        self.assertTrue(f.approved_url("https://www.emag.ro/laptop/pd/X/"))
        self.assertTrue(f.approved_url("https://pcmadd.com/x"))
        for bad in ("http://www.emag.ro/x", "https://emag.ro.evil.com/x", "https://evil.com/?u=emag.ro",
                    "javascript:alert(1)", "https://notemag.ro/x"):
            self.assertFalse(f.approved_url(bad), bad)

    def test_featured_toggle(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(f.toggle_featured("abcdefgh23", Path(d)))
            self.assertFalse(f.toggle_featured("abcdefgh23", Path(d)))
            with self.assertRaises(SystemExit):
                f.toggle_featured("../../etc", Path(d))


class V2Data(unittest.TestCase):
    """Real names from the live data review of 2026-12-26."""

    def test_device_categories_need_proof(self):
        cases = [
            ("EA147K Lampa notebook cu LED-uri 6", "laptops", 12.99, "peripherals"),
            ("Inter-Tech 60W external PSU for ITX series Q/E/SY/ITX", "laptops", 83.99, "peripherals"),
            ("Kingston Dram Notebook Memory 8gb Ddr4 2666mhz Sodimm", "laptops", 1001.99, "peripherals"),
            ("Fellowes - stand for laptop PLUS - Office SUITES", "laptops", 275.99, "peripherals"),
            ("Telefon DECT fara fir Panasonic KX-TG1611FXR, Caller ID, Rosu Negru", "phones", 166.99, None),
            ("Priza Telefon RJ11 (8/4) Gewiss System Pura GWC20251", "phones", 47.0, None),
            ("Proiector LED Starke ST01950, 10W 1000lm 6500K IP65", "monitors-tv", 25.0, None),
            ("Proiector LED Starke ST01957, 200W 20000lm 6500K IP65", "monitors-tv", 169.0, None),
            ("Lanterna proiector cu 3 diapozitive Dino Bambinice BN015", "monitors-tv", 18.99, None),
            ("Stand monitor Startech MONSTADJDL, 13-32inch, Negru", "monitors-tv", 237.99, "peripherals"),
            ("All-in-one Upgrade Kit - SJ25CK3 - SSD and HDD", "desktops", 89.99, None),
            ("Telefon Analogic Panasonic KX-TS500", "phones", 119.99, None),
            ("Telefon IP Grandstream GXP1628 IP Phone, 2 Conturi SIP, PoE", "phones", 456.99, None),
            ("Telefon VoIP Grandstream GXP1615, Black", "phones", 312.99, None),
            ("Telefon fara fir, Grandstream, Negru/Gri", "phones", 871.99, None),
            ("Releu trifazic monitorizare faze HRN-100 Eti 002470303", "monitors-tv", 519.0, None),
            ("Mini Telefon Mobil GSM", "phones", 129.0, "phones"),
            ("Samsung Galaxy A55 5G, 8GB/256GB", "phones", 1599.0, "phones"),
            ("Monitor LED IPS Dell P2418 Professional 23.8\"", "monitors-tv", 471.9, "monitors-tv"),
            ("Televizor Samsung 55\" QLED 4K", "monitors-tv", 2999.0, "monitors-tv"),
            # real devices stay
            ("Telefon mobil Nokia 105 Cyan", "phones", 196.99, "phones"),
            ("Laptop DELL, VOSTRO 3400 , Intel Core i5-1135G7, 2.40 GHz, HDD: 256 GB, RAM: 8 GB", "laptops", 1990.45, "laptops"),
            ("Apple MacBook Pro 13,3\", 2017, A1708, Intel Core i5", "laptops", 1679.48, "laptops"),
            ("Dell, PRECISION 3431, Intel Core i5-9400F, 2.90 GHz, HDD: 128 GB SSD, RAM: 8 GB", "desktops", 1200.0, "desktops"),
            ("HP Z210 WORKSTATION, Intel Core i5-2400, 3.10 GHz", "desktops", 329.12, "desktops"),
            ("Videoproiector Dell 1510X", "monitors-tv", 498.52, "monitors-tv"),
            ("Monitor DELL; model P2314Ht; 23'", "monitors-tv", 359.37, "monitors-tv"),
        ]
        for name, cat, price, want in cases:
            self.assertEqual(f.refine_category(name, cat, price), want, name)
        self.assertIsNone(f.categorize("Iluminat", "Proiector LED Philips Lois 20W"))   # no "proiector" keyword
        self.assertEqual(f.categorize("", "Videoproiector Epson EB-W06"), "monitors-tv")

    def test_specs_never_misread(self):
        sp = f.specs("Laptop DELL, VOSTRO 3400 , Intel Core i5-1135G7, 2.40 GHz, HDD: 256 GB, RAM: 8 GB", "laptops")
        self.assertEqual(sp, {"c": "i5-1135G7", "r": 8, "s": 256})                  # 8 GB, never "56"
        sp = f.specs("Calculator Dell OptiPlex 5050, Intel Core i5 6500 3.2 GHz; 8 GB DDR4; 256 GB SSD", "desktops")
        self.assertEqual((sp["r"], sp["s"], sp["t"], sp["c"]), (8, 256, "SSD", "i5-6500"))
        sp = f.specs("Laptop Dell Precision 7770, Intel Core i7 12850HX, nVidia RTX A4500 16 GB GDDR6, 32 GB DDR5, 1 TB SSD, 17.3 inch", "laptops")
        self.assertEqual((sp["r"], sp["s"], sp["in"]), (32, 1024, 17.3))           # GPU memory is not RAM
        sp = f.specs("Mac mini: Apple M5 Pro (CPU 15-core)/24GB/512GB -10GB Ethernet", "desktops")
        self.assertEqual((sp["c"], sp["r"], sp["s"], sp["t"]), ("M5 Pro", 24, 512, "SSD"))
        self.assertEqual(f.specs("Samsung Galaxy A55 5G, 8GB/256GB", "phones"), {"r": 8, "s": 256})
        self.assertEqual(f.specs("Monitor DELL; model P2314Ht; 23'", "monitors-tv")["in"], 23.0)

    def test_display_names(self):
        self.assertEqual(f.display_name("Mouse HP; model: Z5000; ALB; BLUETOOTH"), "Mouse HP, Z5000, Alb, Bluetooth")
        self.assertEqual(f.display_name("Apple MacBook Pro 13,3\", 2017"), "Apple MacBook Pro 13,3″, 2017")
        self.assertEqual(f.display_name("HP Z210 WORKSTATION, Intel Core i5-2400; DESKTOP"), "HP Z210 Workstation, Intel Core i5-2400, Desktop")
        self.assertEqual(f.display_name("MEMORY UPGRADE/16GB DDR4 MEMORY UPGRADE/16GB DDR4"), "Memory UPGRADE/16GB DDR4")
        self.assertEqual(f.display_name("Monitor LG 27GP850 IPS QHD"), "Monitor LG 27GP850 IPS QHD")

    def test_merge_duplicates_keeps_variants(self):
        items = [{"id": "a", "s": "S", "n": "Laptop X", "p": 100, "st": 1},
                 {"id": "b", "s": "S", "n": "LAPTOP  x", "p": 90, "st": 1},
                 {"id": "c", "s": "S", "n": "Laptop X", "p": 80, "st": 0},
                 {"id": "d", "s": "T", "n": "Laptop X", "p": 70, "st": 1}]
        out = {e["id"]: e for e in f.merge_duplicates(items)}
        self.assertEqual(set(out), {"b", "d"})                 # cheapest in stock wins, per shop
        self.assertEqual([v[:2] for v in out["b"]["vr"]], [["a", 100], ["c", 80]])

    def test_measured_drop_from_our_own_history(self):
        pts = hist("2026-12-27", {2: 1000, 1: 980})
        self.assertEqual(f.measured_drop(pts, 900, "2026-12-27"), 10)
        self.assertEqual(f.measured_drop(pts, 1100, "2026-12-27"), 0)
        self.assertEqual(f.measured_drop([["2026-12-27", 1000]], 900, "2026-12-27"), 0)   # today is not "before"

    def test_build_merges_and_keeps_links(self):
        def row(i, name, net):
            return {"name": name, "link": f"https://shop.invalid/p{i}", "price": net, "price_vat": round(net * 1.21, 2),
                    "affiliate_link": f"//app.profitshare.ro/l/{i}", "in_stock": "1"}
        stores = {"Shop.ro": [row(1, "Laptop Dell Vostro 3400, Intel Core i5-1135G7, RAM: 8 GB, 256 GB SSD", 1600),
                              row(2, "Laptop Dell Vostro 3400, Intel Core i5-1135G7, RAM: 8 GB, 256 GB SSD", 1650),
                              row(3, "EA147K Lampa notebook cu LED-uri 6", 10)]}
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            meta = f.build(stores, [], [], [], out, "2026-12-26")
            items = json.loads((out / "index.json").read_text())["items"]
            links = json.loads((out / "links.json").read_text())
            laptops = [e for e in items if e["c"] == "laptops"]
            self.assertEqual(len(laptops), 1)
            self.assertEqual(laptops[0]["sp"], {"c": "i5-1135G7", "r": 8, "s": 256, "t": "SSD"})
            self.assertEqual(len(laptops[0]["vr"]), 1)
            self.assertIn(laptops[0]["vr"][0][0], links)          # the merged variant stays buyable
            self.assertFalse(any(e["c"] == "laptops" and "Lampa" in e["n"] for e in items))
            self.assertEqual((meta["since"], meta["verdicts_from"]), ("2026-12-26", "2027-01-02"))
            self.assertEqual(meta["cats"]["laptops"]["n"], 1)


class V3Data(unittest.TestCase):
    """v3 rules, on real names from the live data review of 2026-12-26."""

    def test_crawl_in_turns_shares_a_stopped_run_fairly(self):
        calls = []

        class Client:
            def get_products(self, adv, page):
                calls.append((adv, page))
                return {"total_pages": 400, "products": [{"name": f"{adv}-{page}"}]}

        def guarded(fn, *args):
            if len(calls) >= 30:            # HTTP 429 after 30 requests stops the whole run
                raise f.Stop("HTTP 429")
            return fn(*args)

        advertisers = {a: {"name": a} for a in "ABCDE"}
        cursor, stores = {}, {}
        with self.assertRaises(f.Stop):
            f.crawl_in_turns(guarded, Client(), cursor, list("ABCDE"), {a: 60 for a in "ABCDE"}, advertisers, stores,
                             f.date(2026, 12, 26))
        per_shop = {a: sum(1 for c in calls if c[0] == a) for a in "ABCDE"}
        self.assertEqual(set(per_shop.values()), {6})       # one shop after another gave the last shops nothing
        self.assertEqual(sorted(stores), list("ABCDE"))     # rows read before the stop are kept
        self.assertEqual(cursor["E"], 7)
        self.assertEqual(cursor["_turn"], 1)                # the next run starts with the next shop

    def test_brands_from_the_name_not_the_shop_field(self):
        self.assertEqual(f.brand_of("Mouse HP; model: Z5000; ALB; BLUETOOTH", "DELL"), "HP")
        self.assertEqual(f.brand_of("Videoproiector Epson, EB-990U, Wuxga, 3800 lumeni", "DELL"), "Epson")
        self.assertEqual(f.brand_of("HDD 1 TB S-ATA, 2.5', HDD Laptop", "DELL"), "")
        self.assertEqual(f.brand_of("Mini PC Fanless V3-2C2L industrial Intel N100, 8GB RAM", "DELL"), "")   # Intel is a part
        self.assertEqual(f.brand_of("Laptop DELL, Vostro 3400, Intel Core i5-1135G7", "DELL"), "Dell")
        self.assertEqual(f.brand_of("Plafoniera inteligenta 32cm WiFi Gosund LB11", "Gosund  NiteBird"), "Gosund")
        self.assertEqual(f.brand_of("Casti T110 White", "Vexio"), "")

    def test_names_and_short_titles(self):
        self.assertEqual(f.clean_name("duplicat-Esperanza Pliere Casti audio stereo EH141K"), "Esperanza Pliere Casti audio stereo EH141K")
        self.assertEqual(f.clean_name("Senzor de vibratie Aqara T1, Zigbee 3.0 / 6975833356560"), "Senzor de vibratie Aqara T1, Zigbee 3.0")
        self.assertEqual(f.clean_name("Mouse Dell Sh"), "Mouse Dell")
        self.assertEqual(f.display_name("Monitor Dell, model P2314Ht, 23'"), "Monitor Dell, P2314Ht, 23″")
        cases = {
            ("Laptop Dell, Vostro 3400, Intel Core i5-1135G7, 2.40 GHz, HDD: 256 GB, RAM: 8 GB", "laptops"): "Laptop Dell Vostro 3400",
            ("HP Z210 Workstation, Intel Core i5-2400, 3.10 GHz, video: Intel HD Graphics 2000", "desktops"): "HP Z210 Workstation",
            ("Mac mini: Apple M6 (CPU 12-core, GPU 12-core)/16GB/1TB", "desktops"): "Mac mini",
            ("Tableta Samsung SM-T575N Galaxy Tab Active 3, 8 inch Multi-touch, Exynos 9810", "tablets"): "Tableta Samsung SM-T575N Galaxy Tab Active 3",
            ("Telefon mobil Nokia 105 Cyan", "phones"): "",                         # nothing to cut
            ("Monitor LED IPS Dell P2418, 23.8″, Full HD", "monitors-tv"): "",      # titles only for devices
        }
        for (name, cat), want in cases.items():
            self.assertEqual(f.short_title(f.display_name(name), cat), want, name)

    def test_product_types(self):
        cases = {
            ("Mouse pad cu incarcare inductiva - negru Xo GSM102086", "peripherals"): "mousepads",
            ("Mouse gaming wireless Logitech G903 Lightspeed", "peripherals"): "mice",
            ("Kit tastatura si mouse Logitech MK270", "peripherals"): "keyboards",
            ("TP-Link TL-WR841N Wireless 802.11n/300Mbps 2T2R router 4xLAN, 1xWAN", "peripherals"): "network",
            ("Crucial SSD SATA2.5 1TB BX500/CT1000BX500SSD1 Crucial", "peripherals"): "storage",
            ("Stand monitor Startech Mnriserclmp, Negru", "peripherals"): "accessories",
            ("Casca Bluetooth Plantronics Voyager 8200 Uc, Black", "audio"): "headphones",
            ("Boxa JBL, Clip 4, Bluetooth, Rezistent la apa", "audio"): "speakers",
            ("Set microfon mana + nuca microfon BoomTone DJ MIC 100", "audio"): "microphones",
            ("Releu Smart Sonoff MINI-ZB2GS, Zigbee 3.0, 2 Canale", "smart-home"): "switches",
            ("Set 4 becuri LED RGB Smart Nous P3Z ZigBee, E27", "smart-home"): "lighting",
            ("Sonerie Video 2K Aqara Doorbell Camera G400", "smart-home"): "cameras",
            ("Calculator Nou Open Box All In One, HP EliteOne 840 G9", "desktops"): "aio",
            ("HP EliteDesk 800 G4 Mini 65W, Intel Core i5-8600", "desktops"): "mini",
            ("Dell, Precision T3610, Intel Xeon E5-1603", "desktops"): "towers",
            ("Videoproiector Dell 1510X", "monitors-tv"): "projectors",
            ("Televizor LED TV Ultrahd 4K Smart 65 Inch LG 65UR781", "monitors-tv"): "tvs",
        }
        for (name, cat), want in cases.items():
            self.assertEqual(f.product_type(name, cat), want, name)
        self.assertEqual(f.categorize("", "Camera web Well 720p, cu microfon"), "peripherals")   # was "audio"
        self.assertIsNone(f.categorize("", "Aparat De Coafat Multifunctional Philips Bhh811/00"))
        self.assertIsNone(f.categorize("", "Aparat de masaj electric multifunctional pentru scalp"))
        self.assertEqual(f.categorize("", "Multifunctional laser HP 135w, A4"), "peripherals")
        self.assertEqual(f.product_type("Tus imprimanta Lexmark No 100 cyan", "peripherals"), "ink")
        self.assertEqual(f.product_type("Canon Plotter Standard Paper 42''", "peripherals"), "ink")
        self.assertEqual(f.refine_category("Monitor Videointerfon 2-FIRE Hikvision DS-KH7300EY", "monitors-tv", 759), "smart-home")

    def test_extra_specs(self):
        self.assertEqual(f.extra_specs("Monitor Gaming AOC Q27G4ZD, 26.5\", 2560 x 1440 pixeli, 180Hz", "monitors-tv", "monitors"),
                         {"res": "QHD", "hz": 180})
        self.assertEqual(f.extra_specs("Monitor 24 Inch 100HZ Kruger&Matz KM9901-MT24, Full HD", "monitors-tv", "monitors"),
                         {"res": "FHD", "hz": 100})
        self.assertEqual(f.extra_specs("Laptop Dell, XPS 15 9575, Intel Core i7-8705G, video: AMD Radeon RX Vega M GL", "laptops", ""), {})
        self.assertEqual(f.extra_specs("Laptop ASUS TUF, Ryzen 7 7735HS, 16GB, 512GB SSD, GeForce RTX 4060 8GB", "laptops", ""), {"g": "RTX 4060"})
        self.assertEqual(f.extra_specs("Boxa JBL, Clip 4, Bluetooth, Rezistent la apa", "audio", "speakers"), {"wl": 1})
        self.assertEqual(f.extra_specs("Casti Sony WH-1000XM5 wireless, Noise Cancelling", "audio", "headphones"), {"wl": 1, "anc": 1})
        self.assertEqual(f.extra_specs("Casti tip dop - gri V-Tac SKU-7706", "audio", "headphones"), {})
        self.assertEqual(f.specs("Laptop Dell, Precision 5530, Intel Xeon Hexa Core E-2176M, 2.70 GHz", "laptops")["c"], "Xeon E-2176M")

    def test_variants_merge_across_inch_marks_and_say_what_differs(self):
        def e(i, n, p):
            return {"id": i, "n": n, "_full": n, "s": "CITGrup.ro", "c": "laptops", "p": p, "st": 1}
        out = f.merge_duplicates([e("a", 'Monitor Dell, E2422HS, 24", Wide', 400), e("b", "Monitor Dell, E2422HS, 24', Wide", 410)])
        self.assertEqual(len(out), 1)
        out = f.merge_duplicates([
            e("x", "Laptop Dell Precision 7770, Intel Core i7 12850HX, 16GB DDR5, 512GB SSD", 11000),
            e("y", "Laptop Dell Precision 7770, Intel Core i7 12850HX, 32GB DDR5, 1TB SSD", 11800)])
        self.assertEqual(len(out), 2)                       # different full names are different products
        out = f.merge_duplicates([e("x", "Laptop Dell Latitude 5420", 3000), e("y", "Laptop Dell Latitude 5420", 3100)])
        self.assertEqual(out[0]["vr"], [["y", 3100, ""]])   # same text: nothing to say ("Another configuration")
        self.assertEqual(f.variant_label("Laptop X, i5-1135G7, 8GB RAM, 256GB SSD", "Laptop X, i5-1135G7, 16GB RAM, 512GB SSD", "laptops"),
                         "16 GB · 512 GB")
        self.assertEqual(f.variant_label("Mouse Logitech M185 Gri", "Mouse Logitech M185 Rosu"), "Rosu")


class Pipeline(unittest.TestCase):
    def run_feed(self, out, today):
        return subprocess.run([sys.executable, str(ROOT / "scripts/oferte_feed.py"), "--fixture",
                               str(ROOT / "tests/fixtures/feed_sample.json"), "--out", str(out), "--today", today],
                              capture_output=True, text=True)

    def test_two_runs_and_sizes(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            self.assertEqual(self.run_feed(out, "2026-12-25").returncode, 0)
            first = json.loads((out / "index.json").read_text())
            self.assertEqual(self.run_feed(out, "2026-12-26").returncode, 0)
            second = json.loads((out / "index.json").read_text())
            self.assertEqual({e["id"] for e in first["items"]}, {e["id"] for e in second["items"]})  # stable ids
            changes = json.loads((out / "changes.json").read_text())
            self.assertEqual(len(changes), 1)
            meta = json.loads((out / "meta.json").read_text())
            self.assertTrue(meta["sample"])
            links = json.loads((out / "links.json").read_text())
            self.assertEqual(set(links), {e["id"] for e in second["items"]})
            self.assertTrue(all(u.startswith("https://app.profitshare.ro/") for u in links.values()))
            self.assertEqual(meta["links"]["skipped_price"], {"inconsistent VAT": 1})
            self.assertIn("desktops", meta["counts"])
            self.assertTrue(any(e.get("rf") for e in second["items"]))
            promos = json.loads((out / "promos.json").read_text())
            names = [c["name"] for c in promos["campaigns"]]
            self.assertTrue(any("laptopuri" in n for n in names) and not any("fashion" in n for n in names), names)
            self.assertTrue(any(sc["ro"] == "Laptopuri" for sc in promos["shortcuts"]))
            self.assertIn("emag.ro", meta["approved"])
            self.assertLess((out / "index.json").stat().st_size, 600_000)
            verdicts = {e["v"] for e in second["items"]}
            self.assertTrue({"good", "low90", "new", "unconf"} <= verdicts, verdicts)

    def test_rolling_state_keeps_unseen_products_until_expiry(self):
        with tempfile.TemporaryDirectory() as d:
            out = Path(d)
            self.assertEqual(self.run_feed(out, "2026-12-25").returncode, 0)
            state = json.loads((out / "products.json").read_text())
            some = next(iter(state))
            state[some]["seen"] = "2026-12-01"          # not seen for 24 days → expires
            other = list(state)[1]
            del state[other]                              # pretend the next crawl did not reach this one…
            (out / "products.json").write_text(json.dumps(state))
            self.assertEqual(self.run_feed(out, "2026-12-26").returncode, 0)
            after = json.loads((out / "products.json").read_text())
            self.assertIn(other, after)                   # …it comes back when read again
            self.assertEqual(after[some]["seen"], "2026-12-26")   # read again today, so fresh again

    def test_dry_run_writes_nothing(self):
        with tempfile.TemporaryDirectory() as d:
            r = subprocess.run([sys.executable, str(ROOT / "scripts/oferte_feed.py"), "--fixture",
                                str(ROOT / "tests/fixtures/feed_sample.json"), "--out", d, "--dry-run"],
                               capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("[laptops]", r.stdout)
            self.assertEqual(list(Path(d).iterdir()), [])

    def test_sample_data_never_goes_to_source(self):
        r = self.run_feed(ROOT / "oferte" / "data", "2026-12-25")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("never", r.stderr)


if __name__ == "__main__":
    unittest.main()
