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

    def test_stock(self):
        self.assertTrue(f.to_bool("10 in stock"))
        self.assertTrue(f.to_bool("in stoc"))
        self.assertFalse(f.to_bool("stoc epuizat"))
        self.assertFalse(f.to_bool("0"))
        self.assertTrue(f.to_bool(None))

    def test_normalize_aliases_and_old_price(self):
        p = f.normalize({"title": "Laptop A", "url": "https://shop.ro/a?x=1", "price_discounted": "1.999,00",
                         "price_vat": "2.499,00", "category_name": "Laptopuri", "ean": "0005941234567890"}, "Shop")
        self.assertEqual((p["price"], p["old"], p["ean"], p["cat"]), (1999.0, 2499.0, "5941234567890", "laptops"))
        self.assertIsNone(f.normalize({"name": "Laptop", "link": "https://x"}, "S"))          # no price
        same = f.normalize({"name": "Laptop", "link": "https://x", "price": 10}, "S")
        self.assertIsNone(same["old"])                                                       # old == price → none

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
        p = f.normalize({"name": "Laptop", "link": "https://x", "price": 10, "image": "http://img/x.jpg"}, "S")
        self.assertEqual(p["img"], "https://img/x.jpg")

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
            self.assertLess((out / "index.json").stat().st_size, 600_000)
            verdicts = {e["v"] for e in second["items"]}
            self.assertTrue({"good", "low90", "new", "unconf"} <= verdicts, verdicts)

    def test_sample_data_never_goes_to_source(self):
        r = self.run_feed(ROOT / "oferte" / "data", "2026-12-25")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("never", r.stderr)


if __name__ == "__main__":
    unittest.main()
