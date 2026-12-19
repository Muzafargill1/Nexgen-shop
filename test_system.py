"""Offline tests (koi internet/keys nahi chahiye). Chalao: python -m unittest discover -s tests"""
import copy
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.update(PRINTIFY_TOKEN="x", PRINTIFY_SHOP_ID="shop1", GEMINI_API_KEY="k", MARKET_RESEARCH="false",
                  FONT_PATH="", TEXT_COLOR="")

from PIL import Image  # noqa: E402

import analyze  # noqa: E402
import catalog  # noqa: E402
import common  # noqa: E402
import designs  # noqa: E402
import pipeline  # noqa: E402
import pricing  # noqa: E402

COLORS = ["Black", "White"]
SIZES = ["S", "M", "L", "XL", "2XL", "3XL"]


def make_variants(start):
    out, i = [], start
    for c in COLORS:
        for s in SIZES:
            out.append({"id": i, "title": f"{c} / {s}", "options": {"color": c, "size": s},
                        "placeholders": [{"position": "front", "width": 3951, "height": 4800},
                                         {"position": "back", "width": 3852, "height": 3210},
                                         {"position": "left_sleeve", "width": 1181, "height": 4423},
                                         {"position": "right_sleeve", "width": 1181, "height": 4423}]})
            i += 1
    return out


class FakePrintify:
    """Mini Printify: catalog + products. cost_by_size: cents."""

    def __init__(self, base_cost=1986, extra_print_cost=200):
        self.calls, self.products, self.base_cost, self.extra = [], {}, base_cost, extra_print_cost
        self.shops = [{"id": "shop1", "title": "My Etsy", "sales_channel": "etsy"}]
        self.require_all = False  # True: Printify tabhi maane jab saare variants listed hon
        self.always_8251 = False
        self.fail_provider = None  # is provider ke saath product banana fail
        self.blueprints = [
            {"id": 77, "title": "Unisex Heavy Blend™ Hooded Sweatshirt"},
            {"id": 12, "title": "Unisex Jersey Short Sleeve Tee"},
            {"id": 49, "title": "Unisex Heavy Blend™ Crewneck Sweatshirt"},
            {"id": 175, "title": "Unisex Sponge Fleece Pullover Hoodie"},
            {"id": 900, "title": "Youth Heavy Blend Hooded Sweatshirt"},
        ]

    def __call__(self, method, path, **kw):
        self.calls.append((method, path, kw))
        if path == "/shops.json":
            return self.shops
        if path == "/catalog/blueprints.json":
            return self.blueprints
        if path.startswith("/catalog/blueprints/") and path.endswith("/print_providers.json"):
            return [{"id": 5, "title": "Some Provider", "location": {"country": "DE"}},
                    {"id": 99, "title": "Printify Choice", "location": {"country": "US"}}]
        if path.endswith("/variants.json"):
            bp = int(path.split("/")[3])
            return {"variants": make_variants(bp * 1000)}
        if path.endswith("/shipping.json"):
            return {"profiles": [{"countries": ["US"], "first_item": {"cost": 850, "currency": "USD"}},
                                 {"countries": ["DE"], "first_item": {"cost": 1500, "currency": "USD"}}]}
        if path.startswith("/catalog/blueprints/") and path.endswith(".json"):
            bp = int(path.split("/")[-1].replace(".json", ""))
            return next(b for b in self.blueprints if b["id"] == bp)
        if path == "/uploads/images.json":
            return {"id": f"img-{len([c for c in self.calls if c[1] == path])}"}
        if method == "POST" and path.endswith("/products.json"):
            body = kw["json"]
            valid = {v["id"] for v in make_variants(body["blueprint_id"] * 1000)}
            sent = [v["id"] for v in body["variants"]]
            area = set(body["print_areas"][0]["variant_ids"])
            bad = (self.always_8251 or body["print_provider_id"] == self.fail_provider or not set(sent) <= valid or not set(sent) <= area
                   or (self.require_all and len(sent) != len(valid)))
            if bad:
                raise RuntimeError('Printify error 400: {"status":"error","code":8251,"message":"Validation failed.",'
                                   '"errors":{"reason":"Variants do not match selected blueprint and print provider."}}')
            return self._create(body)
        if method == "PUT" and "/products/" in path:
            return self._update(path.split("/")[-1].replace(".json", ""), kw["json"])
        if method == "DELETE":
            self.products.pop(path.split("/")[-1].replace(".json", ""), None)
            return {}
        if method == "POST" and path.endswith("/publish.json"):
            return {}
        raise AssertionError(f"unexpected call {method} {path}")

    def _cost(self, product):
        n = len(product["print_areas"][0]["placeholders"])
        return lambda size: self.base_cost + (self.extra * (n - 1)) + (300 if size in ("2XL", "3XL") else 0)

    def _build_variants(self, product):
        fn = self._cost(product)
        enabled = {v["id"]: v for v in product.get("variants_in", [])}
        out = []
        for v in make_variants(product["blueprint_id"] * 1000):
            size = v["options"]["size"]
            e = enabled.get(v["id"])
            out.append({"id": v["id"], "cost": fn(size), "price": e["price"] if e else 1999,
                        "is_enabled": bool(e and e["is_enabled"])})
        return out

    def _create(self, body):
        pid = f"p{len(self.products) + 1}"
        p = {"id": pid, "title": body["title"], "blueprint_id": body["blueprint_id"],
             "print_areas": body["print_areas"], "variants_in": body["variants"], "created_at": "2026-12-01T00:00:00+00:00"}
        p["variants"] = self._build_variants(p)
        self.products[pid] = p
        return p

    def _update(self, pid, body):
        p = self.products[pid]
        if "print_areas" in body:
            p["print_areas"] = body["print_areas"]
            p["variants"] = self._build_variants(p)
        if "variants" in body:
            p["variants_in"] = body["variants"]
            for v in p["variants"]:
                m = next(x for x in body["variants"] if x["id"] == v["id"])
                v["price"], v["is_enabled"] = m["price"], m["is_enabled"]
        return p


