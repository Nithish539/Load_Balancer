import unittest

import numpy as np
from fixtures import GROUND_RL, flat_site

from groundmodel.config import EngineConfig
from groundmodel.core.levels import resolve_levels
from groundmodel.pipeline import run

CFG = EngineConfig(cell_size=1.0, ground_source="boreholes")


class TestLevelReference(unittest.TestCase):
    """Levels entered against a road level, not the mean-ground datum."""

    def test_road_level_moves_the_formations(self):
        site = flat_site(levels=(3.0, 6.0))
        site.project.road_rl = GROUND_RL + 4.0
        resolve_levels(site, level_reference="road")
        self.assertAlmostEqual(site.basements[0].formation_rl, GROUND_RL + 1.0)
        self.assertAlmostEqual(site.basements[1].formation_rl, GROUND_RL - 2.0)
        self.assertEqual(site.basements[0].reference, "road")

    def test_a_level_above_ground_is_a_platform_not_an_excavation(self):
        site = flat_site(levels=(3.0, 6.0))
        site.project.road_rl = GROUND_RL + 4.0          # B1 lands 1 m above ground
        result = run(site, CFG, road_rl=GROUND_RL + 4.0, level_reference="road", sections=0)
        b1, b2 = result.cutfill.levels
        self.assertIn("above ground", b1.character)
        self.assertAlmostEqual(b1.lift_volume_m3, 0.0, places=6)
        self.assertAlmostEqual(b1.area_in_cut_m2, 0.0, places=6)
        self.assertAlmostEqual(b1.fill_volume_m3, 10000.0 * 1.0, places=2)
        # the excavation is only what sits below ground
        self.assertAlmostEqual(b2.lift_volume_m3, 10000.0 * 2.0, places=2)
        self.assertAlmostEqual(result.cutfill.total_cut_m3, 10000.0 * 2.0, places=2)

    def test_absolute_levels_are_left_alone(self):
        site = flat_site(levels=(3.0,))
        site.basements[0].reference = "absolute"
        original = site.basements[0].formation_rl
        resolve_levels(site, road_rl=GROUND_RL + 10)
        self.assertAlmostEqual(site.basements[0].formation_rl, original)

    def test_character_of_an_ordinary_level(self):
        result = run(flat_site(levels=(4.0,)), CFG, sections=0)
        self.assertEqual(result.cutfill.levels[0].character, "full excavation")


class TestGridVolumes(unittest.TestCase):
    """Block-by-block volumes must agree with the site totals."""

    def setUp(self):
        self.result = run(flat_site(levels=(3.0, 6.0), setback=2.0), CFG, sections=0)
        self.gv = self.result.grid_volumes

    def test_grid_covers_the_plot_not_just_the_excavation(self):
        self.assertEqual(int(self.gv.plot_mask.sum()), 100 * 100)
        self.assertEqual(int(self.gv.excavation_mask.sum()), 96 * 96)

    def test_level_totals_match_the_cut_fill_engine(self):
        for lg, level in zip(self.gv.levels, self.result.cutfill.levels):
            totals = lg.totals(self.gv.excavation_mask, self.gv.cell_area)
            for code, volume in level.materials_m3.items():
                self.assertAlmostEqual(totals[code], volume, places=3)

    def test_summary_total_equals_the_site_cut(self):
        df = self.gv.summary_table(CFG)
        total_row = df[df["Level"] == "TOTAL"].iloc[0]
        self.assertAlmostEqual(float(total_row["Lift total (m³)"]),
                               round(self.result.cutfill.total_cut_m3, 1), places=1)

    def test_one_block_is_one_cubic_metre_per_metre_of_depth(self):
        lg = self.gv.levels[0]
        table = self.gv.level_table(lg)
        row = table.iloc[0]
        self.assertAlmostEqual(row["lift_m3"], row["lift_thickness_m"], places=3)

    def test_plot_profile_covers_every_block(self):
        table = self.gv.profile_table()
        self.assertEqual(len(table), 100 * 100)
        self.assertEqual(int(table["in_excavation"].sum()), 96 * 96)

    def test_profile_thickness_matches_the_logs(self):
        # logs are D_GSS 0-5 m and SDR 5-20 m everywhere
        table = self.gv.profile_table()
        self.assertAlmostEqual(table["D_GSS_m3"].mean(), 5.0, places=3)
        self.assertAlmostEqual(table["SDR_m3"].mean(), 15.0, places=3)

    def test_lift_thickness_never_exceeds_the_spacing_between_levels(self):
        for lg in self.gv.levels:
            self.assertLessEqual(float(np.max(lg.lift_thickness[self.gv.excavation_mask])), 3.0 + 1e-9)


