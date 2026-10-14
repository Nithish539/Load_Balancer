"""The three volume methods agree with closed-form answers and with each other."""
import unittest

from fixtures import GROUND_RL, flat_site

from groundmodel.config import EngineConfig
from groundmodel.core.methods import METHODS, MethodOptions, calculate
from groundmodel.examples import build_payload
from groundmodel.io.payload import site_from_payload
from groundmodel.models import Setbacks


class TestMethodsOnAFlatSite(unittest.TestCase):
    """100 x 100 m plot, level ground at RL 100, dug to RL 92: 80 000 m³ by any method."""

    def setUp(self):
        self.cfg = EngineConfig(cell_size=1.0, ground_source="boreholes")
        self.site = flat_site(levels=(4.0, 8.0))
        self.site.project.frl = GROUND_RL - 8.0

    def test_every_method_returns_area_times_depth(self):
        res = calculate(self.site, self.cfg)
        self.assertEqual([m["method"] for m in res["methods"]], list(METHODS))
        for m in res["methods"]:
            self.assertAlmostEqual(m["totalCutM3"], 80000.0, delta=80000.0 * 0.002, msg=m["method"])
            self.assertAlmostEqual(m["excavation"]["areaM2"], 10000.0, places=2)
            self.assertAlmostEqual(m["totalFillM3"], 0.0, places=3)

    def test_material_split_sums_to_the_total(self):
        res = calculate(self.site, self.cfg)
        for m in res["methods"]:
            by = m["excavation"]["byMaterialM3"]
            self.assertAlmostEqual(sum(by.values()), m["totalCutM3"], delta=1.0, msg=m["method"])
            # logs: 5 m dense gravelly sand over SDR -> 50 000 sand, 30 000 SDR
            self.assertAlmostEqual(by["D_GSS"], 50000.0, delta=50000.0 * 0.01, msg=m["method"])
            self.assertAlmostEqual(by["SDR"], 30000.0, delta=30000.0 * 0.01, msg=m["method"])

    def test_working_strip_is_working_area_minus_excavation(self):
        # excavation boundary = plot − 10 m; working area = excavation + 5 m OUTWARD (still 5 m inside the plot)
        from groundmodel.core.geometry import offset_polygon
        self.site.setbacks = Setbacks(10.0, 10.0, 10.0, 10.0)
        self.site.working_setbacks = Setbacks(5.0, 5.0, 5.0, 5.0)
        self.site.survey.excavation_boundary = offset_polygon(self.site.survey.boundary, 10, 10, 10, 10)
        self.site.survey.working_area_boundary = offset_polygon(self.site.survey.excavation_boundary, 5, 5, 5, 5, outward=True)
        res = calculate(self.site, self.cfg)
        self.assertAlmostEqual(res["areas"]["excavationM2"], 80.0 * 80.0, places=2)
        self.assertAlmostEqual(res["areas"]["workingAreaM2"], 90.0 * 90.0, places=2)
        self.assertAlmostEqual(res["areas"]["workingStripM2"], 8100.0 - 6400.0, places=2)
        self.assertAlmostEqual(res["areas"]["notExcavatedM2"], 10000.0 - 8100.0, places=2)
        for m in res["methods"]:
            strip = m["workingStrip"]["cutM3"]
            self.assertAlmostEqual(strip, m["workingArea"]["cutM3"] - m["excavation"]["cutM3"], places=6)
            self.assertAlmostEqual(strip, 1700.0 * 8.0, delta=1700.0 * 8.0 * 0.01, msg=m["method"])
            self.assertAlmostEqual(m["totalCutM3"], m["workingArea"]["cutM3"], places=6)   # the whole dig

    def test_only_requested_methods_run(self):
        res = calculate(self.site, self.cfg, methods=["simpson", "bogus"])
        self.assertEqual([m["method"] for m in res["methods"]], ["simpson"])
        self.assertEqual(res["ignoredMethods"], ["bogus"])

    def test_simpson_fits_an_even_interval_count(self):
        res = calculate(self.site, self.cfg, methods=["simpson"],
                        options={"sectionSpacingM": 7.0, "sectionAxis": "y"})
        d = res["methods"][0]["detail"]
        self.assertEqual(d["axis"], "y")
        self.assertEqual(d["intervals"] % 2, 0)
        self.assertLessEqual(d["spacingM"], 7.0)
        self.assertAlmostEqual(d["spacingM"] * d["intervals"], 100.0, places=6)
        self.assertAlmostEqual(res["methods"][0]["totalCutM3"], 80000.0, delta=80000.0 * 0.005)


class TestMethodsOnTheExampleSite(unittest.TestCase):
    """SITE-A with real contours: the methods should land within a few percent of each other."""

    def test_methods_agree_on_undulating_ground(self):
        payload = build_payload(include_contours=True)
        site = site_from_payload(payload)
        site.project.frl = site.deepest_formation_rl()
        res = calculate(site, EngineConfig(cell_size=1.0), options=MethodOptions(section_spacing_m=5.0))
        totals = {m["method"]: m["totalCutM3"] for m in res["methods"]}
        self.assertEqual(set(totals), set(METHODS))
        self.assertGreater(min(totals.values()), 0.0)
        self.assertLess(res["comparison"]["spreadPct"], 3.0, totals)
        self.assertTrue(res["soilInvestigationUsed"])
        for m in res["methods"]:
            by = m["workingArea"]["byMaterialM3"]
            self.assertAlmostEqual(sum(by.values()), m["totalCutM3"], delta=m["totalCutM3"] * 0.002, msg=m["method"])

    def test_without_investigation_everything_is_earthwork(self):
        payload = build_payload(include_contours=True)
        payload["soilInvestigation"] = {"available": False, "assumedSoilType": "EARTHWORK"}
        site = site_from_payload(payload)
        site.project.frl = site.deepest_formation_rl()
        res = calculate(site, EngineConfig(cell_size=1.0), methods=["average", "surface"])
        self.assertFalse(res["soilInvestigationUsed"])
        for m in res["methods"]:
            by = m["excavation"]["byMaterialM3"]
            self.assertEqual([c for c, v in by.items() if v > 1.0], ["EARTHWORK"], m["method"])


if __name__ == "__main__":
    unittest.main()