class TmpRoot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        for mod, attrs in ((catalog, {"CACHE": t / "cc.json"}), (pricing, {"CACHE": t / "mc.json"}),
                           (pipeline, {"PENDING": t / "pending.json", "LOG": t / "log.csv", "OUT": t / "out"}),
                           (designs, {"INBOX": t / "inbox"}), (analyze, {"LOG": t / "log.csv", "REPORTS": t / "rep"})):
            for k, v in attrs.items():
                p = mock.patch.object(mod, k, v)
                p.start()
                self.addCleanup(p.stop)
        (t / "out").mkdir()
        self.t = t
        self.addCleanup(self.tmp.cleanup)
        common._SHOP_CACHE.clear()
        pricing._MEMO.clear()
        common._GEMINI["dead"] = ""
        sleep = mock.patch("time.sleep")
        sleep.start()
        self.addCleanup(sleep.stop)


class PricingTests(unittest.TestCase):
    def test_min_price_meets_targets(self):
        f = pricing.fees()
        for cost, ship in ((8.11, 5), (19.86, 9), (31.29, 8)):
            p = pricing.min_price(cost, ship, f)
            profit = pricing.net_profit(p, cost, ship, f)
            self.assertGreaterEqual(profit, f["min_profit"] - 0.01)
            self.assertGreaterEqual(profit / p * 100, f["min_margin_pct"] - 0.1)

    def test_fees_include_both_etsy_fees(self):
        f = pricing.fees()
        # $50 sale: 6.5% + 6.5% + 2% payoneer + 3% risk = 18% = $9 ; fixed 0.30+0.20
        self.assertAlmostEqual(50 - pricing.net_profit(50, 0, 0, f), 9.5, places=2)

    def test_tax_reduces_profit(self):
        f = pricing.fees()
        a = pricing.net_profit(40, 20, 5, f)
        f["tax_pct"] = 20
        self.assertLess(pricing.net_profit(40, 20, 5, f), a)

    def test_nice_price(self):
        self.assertEqual(pricing.nice_price(45.4), 45.99)
        self.assertEqual(pricing.nice_price(45.995), 46.99)
        self.assertEqual(pricing.nice_price(30.0), 30.99)

    def test_hoodie_viable_and_capped(self):
        m = {"low": 34.99, "typical": 44.0, "high": 58.0}
        d = pricing.decide_price(19.86, 9.0, m, pricing.fees())
        self.assertTrue(d["viable"])
        self.assertLessEqual(d["price"], 58.0)
        self.assertGreaterEqual(d["margin"], 19.9)

    def test_too_expensive_is_not_viable(self):
        m = {"low": 19.99, "typical": 26.0, "high": 34.0}
        d = pricing.decide_price(25.0, 9.0, m, pricing.fees())
        self.assertFalse(d["viable"])
        self.assertIn("market", d["reason"])

    def test_market_research_sanity(self):
        prod = {"key": "tee", "label": "T-Shirt", "market": {"low": 19.99, "typical": 26.0, "high": 34.0}}
        pricing._MEMO.clear()
        with mock.patch.dict(os.environ, {"MARKET_RESEARCH": "true"}), tempfile.TemporaryDirectory() as d, \
                mock.patch.object(pricing, "CACHE", Path(d) / "m.json"):
            with mock.patch.object(common, "gemini_text", return_value='x {"low": 22, "typical": 28, "high": 36} y'):
                rng, src = pricing.market_range(prod, "n")
                self.assertEqual((rng["typical"], src), (28.0, "research"))
            pricing._MEMO.clear()
            with mock.patch.object(pricing, "CACHE", Path(d) / "m2.json"), \
                    mock.patch.object(common, "gemini_text", return_value='{"low": 1, "typical": 2, "high": 3}'):
                rng, src = pricing.market_range(prod, "n")
                self.assertEqual(src, "default")  # bekar numbers ignore