if __name__ == "__main__":
    unittest.main()


class TestBlockTable(unittest.TestCase):
    """Tab 2 of the volume report: the same columns, block by block."""

    def setUp(self):
        self.result = run(flat_site(levels=(3.0, 6.0), setback=2.0), CFG, sections=0)
        self.gv = self.result.grid_volumes
        self.summary = self.gv.summary_table(CFG)
        self.blocks = self.gv.block_table(CFG)

    def test_one_row_per_block_per_level(self):
        self.assertEqual(len(self.blocks), 96 * 96 * 2)

    def test_columns_mirror_the_summary_tab(self):
        soil_cols = [c for c in self.summary.columns if c.endswith("(m³)") and c != "Lift total (m³)"]
        for col in soil_cols:
            self.assertIn(col, self.blocks.columns)
        for col in ("Level", "X", "Y", "Ground RL (m)", "Formation RL (m)", "Cut depth (m)", "Lift total (m³)"):
            self.assertIn(col, self.blocks.columns)

    def test_block_rows_sum_to_the_summary(self):
        for _, row in self.summary[self.summary["Level"] != "TOTAL"].iterrows():
            rows = self.blocks[self.blocks["Level"] == row["Level"]]
            for col in self.summary.columns:
                if col.endswith("(m³)") and col in rows.columns:
                    self.assertAlmostEqual(rows[col].sum(), row[col], delta=0.5)

    def test_a_block_row_is_internally_consistent(self):
        row = self.blocks.iloc[0]
        soils = [c for c in self.blocks.columns if c.endswith("(m³)") and c != "Lift total (m³)"]
        self.assertAlmostEqual(sum(row[c] for c in soils), row["Lift total (m³)"], places=2)
        self.assertAlmostEqual(row["Lift total (m³)"], row["Lift thickness (m)"], places=2)


class TestNoSoilInvestigation(unittest.TestCase):
    """With the UI flag off, the whole plot is one material — Earthwork."""

    def setUp(self):
        self.site = flat_site(levels=(4.0, 8.0))
        self.site.soil_investigation_available = False
        for b in self.site.bores:
            b.layers = []                       # nothing logged, nothing needed
        self.result = run(self.site, CFG, sections=0)

    def test_it_runs_without_any_logs(self):
        self.assertEqual([i.message for i in self.result.issues if i.severity == "blocker"], [])

    def test_every_cubic_metre_is_earthwork(self):
        cf = self.result.cutfill
        self.assertAlmostEqual(cf.materials_m3["EARTHWORK"], 10000.0 * 8.0, places=1)
        self.assertEqual(list(cf.materials_m3), ["EARTHWORK"])
        self.assertAlmostEqual(cf.unclassified_m3, 0.0, places=6)

    def test_the_assumption_is_stated_in_the_run(self):
        self.assertTrue(any("Earthwork" in n for n in self.result.model.notes))
        self.assertTrue(any("Earthwork" in a for a in self.result.cutfill.assumptions))

    def test_the_grid_reports_it_too(self):
        df = self.result.grid_volumes.summary_table(CFG)
        col = next(c for c in df.columns if c.startswith("Earthwork"))
        total = df[df["Level"] == "TOTAL"].iloc[0][col]
        self.assertAlmostEqual(float(total), 10000.0 * 8.0, delta=1.0)


class TestExcavationLineFromDrawing(unittest.TestCase):
    """When the DXF carries its own excavation line, setbacks are not applied."""

    def test_the_drawing_line_wins_over_the_setbacks(self):
        site = flat_site(levels=(5.0,), setback=2.0)
        site.survey.excavation_boundary = [(20.0, 20.0), (80.0, 20.0), (80.0, 80.0), (20.0, 80.0)]
        site.survey.excavation_source = "drawing"
        site.survey.excavation_layer = "EXCAVATION-LINE"
        result = run(site, CFG, sections=0)
        self.assertAlmostEqual(result.cutfill.excavation_area_m2, 60.0 * 60.0, places=1)
        self.assertAlmostEqual(result.cutfill.total_cut_m3, 60.0 * 60.0 * 5.0, places=1)

    def test_not_excavated_is_the_rest_of_the_plot(self):
        site = flat_site(levels=(5.0,), setback=2.0)
        site.survey.excavation_boundary = [(20.0, 20.0), (80.0, 20.0), (80.0, 80.0), (20.0, 80.0)]
        site.survey.excavation_source = "drawing"
        result = run(site, CFG, sections=0)
        summary = result.summary()
        self.assertAlmostEqual(summary["areas"]["notExcavatedM2"], 10000.0 - 3600.0, places=1)
