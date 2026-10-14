import unittest

from fixtures import GROUND_RL, flat_site

from groundmodel.config import EngineConfig
from groundmodel.pipeline import run


class TestCutFillOnAFlatSite(unittest.TestCase):
    """Closed-form checks: 100 x 100 m plot, level ground at RL 100."""

    def setUp(self):
        self.cfg = EngineConfig(cell_size=1.0, ground_source="boreholes")

    def test_volume_is_area_times_depth(self):
        result = run(flat_site(levels=(4.0, 8.0)), self.cfg, sections=0)
        cf = result.cutfill
        self.assertAlmostEqual(cf.excavation_area_m2, 10000.0, places=3)
        self.assertAlmostEqual(cf.total_cut_m3, 10000.0 * 8.0, places=2)
        self.assertAlmostEqual(cf.total_fill_m3, 0.0, places=6)

    def test_lifts_sum_to_the_total(self):
        result = run(flat_site(levels=(4.0, 8.0, 11.0)), self.cfg, sections=0)
        lifts = sum(l.lift_volume_m3 for l in result.cutfill.levels)
        self.assertAlmostEqual(lifts, result.cutfill.total_cut_m3, places=2)

    def test_first_lift_is_the_first_level(self):
        result = run(flat_site(levels=(4.0, 8.0)), self.cfg, sections=0)
        first = result.cutfill.levels[0]
        self.assertAlmostEqual(first.lift_volume_m3, 10000.0 * 4.0, places=2)
        self.assertAlmostEqual(first.cut_volume_m3, 10000.0 * 4.0, places=2)

    def test_material_split_follows_the_logs(self):
        # logs are D_GSS 0-5 m then SDR 5-20 m; excavating 8 m takes all the sand
        result = run(flat_site(levels=(8.0,)), self.cfg, sections=0)
        mats = result.cutfill.materials_m3
        self.assertAlmostEqual(mats["D_GSS"], 10000.0 * 5.0, places=1)
        self.assertAlmostEqual(mats["SDR"], 10000.0 * 3.0, places=1)
        self.assertAlmostEqual(result.cutfill.unclassified_m3, 0.0, places=6)

    def test_material_volumes_sum_to_the_cut(self):
        result = run(flat_site(levels=(3.0, 6.0, 9.0)), self.cfg, sections=0)
        cf = result.cutfill
        total = sum(cf.materials_m3.values()) + cf.unclassified_m3
        self.assertAlmostEqual(total, cf.total_cut_m3, places=1)

    def test_volume_below_the_logged_depth_is_reported_not_guessed(self):
        # bores stop at 20 m; excavate 25 m
        result = run(flat_site(levels=(25.0,)), self.cfg, sections=0)
        self.assertAlmostEqual(result.cutfill.unclassified_m3, 10000.0 * 5.0, places=1)

    def test_water_volume_below_the_table(self):
        site = flat_site(levels=(8.0,), gwl=GROUND_RL - 3.0)
        result = run(site, self.cfg, sections=0)
        self.assertAlmostEqual(result.cutfill.levels[0].below_water_m3, 10000.0 * 5.0, places=1)

    def test_setbacks_shrink_the_excavation(self):
        result = run(flat_site(levels=(5.0,), setback=2.0), self.cfg, sections=0)
        self.assertAlmostEqual(result.cutfill.excavation_area_m2, 96.0 * 96.0, places=1)
        self.assertAlmostEqual(result.cutfill.total_cut_m3, 96.0 * 96.0 * 5.0, places=1)

    def test_fill_when_the_platform_sits_above_ground(self):
        site = flat_site(levels=(4.0,))
        site.basements[0].formation_rl = GROUND_RL + 2.0
        site.basements[0].depth_m = -2.0
        result = run(site, self.cfg, strict=False, sections=0)
        self.assertAlmostEqual(result.cutfill.total_fill_m3, 10000.0 * 2.0, places=2)
        self.assertAlmostEqual(result.cutfill.total_cut_m3, 0.0, places=6)

    def test_bulking_is_applied_per_material(self):
        result = run(flat_site(levels=(8.0,)), self.cfg, sections=0)
        cf, cfg = result.cutfill, self.cfg
        expected = (10000.0 * 5.0 * cfg.bulking_factor("D_GSS")
                    + 10000.0 * 3.0 * cfg.bulking_factor("SDR"))
        self.assertAlmostEqual(cf.total_bulked_m3, expected, places=1)

    def test_grid_refinement_changes_little_on_a_flat_site(self):
        coarse = run(flat_site(levels=(8.0,)), EngineConfig(cell_size=2.0, ground_source="boreholes"), sections=0)
        fine = run(flat_site(levels=(8.0,)), EngineConfig(cell_size=0.5, ground_source="boreholes"), sections=0)
        self.assertAlmostEqual(coarse.cutfill.total_cut_m3, fine.cutfill.total_cut_m3, delta=1.0)


class TestConfidence(unittest.TestCase):
    def test_bands_cover_the_whole_site(self):
        result = run(flat_site(levels=(5.0,)), EngineConfig(cell_size=1.0, ground_source="boreholes"), sections=0)
        conf = result.confidence
        self.assertAlmostEqual(sum(conf.area_m2.values()), result.cutfill.excavation_area_m2, places=3)
        self.assertAlmostEqual(sum(conf.area_fraction().values()), 1.0, places=6)


if __name__ == "__main__":
    unittest.main()