class CatalogTests(TmpRoot):
    def prods(self):
        return {p["key"]: p for p in json.loads(catalog.PRODUCTS_FILE.read_text())["products"]}

    def test_variant_matching(self):
        v = {"title": "Black / XL", "options": {"color": "Black", "size": "XL"}}
        self.assertTrue(catalog.variant_matches(v, ["black"], ["XL"]))
        self.assertFalse(catalog.variant_matches(v, ["White"], ["XL"]))
        self.assertTrue(catalog.variant_matches({"title": "Black / S"}, ["Black"], ["s"]))

    def test_position_aliases(self):
        self.assertEqual(catalog.find_position(["front", "Left Sleeve"], "left_sleeve"), "Left Sleeve")
        self.assertIsNone(catalog.find_position(["front"], "back"))

    def test_resolve_hoodie_and_searches(self):
        fake = FakePrintify()
        with mock.patch.object(common, "printify", fake):
            h = catalog.resolve(self.prods()["hoodie"])
            self.assertEqual((h["blueprint_id"], h["provider_id"]), (77, 99))
            self.assertEqual(len(h["variant_ids"]), 5)  # sirf Black S-2XL
            self.assertEqual(h["shipping_usd"], 8.5)
            self.assertEqual(set(h["positions"]), {"front", "back", "left_sleeve", "right_sleeve"})
            t = catalog.resolve(self.prods()["tee"])  # blueprint_id null -> khud dhoond
            self.assertEqual(t["blueprint_id"], 12)
            s = catalog.resolve(self.prods()["sweatshirt"])
            self.assertEqual(s["blueprint_id"], 49)  # youth/sponge fleece nahi

    def test_wrong_blueprint_id_is_corrected(self):
        fake = FakePrintify()
        prod = dict(self.prods()["hoodie"], blueprint_id=12)  # galat ID (tee)
        with mock.patch.object(common, "printify", fake):
            self.assertEqual(catalog.resolve(prod)["blueprint_id"], 77)

    def test_cache_used(self):
        fake = FakePrintify()
        with mock.patch.object(common, "printify", fake):
            catalog.resolve(self.prods()["hoodie"])
            n = len(fake.calls)
            catalog.resolve(self.prods()["hoodie"])
            self.assertEqual(len(fake.calls), n)


class DesignTests(TmpRoot):
    def test_positions_sizes(self):
        art = Image.new("RGB", (1024, 1024), "white")
        for x in range(300, 700):
            for y in range(300, 700):
                art.putpixel((x, y), (200, 30, 30))
        idea = {"slogan": "Coffee First", "back_text": "Then Everything Else", "sleeve_text": "Brew Crew"}
        f = designs.compose_position("front", idea, art, (3951, 4800), "white")
        self.assertEqual(f.size, (3951, 4800))
        self.assertIsNotNone(f.getbbox())
        b = designs.compose_position("back", idea, art, (3852, 3210), "white")
        self.assertEqual(b.size, (3852, 3210))
        s = designs.compose_position("left_sleeve", idea, art, (1181, 4423), "white")
        self.assertEqual(s.size, (1181, 4423))
        self.assertIsNotNone(s.getbbox())
        self.assertIsNone(designs.compose_position("back", {"slogan": "x"}, art, (100, 100), "white"))

    def test_text_color(self):
        self.assertEqual(designs.text_color_for(["Black"]), "white")
        self.assertEqual(designs.text_color_for(["White"]), "black")


IDEAS = [{"slogan": "Coffee First", "art_prompt": "cup", "back_text": "Then Chaos", "sleeve_text": "Brew",
          "title": "Funny Coffee Lover Gift", "tags": ["coffee", "Coffee", "mug"] + [f"t{i}" for i in range(14)],
          "description": "d" * 50, "pin_title": "p", "pin_description": "q"},
         {"slogan": "", "art_prompt": "x", "title": "bad", "description": "d"}]  # doosra adhoora -> skip


def art_stub(idea):
    im = Image.new("RGBA", (400, 400), (255, 255, 255, 255))
    for x in range(100, 300):
        for y in range(100, 300):
            im.putpixel((x, y), (180, 40, 40, 255))
    return im


