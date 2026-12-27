#!/usr/bin/env python3
"""python3 marketing/collection-stats/test_collection_stats.py"""
import datetime, os, sys, unittest
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import collection_stats as cs

DAY = datetime.date(2026, 12, 9)


def stone(carats, price, lab="ITLGR", treatment="Unheated and Untreated – No indications of treatment observed", **kw):
    p = {"id": "x", "title": "Ruby", "status": "ACTIVE", "tags": [], "inventory": 1, "published": True,
         "price": price, "carats": carats, "lab": lab, "treatment": treatment}
    p.update(kw)
    return p


class T(unittest.TestCase):
    def test_rounding(self):
        self.assertEqual(cs.round_rupees(3334), 3330)
        self.assertEqual(cs.round_rupees(3335), 3340)
        self.assertEqual(cs.round_rupees(9996), 10000)
        self.assertEqual(cs.round_rupees(135349), 135300)
        self.assertEqual(cs.round_rupees(135350), 135400)

    def test_indian_commas(self):
        self.assertEqual([cs.indian(n) for n in (0, 999, 3000, 45000, 135300, 1353000, 10000000)],
                         ["0", "999", "3,000", "45,000", "1,35,300", "13,53,000", "1,00,00,000"])

    def test_percentile(self):
        v = [1, 2, 3, 4, 5, 6, 7, 8, 9]
        self.assertEqual(cs.percentile(v, .5), 5)
        self.assertEqual(cs.percentile(v, .25), 3)
        self.assertAlmostEqual(cs.percentile([10, 20, 30, 40], .5), 25)

    def test_unheated(self):
        self.assertTrue(cs.is_unheated("Unheated and Untreated – No indications of treatment observed"))
        self.assertTrue(cs.is_unheated("No indication of heating"))
        self.assertFalse(cs.is_unheated("Heated"))
        self.assertFalse(cs.is_unheated(""))

    def test_per_ratti_is_price_over_carats_over_090(self):
        s = cs.compute({"handle": "ruby", "title": "Ruby"}, [stone(4.5, 45000)], DAY)
        self.assertEqual(s["price_min_ct"], 10000)          # 45000 / 4.5
        self.assertEqual(s["price_min_ratti"], 9000)        # 45000 / (4.5 / 0.90) = 45000 / 5 ratti
        self.assertEqual(s["display"]["weight_min_ratti"], "5.0")
        self.assertIsNone(s["price_median_ct"])             # fewer than 8 stones
        self.assertEqual(s["display"]["price_median_ct"], "")

    def test_collection(self):
        ps = [stone(1 + i, 10000 * (1 + i), lab="IGITL" if i < 2 else "ITLGR") for i in range(8)]
        ps[0]["treatment"] = "Heated"
        ps += [stone(2, 5, inventory=0), stone(2, 5, status="DRAFT"), stone(2, 5, published=False),
               stone(2, 5, tags=["fee-product"]), stone(2, 5, title="Ruby Strand")]
        s = cs.compute({"handle": "ruby", "title": "Ruby"}, ps, DAY)
        self.assertEqual(s["stock_count"], 8)
        self.assertEqual(s["labs"], ["ITLGR", "IGITL"])     # most used first
        self.assertEqual(s["pct_unheated"], 88)
        self.assertEqual((s["weight_min_ct"], s["weight_max_ct"]), (1, 8))
        self.assertEqual(s["price_median_ct"], 10000)
        self.assertEqual(s["updated"], "2026-12-09")
        self.assertEqual(s["display"]["updated"], "9 Dec 2026")
        self.assertEqual(s["display"]["labs"], "ITLGR and IGITL")

    def test_strands_count_on_strand_pages_only(self):
        ps = [stone(2, 5000, title="Ruby Strand")]
        self.assertEqual(cs.compute({"handle": "ruby", "title": "Ruby"}, ps, DAY)["stock_count"], 0)
        self.assertEqual(cs.compute({"handle": "strand-edit", "title": "Strand Edit"}, ps, DAY)["stock_count"], 1)

    def test_price_limits_of_sanctum_and_sacred_essentials(self):
        ps = [stone(2, 40000), stone(2, 2000000)]
        self.assertEqual(cs.compute({"handle": "sanctum", "title": "Sanctum"}, ps, DAY)["stock_count"], 1)
        self.assertEqual(cs.compute({"handle": "sacred-essentials", "title": "S"}, ps, DAY)["stock_count"], 1)

    def test_empty_collection(self):
        self.assertEqual(cs.compute({"handle": "x", "title": "X"}, [], DAY), {"stock_count": 0, "updated": "2026-12-09"})

    def test_stone_without_weight_counts_but_has_no_per_carat_price(self):
        s = cs.compute({"handle": "x", "title": "X"}, [stone(0, 5000)], DAY)
        self.assertEqual(s["stock_count"], 1)
        self.assertIsNone(s["price_min_ct"])
        self.assertEqual(s["display"]["price_min_ratti"], "")


if __name__ == "__main__":
    unittest.main()
