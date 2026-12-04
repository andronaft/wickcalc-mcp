"""Control values from the WickCalc app's own tests (test/calc_test.dart) and the published examples they cite
(docs/SOURCES.md), through the MCP client the way ChatGPT or Claude would call the tools.
Run: python -m unittest discover tests"""
import asyncio
import unittest

from wickcalc_mcp import core as c

OZ = c.GRAMS_PER["oz"]


def call(tool, args):
    from mcp import Client

    from wickcalc_mcp import server

    async def run():
        async with Client(server.server) as client:
            return await client.call_tool(tool, args)

    r = asyncio.run(run())
    return (not r.is_error, r.structured_content if not r.is_error else r.content[0].text)


class Core(unittest.TestCase):
    def test_veda_oils_example(self):
        # calc_test 'wax and fragrance': 100 g of water at 0.86 and 10% of wax → 78.2 g wax (Veda Oils).
        b = c.batch(c.fill_from_water(100, 0.86), 1, 10)
        self.assertAlmostEqual(b.fill_per_candle, 86, places=9)
        self.assertAlmostEqual(b.wax_per_candle, 78.18, delta=0.01)
        self.assertAlmostEqual(b.fragrance_per_candle, 7.82, delta=0.01)

    def test_batch_totals_and_empty(self):
        # calc_test: 'batch totals multiply by count and add the spill extra'; 'empty or negative inputs give zero'.
        b = c.batch(200, 12, 8, extra_pct=5)
        self.assertAlmostEqual(b.total_fill, 200 * 12 * 1.05, places=9)
        self.assertAlmostEqual(b.total_fragrance / b.total_wax, 0.08, places=9)
        e = c.batch(-5, 0, 8)
        self.assertEqual((e.total_wax, e.total_fragrance), (0, 0))

    def test_round_up_99(self):
        # calc_test 'round up to .99'.
        for x, want in ((23.40, 23.99), (23.99, 23.99), (24.00, 24.99), (0.5, 0.99), (0, 0)):
            self.assertEqual(c.round_up_99(x), want, x)

    def test_blend_split(self):
        # calc_test 'a blended oil and an additive take their share without changing the fill'.
        b = c.batch(216, 10, 8)
        s = c.split_pour(b.total_wax, b.total_fragrance,
                         [c.Addition("oil", 40, 0.05), c.Addition("additive", 3, 0.02)])
        self.assertAlmostEqual(s.oil, 96, places=9)
        self.assertAlmostEqual(s.additions[0], 64, places=9)
        self.assertAlmostEqual(s.wax, 1940, places=9)
        self.assertAlmostEqual(s.additions[1], 60, places=9)

    def test_wick_advice(self):
        # calc_test group 'wick advice' (CandleScience burn test guide).
        good = c.Burn(pool="full")
        tall = c.Burn(flame="tall")
        sooty = c.Burn(issues=frozenset({"soot"}))
        self.assertEqual(c.wick_advice([]), "start")
        self.assertEqual(c.wick_advice([good, good]), "keep_burning")
        self.assertEqual(c.wick_advice([tall]), "trim_and_retry")
        self.assertEqual(c.wick_advice([tall, good]), "keep_burning")
        self.assertEqual(c.wick_advice([tall, tall]), "wick_down")
        self.assertEqual(c.wick_advice([sooty, good, sooty]), "wick_down")
        self.assertEqual(c.wick_advice([good, good, good, c.Burn(pool="almost")]), "wick_up")
        self.assertEqual(c.wick_advice([good] * 4), "looks_right")