class PipelineTests(TmpRoot):
    def run_pipeline(self, fake, **extra_env):
        envs = {"ITEMS_PER_RUN": "1", "PRODUCT_KEYS": "hoodie,tee", "NICHE": "coffee", "AUTO_PUBLISH": "false"}
        envs.update(extra_env)
        with mock.patch.dict(os.environ, envs), mock.patch.object(common, "printify", fake), \
                mock.patch.object(common, "gemini_json", return_value=copy.deepcopy(IDEAS)), \
                mock.patch.object(designs, "build_art", art_stub):
            pipeline.main()

    def rows(self):
        import csv
        with pipeline.LOG.open(encoding="utf-8") as f:
            return list(csv.DictReader(f))

    def test_end_to_end(self):
        fake = FakePrintify()
        self.run_pipeline(fake)
        rows = self.rows()
        self.assertEqual({r["product_key"] for r in rows}, {"hoodie", "tee"})
        hoodie = next(r for r in rows if r["product_key"] == "hoodie")
        self.assertIn(hoodie["status"], ("draft", "published"))
        self.assertEqual(hoodie["positions"], "front+back+left_sleeve+right_sleeve")
        self.assertGreaterEqual(float(hoodie["profit_min"]), 6.0)
        self.assertGreaterEqual(float(hoodie["margin_min"]), 19.9)
        self.assertLessEqual(float(hoodie["price_max"]), 58.0)
        # price update PUT hua aur 3XL/White jaise variants band hain
        prod = fake.products[hoodie["printify_product_id"]]
        enabled = [v for v in prod["variants"] if v["is_enabled"]]
        self.assertGreaterEqual(len(enabled), 4)  # 2XL mehnga ho to band ho sakta hai
        self.assertTrue(all(v["is_enabled"] is False for v in prod["variants"] if v["id"] not in {e["id"] for e in enabled}))
        self.assertTrue(all(v["price"] > v["cost"] + 600 for v in enabled))
        # 4 print areas upload hue
        self.assertEqual(len(prod["print_areas"][0]["placeholders"]), 4)
        self.assertEqual(json.loads(pipeline.PENDING.read_text()), [])  # idea poora hua, pending khali

    def test_extra_prints_dropped_when_too_expensive(self):
        fake = FakePrintify(base_cost=1986, extra_print_cost=1500)  # 3 extra areas = +$45: bekar
        self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertIn(rows[0]["status"], ("skipped_not_viable", "draft"))

    def test_not_viable_product_deleted(self):
        fake = FakePrintify(base_cost=4500)  # cost hi market se zyada
        self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        rows = self.rows()
        self.assertEqual(rows[0]["status"], "skipped_not_viable")
        self.assertEqual(fake.products, {})  # delete ho gaya
        self.assertTrue(any(c[0] == "DELETE" for c in fake.calls))

    def test_auto_publish_only_viable(self):
        fake = FakePrintify(base_cost=811)
        self.run_pipeline(fake, AUTO_PUBLISH="true", PRODUCT_KEYS="tee")
        self.assertEqual(self.rows()[0]["status"], "published")
        self.assertTrue(any(c[1].endswith("/publish.json") for c in fake.calls))

    def stale_cache(self):
        """Purani cache jisme galat variant IDs hain (Printify ne IDs badal diye)."""
        import time as _t
        prod = next(p for p in catalog.all_products() if p["key"] == "hoodie")
        data = {"blueprint_id": 77, "provider_id": 99, "provider_title": "Printify Choice", "variant_ids": [1, 2, 3],
                "all_variant_ids": [1, 2, 3], "shipping_usd": 8.5, "shipping_source": "printify",
                "positions": {"front": ["front", [3951, 4800]], "back": ["back", [3852, 3210]]}}
        catalog.CACHE.write_text(json.dumps({"hoodie": {"sig": catalog._signature(prod), "ts": _t.time(), "data": data}}))

    def test_stale_cache_variant_mismatch_recovers(self):
        self.stale_cache()
        fake = FakePrintify()
        self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        rows = self.rows()
        self.assertIn(rows[0]["status"], ("draft", "published"))
        fresh = json.loads(catalog.CACHE.read_text())["hoodie"]["data"]
        self.assertEqual(len(fresh["variant_ids"]), 5)  # cache theek ho gayi

    def test_include_all_variants_fallback(self):
        fake = FakePrintify()
        fake.require_all = True
        self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        rows = self.rows()
        self.assertIn(rows[0]["status"], ("draft", "published"))
        prod = fake.products[rows[0]["printify_product_id"]]
        self.assertEqual(len([v for v in prod["variants"] if v["is_enabled"]]) >= 4, True)
        self.assertEqual(len(prod["print_areas"][0]["variant_ids"]), 12)

    def test_alternate_provider_when_first_always_fails(self):
        fake = FakePrintify()
        fake.fail_provider = 99
        self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        row = self.rows()[0]
        self.assertIn(row["status"], ("draft", "published"))
        self.assertIn("Some Provider", row["note"])
        self.assertEqual(json.loads(catalog.CACHE.read_text())["hoodie"]["data"]["provider_id"], 5)

    def test_unrecoverable_8251_reports_and_exits(self):
        fake = FakePrintify()
        fake.always_8251 = True
        with mock.patch("builtins.print") as pr:
            with self.assertRaises(SystemExit) as cm:
                self.run_pipeline(fake, PRODUCT_KEYS="hoodie")
        self.assertEqual(cm.exception.code, 1)
        printed = " ".join(str(c.args[0]) for c in pr.call_args_list if c.args)
        self.assertIn("DIAGNOSE", printed)
        self.assertFalse(pipeline.LOG.exists() and self.rows())

    def test_time_budget_stops_new_work(self):
        fake = FakePrintify()
        self.run_pipeline(fake, RUN_BUDGET_MIN="0", PRODUCT_KEYS="tee")
        self.assertFalse(pipeline.LOG.exists())
        self.assertEqual(len(json.loads(pipeline.PENDING.read_text())), 1)  # idea pending raha

    def test_log_header_migration(self):
        pipeline.LOG.write_text("date,slug,title\n2026-01-01,a,b\n", encoding="utf-8")
        self.run_pipeline(FakePrintify(), PRODUCT_KEYS="tee")
        self.assertTrue(list(self.t.glob("products_log_old_*.csv")))
        self.assertEqual(self.rows()[0]["product_key"], "tee")


