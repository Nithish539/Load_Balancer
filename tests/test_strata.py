import unittest

from groundmodel.config import EngineConfig
from groundmodel.core.strata import build_columns, normalise_code
from groundmodel.models import BorePoint, SoilLayer


class TestClassification(unittest.TestCase):
    cfg = EngineConfig()

    def test_the_ui_classes_map_through(self):
        for code in ("FILL", "MD_GSS", "D_GSS", "CWR", "SDR", "MWR", "SWR"):
            self.assertEqual(normalise_code(SoilLayer(0, 1, code), self.cfg.type_map), code)
        # the full wordings the log offers resolve too
        self.assertEqual(normalise_code(SoilLayer(0, 1, "Severely Disintegrated rock (SDR)"), self.cfg.type_map), "SDR")
        self.assertEqual(normalise_code(SoilLayer(0, 1, "Medium dense gravelly sand with silt"), self.cfg.type_map), "MD_GSS")

    def test_soil_soft_rock_hard_rock_earthwork_are_classes_of_their_own(self):
        for code in ("SOIL", "SOFT_ROCK", "HARD_ROCK", "EARTHWORK"):
            self.assertEqual(normalise_code(SoilLayer(0, 1, code), self.cfg.type_map), code)
        self.assertEqual(normalise_code(SoilLayer(0, 1, "Soft Rock"), self.cfg.type_map), "SOFT_ROCK")
        self.assertEqual(normalise_code(SoilLayer(0, 1, "A"), self.cfg.type_map), "SOIL")
        self.assertEqual(normalise_code(SoilLayer(0, 1, "D"), self.cfg.type_map), "HARD_ROCK")

    def test_uscs_beats_description(self):
        layer = SoilLayer(0, 1, None, description="completely weathered rock", uscs="CI")
        self.assertEqual(normalise_code(layer, {}), "CLAY")                   # raw geotechnical code with no map
        self.assertEqual(normalise_code(layer, self.cfg.type_map), "SOIL")    # folded into the model's stack

    def test_description_rules(self):
        cases = {
            "Loose brown FILL with brick": "FILL",
            "Medium dense gravelly SAND with silt": "MD_GSS",
            "Dense gravelly SAND with silt": "D_GSS",
            "Stiff grey silty CLAY": "SOIL",
            "Completely weathered rock": "CWR",
            "Severely disintegrated rock": "SDR",
            "Highly weathered SILTSTONE": "SDR",
            "Moderately weathered rock": "MWR",
            "Slightly weathered rock": "SWR",
            "Fresh grey GRANITE": "HARD_ROCK",
            "Soft rock": "SOFT_ROCK",
        }
        for text, code in cases.items():
            self.assertEqual(normalise_code(SoilLayer(0, 1, None, description=text), self.cfg.type_map), code, text)

    def test_user_wording_from_a_bulk_upload(self):
        # the UI sends the class it was told to use, and the user's own wording as the description
        layer = SoilLayer(0, 1, "SDR", description="Laterite")
        self.assertEqual(normalise_code(layer, self.cfg.type_map), "SDR")
        # a class wording typed as the description alone still resolves
        self.assertEqual(normalise_code(SoilLayer(0, 1, None, description="Moderately Weathered rock (MWR)"), self.cfg.type_map), "MWR")

    def test_unknown_material_is_not_silently_reclassified(self):
        self.assertEqual(normalise_code(SoilLayer(0, 1, "PEAT"), self.cfg.type_map), "PEAT")


class TestColumns(unittest.TestCase):
    cfg = EngineConfig()

    def test_depths_become_levels(self):
        b = BorePoint("BH1", 0, 0, ground_rl=102.4, end_rl=94.4,
                      layers=[SoilLayer(0, 1.2, "FILL"), SoilLayer(1.2, 4.5, "SDR"),
                              SoilLayer(4.5, 8.0, "SWR")])
        col = build_columns([b], self.cfg)[0]
        self.assertAlmostEqual(col.strata[0].top_rl, 102.4)
        self.assertAlmostEqual(col.strata[1].top_rl, 101.2)
        self.assertAlmostEqual(col.strata[1].base_rl, 97.9)
        self.assertAlmostEqual(col.strata[2].base_rl, 94.4)

    def test_adjacent_layers_of_the_same_code_merge(self):
        b = BorePoint("BH1", 0, 0, ground_rl=100.0, end_rl=90.0,
                      layers=[SoilLayer(0, 2, "D_GSS"), SoilLayer(2, 5, "D_GSS")])
        col = build_columns([b], self.cfg)[0]
        self.assertEqual(len(col.strata), 1)
        self.assertAlmostEqual(col.strata[0].thickness, 5.0)

    def test_code_lookup_by_level(self):
        b = BorePoint("BH1", 0, 0, ground_rl=100.0, end_rl=90.0,
                      layers=[SoilLayer(0, 4, "D_GSS"), SoilLayer(4, 10, "SWR")])
        col = build_columns([b], self.cfg)[0]
        self.assertEqual(col.code_at(98.0), "D_GSS")
        self.assertEqual(col.code_at(93.0), "SWR")
        self.assertIsNone(col.code_at(80.0))


if __name__ == "__main__":
    unittest.main()