class Tools(unittest.TestCase):
    def test_makers_math_8_fl_oz(self):
        # calc_test: an 8 fl oz water fill holds about 6.88 oz of wax at 0.86 (Makers Math).
        ok, r = call("calculate_candle_wax", {"water_weight": 8, "unit": "oz", "fragrance_percent": 0})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["fill_per_candle"], 6.88, delta=0.005)
        self.assertNotIn("google_play", {k for k, v in r["more"].items() if v})
        self.assertIn("utm_source=mcp", r["more"]["web_calculator"])

    def test_northwood_total_basis(self):
        # calc_test: 10 oz of water at 0.85 and 10% of the total → 7.65 oz wax, 0.85 oz oil (Northwood).
        ok, r = call("calculate_candle_wax", {"water_weight": 10, "unit": "oz", "wax_factor": 0.85,
                                              "fragrance_percent": 10, "fragrance_basis": "total"})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["wax_per_candle"], 7.65, delta=0.005)
        self.assertAlmostEqual(r["fragrance_per_candle"], 0.85, delta=0.005)
        self.assertAlmostEqual(r["load_percent_of_candle"], 10, delta=0.01)

    def test_round_jar_and_batch(self):
        # calc_test 'jar volume from inside size': 3 in × 3 in round jar = 347.5 ml.
        ok, r = call("calculate_candle_wax", {"size_from": "round_jar", "inside_diameter": 3, "fill_height": 3,
                                              "candle_count": 12, "extra_percent": 5, "unit": "g",
                                              "fragrance_percent": 8, "wax_on_hand": 4000})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["jar_volume_ml"], 347.5, delta=0.1)
        fill = 347.5 * 0.86
        self.assertAlmostEqual(r["total_fill"], fill * 12 * 1.05, delta=1)
        self.assertEqual(r["full_melt_pool_hours"], 3)
        self.assertEqual(r["candles_from_wax_on_hand"], int(4000 // (fill / 1.08 * 1.05)))

    def test_fragrance_load(self):
        # calc_test 'load conversions': 10 % of wax = 9.0909 % of the candle; 1 oz per pound = 6.25 %.
        ok, r = call("convert_fragrance_load", {"load_percent": 10})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["percent_of_candle"], 9.09, delta=0.005)
        ok, r = call("convert_fragrance_load", {"fragrance_weight": 1, "wax_weight": 16})
        self.assertAlmostEqual(r["percent_of_wax"], 6.25, places=6)
        self.assertAlmostEqual(r["percent_of_candle"], 100 / 17, delta=0.005)
        self.assertAlmostEqual(r["oz_per_lb_of_wax"], 1, places=6)
        ok, r = call("convert_fragrance_load", {"load_percent": 12, "basis": "total"})
        self.assertTrue(r["over_typical_max"])  # 12 % of the candle = 13.6 % of the wax

    def test_cost(self):
        # calc_test 'cost per candle adds pour, parts, packaging, labor and overhead'.
        ok, r = call("estimate_candle_cost", {
            "fill_per_candle": 200, "weight_unit": "g", "candle_count": 10, "fragrance_percent": 10,
            "wax_pack_price": 50, "wax_pack_weight": 5000, "fragrance_pack_price": 20, "fragrance_pack_weight": 500,
            "pack_unit": "g", "jar": 1.5, "wick_each": 0.2, "wicks_per_candle": 2, "label": 0.3, "lid": 0.5,
            "packaging": 0.7, "labor_hours": 2, "hourly_rate": 15, "overhead_percent": 10})
        self.assertTrue(ok, r)
        wax, fo = 200 / 1.1, 200 - 200 / 1.1
        pour = wax * 0.01 + fo * 0.04
        self.assertAlmostEqual(r["materials"], pour + 1.9, delta=0.005)
        self.assertAlmostEqual(r["packaging"], 1.5, delta=0.005)
        self.assertAlmostEqual(r["labor"], 3, delta=0.005)
        self.assertAlmostEqual(r["per_candle"], (pour + 1.9 + 1.5) * 1.1 + 3, delta=0.005)

    def test_cost_blend(self):
        # calc_test: per candle 194 g wax × 0.01 + 9.6 g oil × 0.06 + 6.4 g × 0.05 + 6 g × 0.02.
        ok, r = call("estimate_candle_cost", {
            "fill_per_candle": 216, "weight_unit": "g", "candle_count": 10, "fragrance_percent": 8,
            "wax_pack_price": 10, "wax_pack_weight": 1, "fragrance_pack_price": 30, "fragrance_pack_weight": 0.5,
            "pack_unit": "kg", "additions": [{"kind": "oil", "percent": 40, "price_per_unit_weight": 0.05},
                                             {"kind": "additive", "percent": 3, "price_per_unit_weight": 0.02}]})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["materials"], 1.94 + 0.576 + 0.32 + 0.12, delta=0.005)

    def test_etsy_price(self):
        # calc_test 'Etsy price keeps the margin after US fees': (10 + 0.25 + 0.20) / (1 − 0.065 − 0.03 − 0.40).
        ok, r = call("price_candle_for_profit", {"candle_cost": 10, "margin_percent": 40, "channels": ["etsy"]})
        self.assertTrue(ok, r)
        e = r["channels"][0]
        self.assertAlmostEqual(e["price_for_margin"], 10.45 / 0.505, delta=0.005)
        self.assertEqual(e["price_rounded_99"], 20.99)
        self.assertGreaterEqual(e["at_rounded_price"]["margin_percent"], 40)

    def test_craftybase_fees(self):
        # calc_test 'US Etsy fees match the published worked examples' (Craftybase 2026): $100 → $9.95 fees,
        # $90.05 deposit.
        ok, r = call("price_candle_for_profit", {"candle_cost": 0, "your_price": 100, "channels": ["etsy"]})
        self.assertTrue(ok, r)
        mine = r["channels"][0]["at_your_price"]
        self.assertAlmostEqual(mine["fees"], 9.95, places=6)
        self.assertAlmostEqual(mine["payout"], 90.05, places=6)

    def test_market_wholesale_and_impossible(self):
        # calc_test 'market price spreads the booth fee', 'wholesale price is cost over one minus margin',
        # 'an impossible margin returns null'.
        ok, r = call("price_candle_for_profit", {"candle_cost": 6, "margin_percent": 50, "booth_fee": 60,
                                                 "expected_sales": 30, "channels": ["market"]})
        self.assertTrue(ok, r)
        self.assertAlmostEqual(r["channels"][0]["price_for_margin"], (6 + 0.15 + 2) / (1 - 0.026 - 0.5), delta=0.005)
        ok, r = call("price_candle_for_profit", {"candle_cost": 6, "margin_percent": 40, "channels": ["wholesale"]})
        self.assertAlmostEqual(r["channels"][0]["price_for_margin"], 10, places=6)
        self.assertAlmostEqual(r["shop_shelf_price"], 20, places=6)
        ok, r = call("price_candle_for_profit", {"candle_cost": 10, "margin_percent": 95, "channels": ["etsy"],
                                                 "your_price": 5})
        self.assertIsNone(r["channels"][0]["price_for_margin"])
        self.assertTrue(any("lose money" in w for w in r["warnings"]))

    def test_uk_preset_and_vat(self):
        # calc_test 'offsite ads and the UK regulatory fee': UK = 6.5 + 4 + 0.32 %; VAT at 20 % is a sixth.
        ok, r = call("price_candle_for_profit", {"candle_cost": 10, "currency": "£", "etsy_shop_country": "GB",
                                                 "vat_country": "GB", "channels": ["etsy"], "your_price": 30})
        self.assertTrue(ok, r)
        f = r["etsy_fees_used"]
        self.assertEqual((f["preset"], f["processing_fixed"], f["listing_fee"]), ("uk", 0.2, 0.15))
        self.assertAlmostEqual(r["channels"][0]["at_your_price"]["vat"], 5, places=6)
        ok, ads = call("price_candle_for_profit", {"candle_cost": 10, "channels": ["etsy"], "offsite_ads_percent": 15})
        ok, base = call("price_candle_for_profit", {"candle_cost": 10, "channels": ["etsy"]})
        self.assertGreater(ads["channels"][0]["price_for_margin"], base["channels"][0]["price_for_margin"])

    def test_wick_tool(self):
        good = {"melt_pool": "full"}
        ok, r = call("advise_wick_from_burn_tests", {"burns": [good, good, good, {"melt_pool": "almost"}],
                                                     "jar_diameter": 8, "length_unit": "cm",
                                                     "weight_before": 300, "weight_now": 260, "hours_burned": 8,
                                                     "fill_weight": 240, "weight_unit": "g"})
        self.assertTrue(ok, r)
        self.assertEqual(r["advice"], "wick_up")
        self.assertEqual(r["full_melt_pool_hours"], 3)  # 80 mm = 3.15 in → 3 h
        self.assertAlmostEqual(r["burn_rate_per_hour"], 5, places=6)
        self.assertAlmostEqual(r["burn_time_hours"], 48, places=6)

    def test_limits(self):
        for args in ({"water_weight": float("inf")}, {"water_weight": float("nan")}, {"water_weight": 1e12},
                     {"water_weight": 8, "wax_factor": 2}, {"water_weight": 8, "candle_count": 10**9}):
            ok, _ = call("calculate_candle_wax", args)
            self.assertFalse(ok, args)
        ok, msg = call("calculate_candle_wax", {"size_from": "round_jar"})
        self.assertFalse(ok)
        self.assertIn("inside_diameter", msg)  # the reason reaches the model, not just "Error executing tool"
        ok, msg = call("convert_fragrance_load", {})
        self.assertFalse(ok)
        self.assertIn("load_percent", msg)
        ok, _ = call("price_candle_for_profit", {"candle_cost": 1e20})
        self.assertFalse(ok)
        ok, _ = call("price_candle_for_profit", {"candle_cost": 5, "channels": []})
        self.assertFalse(ok)
        ok, _ = call("advise_wick_from_burn_tests", {"burns": [{"melt_pool": "full"}] * 100})
        self.assertFalse(ok)
        ok, _ = call("estimate_candle_cost", {"fill_per_candle": 200, "additions": [
            {"kind": "oil", "percent": 1}] * 50})
        self.assertFalse(ok)


if __name__ == "__main__":
    unittest.main()