class AnalyzeTests(TmpRoot):
    def test_rules(self):
        old = "2026-11-01T00:00:00Z"
        draft = {"id": "a", "created_at": old, "external": None}
        self.assertEqual(analyze.diagnose(draft, {}, {}, {}, 50)[0][0], "high")
        live = {"id": "b", "created_at": old, "external": {"id": "111"}}
        etsy = {"111": {"views": 5, "favs": 0, "price": 40}}
        self.assertIn("Traffic", analyze.diagnose(live, etsy, {}, {}, 50)[0][1])
        etsy = {"111": {"views": 300, "favs": 2, "price": 70}}
        txt = " ".join(t for _, t in analyze.diagnose(live, etsy, {}, {}, 50))
        self.assertIn("0 sale", txt)
        self.assertIn("favorites", txt)
        self.assertIn("market", txt)
        bad = analyze.diagnose(live, {}, {"b": {"qty": 1, "bad": 1}}, {}, 50)
        self.assertTrue(any("fulfilment" in t for _, t in bad))

    def test_orders_stats_and_report(self):
        orders = [{"status": "on-hold", "line_items": [{"product_id": "b", "quantity": 2}]},
                  {"status": "fulfilled", "line_items": [{"product_id": "b", "quantity": 1}]}]
        st = analyze.orders_by_product(orders)
        self.assertEqual(st["b"], {"qty": 3, "bad": 1})
        products = [{"id": "a", "title": "T", "created_at": "2026-11-01T00:00:00Z", "external": None}]
        report, rows, counts = analyze.build_report(products, orders, {}, {}, {})
        self.assertIn("live nahi", report)
        self.assertEqual(counts["high"], 1)

    def test_main_writes_report_without_etsy(self):
        fake = mock.Mock(side_effect=lambda m, p, **kw: {"data": [], "last_page": 1})
        with mock.patch.object(common, "printify", fake), mock.patch.object(common, "gemini_text", side_effect=RuntimeError("busy")):
            analyze.main()
        self.assertTrue((analyze.REPORTS / "report_latest.md").exists())


def live_product(pid="L1", ext="777", price=4599, cost=2500, tags=None):
    return {"id": pid, "title": "Funny Coffee Gift | Hoodie", "created_at": "2026-12-01T00:00:00Z",
            "external": {"id": ext}, "tags": tags or ["coffee"] * 1,
            "images": [{"src": "http://img/a.png", "is_default": False}, {"src": "http://img/b.png", "is_default": True}],
            "variants": [{"id": 1, "price": price, "cost": cost, "is_enabled": True},
                         {"id": 2, "price": 1999, "cost": 2500, "is_enabled": False}]}


class FlopTests(TmpRoot):
    def setUp(self):
        super().setUp()
        import flops
        self.flops = flops
        for k, v in (("STATE", self.t / "fs.json"), ("FLOP_LOG", self.t / "fl.csv")):
            p = mock.patch.object(flops, k, v)
            p.start()
            self.addCleanup(p.stop)
        self.fake = mock.Mock(return_value={})
        gj = mock.patch.object(common, "gemini_json", return_value={"title": "Caffeine Addict Coffee Lover Present Idea",
                               "tags": [f"coffee tag {i}" for i in range(13)]})
        gj.start()
        self.addCleanup(gj.stop)
        pp = mock.patch.object(common, "printify", self.fake)
        pp.start()
        self.addCleanup(pp.stop)
        self.defs = {"hoodie": {"label": "Hoodie", "shipping_usd": 8.5}}
        self.logmap = {"L1": {"product_key": "hoodie"}}

    def age(self, pid, days):
        st = json.loads(self.flops.STATE.read_text())
        from datetime import date, timedelta
        st[pid]["stage_date"] = (date.today() - timedelta(days=days)).isoformat()
        self.flops.STATE.write_text(json.dumps(st))

    def run_once(self, products, orders=()):
        return self.flops.process(products, list(orders), self.logmap, self.defs)

    def test_full_lifecycle(self):
        p = live_product()
        self.assertEqual(self.run_once([p]), [])  # pehla din: sirf dekhna shuru
        self.assertEqual(self.run_once([p]), [])  # 5 din se pehle kuch nahi
        self.age("L1", 6)
        a = self.run_once([p])
        self.assertEqual(a[0][1], "retitle")
        put = next(c for c in self.fake.call_args_list if c.args[0] == "PUT")
        self.assertIn("Hoodie", put.kwargs["json"]["title"])
        pub = [c for c in self.fake.call_args_list if c.args[1].endswith("/publish.json")][-1]
        self.assertTrue(pub.kwargs["json"]["title"] and not pub.kwargs["json"]["images"] and not pub.kwargs["json"]["variants"])
        self.assertEqual(self.run_once([p]), [])  # abhi abhi kiya, 5 din ruko
        self.age("L1", 6)
        a = self.run_once([p])
        self.assertEqual(a[0][1], "price_cut")
        put = [c for c in self.fake.call_args_list if c.args[0] == "PUT"][-1]
        new = put.kwargs["json"]["variants"][0]["price"]
        self.assertLess(new, 4599)
        self.assertGreater(new / 100, 25 + 8.5 + 0.5 + 3)  # floor se upar (cost+ship+fees+min profit)
        self.assertFalse(put.kwargs["json"]["variants"][1]["is_enabled"])  # band variant band hi rahe
        self.age("L1", 6)
        a = self.run_once([p])
        self.assertEqual(a[0][1], "retire")
        self.assertTrue(any(c.args[1].endswith("/unpublish.json") for c in self.fake.call_args_list))
        self.age("L1", 30)
        self.assertEqual(self.run_once([p]), [])  # retired ko dobara nahi chhedna
        self.assertEqual(len(list(__import__("csv").DictReader(self.flops.FLOP_LOG.open()))), 3)

    def test_price_floor_respected(self):
        p = live_product(price=3600, cost=2500)  # pehle se floor ke kareeb
        self.run_once([p])
        self.age("L1", 6); self.run_once([p])
        self.age("L1", 6)
        a = self.run_once([p])
        self.assertIn("floor", a[0][2])

    def test_sold_product_never_touched(self):
        p = live_product()
        self.run_once([p])
        self.age("L1", 20)
        orders = [{"status": "fulfilled", "line_items": [{"product_id": "L1", "quantity": 1}]}]
        self.assertEqual(self.run_once([p], orders), [])
        self.assertFalse(any(c.args[0] in ("PUT", "DELETE") for c in self.fake.call_args_list))

    def test_unpublished_draft_ignored(self):
        p = live_product(); p["external"] = None
        self.run_once([p])
        self.assertEqual(json.loads(self.flops.STATE.read_text()), {})

    def test_gemini_failure_keeps_stage(self):
        p = live_product()
        self.run_once([p]); self.age("L1", 6)
        with mock.patch.object(common, "gemini_json", side_effect=RuntimeError("busy")):
            self.assertEqual(self.run_once([p]), [])
        self.assertEqual(json.loads(self.flops.STATE.read_text())["L1"]["stage"], 0)

    def test_orders_fetch_failure_aborts(self):
        with mock.patch.object(analyze, "fetch_products", return_value=[live_product()]), \
                mock.patch.object(analyze, "fetch_orders", side_effect=RuntimeError("down")):
            self.assertEqual(self.flops.main(), [])
        self.assertFalse(any(c.args[0] in ("PUT", "POST", "DELETE") for c in self.fake.call_args_list))


class PinterestTests(TmpRoot):
    def setUp(self):
        super().setUp()
        import pinterest
        self.pin = pinterest
        p = mock.patch.object(pinterest, "STATE", self.t / "pins.json")
        p.start()
        self.addCleanup(p.stop)
        for t in (mock.patch.object(pinterest.time, "sleep"),):
            t.start()
            self.addCleanup(t.stop)

    def test_creates_pins_and_respects_limits(self):
        posts = []

        def fake_post(url, headers=None, json=None, timeout=None, **kw):
            posts.append((url, json))
            r = mock.Mock(); r.status_code = 200; r.json.return_value = {"id": f"pin{len(posts)}"}
            return r

        prods = [live_product("L1", "111"), live_product("L2", "222"), live_product("L3", "333"), live_product("L4", "444")]
        prods[3]["external"] = None  # draft: pin nahi
        env = {"PINTEREST_ENABLED": "true", "PINTEREST_BOARD_ID": "b1", "PINTEREST_ACCESS_TOKEN": "tok", "PINS_PER_RUN": "2"}
        with mock.patch.dict(os.environ, env), mock.patch.object(analyze, "fetch_products", return_value=prods), \
                mock.patch("requests.post", fake_post), mock.patch.object(common, "gemini_json", side_effect=RuntimeError("x")):
            self.assertEqual(self.pin.main(), 2)
            self.assertEqual(self.pin.main(), 1)  # baaki ek hi bacha (14 din repeat rule)
            self.assertEqual(self.pin.main(), 0)
        url, body = posts[0]
        self.assertTrue(url.endswith("/pins"))
        self.assertEqual(body["board_id"], "b1")
        self.assertTrue(body["link"].startswith("https://www.etsy.com/listing/"))
        self.assertEqual(body["media_source"]["url"], "http://img/b.png")  # default mockup pehle

    def test_disabled_by_default_and_missing_token(self):
        with mock.patch.dict(os.environ, {"PINTEREST_ENABLED": "false"}):
            self.assertEqual(self.pin.main(), 0)
        with mock.patch.dict(os.environ, {"PINTEREST_ENABLED": "true", "PINTEREST_BOARD_ID": "b", "PINTEREST_ACCESS_TOKEN": "",
                                          "PINTEREST_REFRESH_TOKEN": ""}):
            self.assertEqual(self.pin.main(), 0)

    def test_token_refresh(self):
        r = mock.Mock(); r.status_code = 200; r.json.return_value = {"access_token": "fresh"}
        with mock.patch.dict(os.environ, {"PINTEREST_REFRESH_TOKEN": "rt", "PINTEREST_APP_ID": "a", "PINTEREST_APP_SECRET": "s"}), \
                mock.patch("requests.post", return_value=r) as post:
            self.assertEqual(self.pin.access_token(), "fresh")
            self.assertEqual(post.call_args.kwargs["data"]["grant_type"], "refresh_token")


class SafetyTests(TmpRoot):
    def test_env_strips_spaces(self):
        with mock.patch.dict(os.environ, {"X_TEST": "  123\n"}):
            self.assertEqual(common.env("X_TEST"), "123")

    def test_wrong_or_missing_shop_id_single_shop_autopicks(self):
        for configured in ("999", ""):
            common._SHOP_CACHE.clear()
            with mock.patch.dict(os.environ, {"PRINTIFY_SHOP_ID": configured}), mock.patch.object(common, "printify", FakePrintify()):
                self.assertEqual(pipeline.check_shop(), "shop1")

    def test_wrong_shop_id_with_many_shops_shows_list(self):
        fake = FakePrintify()
        fake.shops.append({"id": 222, "title": "Second", "sales_channel": "shopify"})
        with mock.patch.dict(os.environ, {"PRINTIFY_SHOP_ID": "999"}), mock.patch.object(common, "printify", fake):
            with self.assertRaises(SystemExit) as cm:
                pipeline.check_shop()
        msg = str(cm.exception)
        self.assertIn("999", msg)
        self.assertIn("shop1 | My Etsy | etsy", msg)
        self.assertIn("222 | Second | shopify", msg)

    def test_find_catalog_shops_output(self):
        import io
        import find_catalog
        buf = io.StringIO()
        with mock.patch.object(find_catalog, "printify", FakePrintify()), mock.patch.object(sys, "argv", ["x", "shops"]), \
                mock.patch("sys.stdout", buf):
            find_catalog.main()
        out = buf.getvalue()
        self.assertIn("ID | Shop Name | Channel", out)
        self.assertIn("shop1 | My Etsy | etsy", out)
        self.assertEqual(common.format_shops([]).startswith("(koi shop nahi"), True)

    def test_token_is_cleaned(self):
        seen = {}

        def fake_request(method, url, headers=None, timeout=None, **kw):
            seen["auth"] = headers["Authorization"]
            return mock.Mock(status_code=200, text="[]", json=lambda: [])

        for raw in ('Bearer abc123 ', '"abc123"\n', "  abc123"):
            with mock.patch.dict(os.environ, {"PRINTIFY_TOKEN": raw}), mock.patch("requests.request", fake_request):
                common.printify("GET", "/shops.json")
            self.assertEqual(seen["auth"], "Bearer abc123")

    def test_404_on_shop_path_has_hint(self):
        r = mock.Mock(status_code=404, text="Not found")
        with mock.patch("requests.request", return_value=r):
            with self.assertRaises(RuntimeError) as cm:
                common.printify("GET", "/shops/1/products.json")
        self.assertIn("PRINTIFY_SHOP_ID", str(cm.exception))

    def test_token_error_hint(self):
        r = mock.Mock(status_code=401, text="bad")
        with mock.patch("requests.request", return_value=r):
            with self.assertRaises(RuntimeError) as cm:
                common.printify("GET", "/shops.json")
        self.assertIn("PRINTIFY_TOKEN", str(cm.exception))

    def test_all_products_failing_exits_nonzero(self):
        fake = FakePrintify()
        orig = fake.__call__
        def broken(method, path, **kw):
            if path == "/uploads/images.json":
                raise RuntimeError("upload down")
            return orig(method, path, **kw)
        with mock.patch.dict(os.environ, {"ITEMS_PER_RUN": "1", "PRODUCT_KEYS": "tee", "NICHE": "c"}), \
                mock.patch.object(common, "printify", broken), \
                mock.patch.object(common, "gemini_json", return_value=copy.deepcopy(IDEAS)), \
                mock.patch.object(designs, "build_art", art_stub):
            with self.assertRaises(SystemExit) as cm:
                pipeline.main()
        self.assertEqual(cm.exception.code, 1)


class GeminiTests(unittest.TestCase):
    def setUp(self):
        common._GEMINI["dead"] = ""
        self.addCleanup(lambda: common._GEMINI.update(dead=""))

    def test_retry_then_fallback_and_no_temperature(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append((url, json))
            r = mock.Mock()
            if len(calls) < 5:
                r.status_code, r.text = 503, "busy"
            else:
                r.status_code = 200
                r.json.return_value = {"candidates": [{"content": {"parts": [{"text": '```json\n[{"a":1}]\n```'}]}}]}
            return r

        with mock.patch("requests.post", fake_post), mock.patch("time.sleep"), \
                mock.patch.dict(os.environ, {"GEMINI_MODEL": "gemini-3.5-flash-lite"}):
            self.assertEqual(common.gemini_json("hi"), [{"a": 1}])
        self.assertIn("gemini-3.5-flash-lite", calls[0][0])
        self.assertIn("gemini-3.1-flash-lite", calls[-1][0])
        for _, body in calls:
            self.assertNotIn("temperature", json.dumps(body))

    def test_daily_quota_stops_immediately_and_stays_off(self):
        calls = []

        def fake_post(url, headers=None, json=None, timeout=None):
            calls.append(url)
            return mock.Mock(status_code=429, text='{"error":{"message":"exceeded","details":[{"quotaId":"GenerateRequestsPerDayPerProjectPerModel-FreeTier"}]}}')

        with mock.patch("requests.post", fake_post), mock.patch("time.sleep") as sl:
            with self.assertRaises(common.GeminiUnavailable):
                common.gemini_text("a")
            self.assertEqual(len(calls), 1)  # ek hi koshish
            sl.assert_not_called()  # intezaar nahi
            with self.assertRaises(common.GeminiUnavailable):
                common.gemini_text("b")
            self.assertEqual(len(calls), 1)  # doosri call network tak gayi hi nahi

    def test_per_minute_429_recovers(self):
        seq = [429, 200]

        def fake_post(url, headers=None, json=None, timeout=None):
            r = mock.Mock(status_code=seq.pop(0), text="rate limit per minute")
            r.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
            return r

        with mock.patch("requests.post", fake_post), mock.patch("time.sleep"):
            self.assertEqual(common.gemini_text("x"), "ok")

    def test_search_tool_unsupported_falls_back(self):
        seen = []

        def fake_post(url, headers=None, json=None, timeout=None):
            seen.append("tools" in json)
            r = mock.Mock()
            if "tools" in json:
                r.status_code, r.text = 400, "tool unsupported"
            else:
                r.status_code = 200
                r.json.return_value = {"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}
            return r

        with mock.patch("requests.post", fake_post), mock.patch("time.sleep"):
            self.assertEqual(common.gemini_text("x", search=True), "ok")
        self.assertEqual(seen, [True, False])


class MarketMemoTests(TmpRoot):
    def test_research_failure_tried_once_per_run_and_cached(self):
        prod = {"key": "tee", "label": "T-Shirt", "market": {"low": 19.99, "typical": 26.0, "high": 34.0}}
        with mock.patch.dict(os.environ, {"MARKET_RESEARCH": "true"}), \
                mock.patch.object(common, "gemini_text", side_effect=common.GeminiUnavailable("quota")) as g:
            for _ in range(5):
                rng, src = pricing.market_range(prod, "coffee")
            self.assertEqual(src, "default")
            self.assertEqual(g.call_count, 1)  # 5 baar poocha, Gemini ek hi baar
            pricing._MEMO.clear()
            pricing.market_range(prod, "coffee")
            self.assertEqual(g.call_count, 1)  # agla run: 1 din tak cache (fail ka cooldown)


class RunAllTests(TmpRoot):
    def test_preflight_bad_token_gives_reason(self):
        import run_all
        r = mock.Mock(status_code=401, text="bad")
        with mock.patch.dict(os.environ, {"PRINTIFY_TOKEN": "12345", "GEMINI_API_KEY": "AIzaX"}), \
                mock.patch("requests.request", return_value=r), mock.patch("builtins.print") as pr:
            self.assertFalse(run_all.preflight())
        printed = " ".join(str(c.args[0]) for c in pr.call_args_list if c.args)
        self.assertIn("PRINTIFY_TOKEN", printed)
        self.assertIn("lambai 5", printed)

    def test_preflight_missing_secrets(self):
        import run_all
        with mock.patch.dict(os.environ, {"PRINTIFY_TOKEN": "", "GEMINI_API_KEY": ""}), mock.patch("builtins.print"):
            self.assertFalse(run_all.preflight())

    def test_preflight_ok(self):
        import run_all
        r = mock.Mock(status_code=200, text="[]", json=lambda: [{"id": 1, "title": "S", "sales_channel": "etsy"}])
        with mock.patch.dict(os.environ, {"PRINTIFY_TOKEN": "eyJ" + "a" * 300, "GEMINI_API_KEY": "AIza" + "b" * 35}), \
                mock.patch("requests.request", return_value=r), mock.patch("builtins.print"):
            self.assertTrue(run_all.preflight())

    def test_save_logs_with_ignored_folder_and_real_remote(self):
        import subprocess
        import run_all
        base = Path(self.tmp.name)
        remote, work = base / "remote.git", base / "work"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True, capture_output=True)
        git = lambda *a: subprocess.run(["git", *a], cwd=work, check=True, capture_output=True)
        git("config", "user.email", "t@t"); git("config", "user.name", "t")
        (work / ".gitignore").write_text("designs_out/\n__pycache__/\n")
        (work / "a.txt").write_text("1")
        git("add", "-A"); git("commit", "-m", "init"); git("branch", "-M", "main"); git("push", "-u", "origin", "main")
        (work / "designs_out").mkdir()
        (work / "designs_out" / "big.png").write_text("x")
        (work / "products_log.csv").write_text("new")
        self.assertTrue(run_all.save_logs(work))
        files = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=work, capture_output=True, text=True).stdout
        self.assertIn("products_log.csv", files)
        self.assertNotIn("designs_out", files)
        remote_files = subprocess.run(["git", "--git-dir", str(remote), "ls-tree", "-r", "--name-only", "main"], capture_output=True, text=True).stdout
        self.assertIn("products_log.csv", remote_files)
        self.assertTrue(run_all.save_logs(work))  # koi change nahi: bhi theek

    def test_save_logs_without_gitignore(self):
        import subprocess
        import run_all
        base = Path(self.tmp.name)
        remote, work = base / "r2.git", base / "w2"
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(remote)], check=True)
        subprocess.run(["git", "clone", "-q", str(remote), str(work)], check=True, capture_output=True)
        git = lambda *a: subprocess.run(["git", *a], cwd=work, check=True, capture_output=True)
        git("config", "user.email", "t@t"); git("config", "user.name", "t")
        (work / "a.txt").write_text("1")
        git("add", "-A"); git("commit", "-m", "init"); git("branch", "-M", "main"); git("push", "-u", "origin", "main")
        (work / "designs_out").mkdir()
        (work / "designs_out" / "big.png").write_text("x")
        (work / "log.csv").write_text("n")
        self.assertTrue(run_all.save_logs(work))
        files = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD"], cwd=work, capture_output=True, text=True).stdout
        self.assertIn("log.csv", files)
        self.assertNotIn("designs_out", files)


class ConfigTests(unittest.TestCase):
    def test_settings_and_workflow(self):
        root = Path(__file__).resolve().parent
        s = (root / "settings.env").read_text()
        self.assertIn("GEMINI_MODEL=gemini-3.5-flash-lite", s)
        self.assertNotIn("gemini-2.5", s)
        run_all_src = (root / "run_all.py").read_text()
        self.assertIn("--rebase", run_all_src)
        for cand in (root / ".github" / "workflows" / "autopilot.yml", root / "autopilot.yml"):
            if cand.exists():
                self.assertIn("python run_all.py", cand.read_text())
        for p in catalog.load_products():
            self.assertIn("market", p)


if __name__ == "__main__":
    unittest.main()
