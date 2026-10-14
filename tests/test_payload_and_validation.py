import json
import unittest
from pathlib import Path

from fixtures import flat_site

from groundmodel.core.geometry import polygon_area
from groundmodel.examples import build_payload
from groundmodel.io.payload import payload_from_site, site_from_payload
from groundmodel.models import SoilLayer
from groundmodel.validation import blockers, validate_site


class TestPayload(unittest.TestCase):
    def setUp(self):
        self.payload = build_payload(include_contours=False)

    def test_reads_the_ui_shape(self):
        site = site_from_payload(self.payload)
        self.assertEqual(len(site.bores), 15)
        self.assertEqual(site.bores[0].id, "BH1")
        self.assertEqual(len(site.basements), 4)            # B1, B2, B3 + the FRL row
        self.assertEqual(site.basements[-1].name, "FRL")
        self.assertAlmostEqual(site.design_rl(), site.deepest_formation_rl())
        self.assertEqual(site.setbacks.north, 4.0)
        self.assertEqual(site.working_setbacks.north, 1.2)
        self.assertIsNotNone(site.survey.working_area_boundary)

    def test_excavation_area_matches_the_ui(self):
        site = site_from_payload(self.payload)
        self.assertAlmostEqual(polygon_area(site.survey.excavation_boundary),
                               self.payload["survey"]["excavationAreaM2"], delta=0.5)

    def test_offset_is_recomputed_identically_when_the_ui_omits_it(self):
        trimmed = json.loads(json.dumps(self.payload))
        trimmed["survey"].pop("excavationBoundary")
        site = site_from_payload(trimmed)
        # the payload stores vertices to 3 dp, so allow a fraction of a square metre
        self.assertAlmostEqual(polygon_area(site.survey.excavation_boundary),
                               self.payload["survey"]["excavationAreaM2"], delta=0.5)

    def test_round_trip(self):
        site = site_from_payload(self.payload)
        again = site_from_payload(payload_from_site(site))
        self.assertEqual([b.id for b in again.bores], [b.id for b in site.bores])
        self.assertAlmostEqual(again.bores[0].depth, site.bores[0].depth)

    def test_bore_depth(self):
        site = site_from_payload(self.payload)
        b = site.bores[0]
        self.assertAlmostEqual(b.depth, round(b.ground_rl - b.end_rl, 3))


class TestValidation(unittest.TestCase):
    def test_clean_site_passes(self):
        self.assertEqual(blockers(validate_site(flat_site())), [])

    def test_example_payload_passes(self):
        site = site_from_payload(build_payload(include_contours=False))
        self.assertEqual([i.message for i in blockers(validate_site(site))], [])

    def test_overlapping_layers_block(self):
        site = flat_site()
        site.bores[0].layers = [SoilLayer(0, 5, "A"), SoilLayer(4, 9, "B")]
        codes = {i.code for i in blockers(validate_site(site))}
        self.assertIn("layer_overlap", codes)

    def test_gap_in_the_log_blocks(self):
        site = flat_site()
        site.bores[0].layers = [SoilLayer(0, 4, "A"), SoilLayer(6, 9, "B")]
        self.assertIn("layer_gap", {i.code for i in blockers(validate_site(site))})

    def test_end_elevation_above_ground_blocks(self):
        site = flat_site()
        site.bores[0].end_rl = site.bores[0].ground_rl + 1
        self.assertIn("end_rl", {i.code for i in blockers(validate_site(site))})

    def test_an_unlogged_bore_is_ignored_with_a_warning(self):
        site = flat_site()
        site.bores[1].layers = []
        issues = validate_site(site)
        self.assertNotIn("soil_profile", {i.code for i in blockers(issues)})
        self.assertIn("soil_profile", {i.code for i in issues if i.severity == "warning"})

    def test_no_logged_bore_at_all_blocks(self):
        site = flat_site()
        for b in site.bores:
            b.layers = []
        self.assertIn("soil_profile", {i.code for i in blockers(validate_site(site))})

    def test_working_setback_must_be_smaller_than_the_excavation_setback(self):
        from groundmodel.models import Setbacks
        site = flat_site(setback=2.0)
        site.working_setbacks = Setbacks(2.0, 1.2, 1.2, 1.2)
        self.assertIn("working_setback", {i.code for i in blockers(validate_site(site))})
        site.working_setbacks = Setbacks(1.2, 1.2, 1.2, 1.2)
        self.assertNotIn("working_setback", {i.code for i in blockers(validate_site(site))})

    def test_shallow_bores_warn_but_do_not_block(self):
        site = flat_site(levels=(30.0,))
        issues = validate_site(site)
        self.assertIn("bore_depth", {i.code for i in issues if i.severity == "warning"})
        self.assertEqual([i for i in blockers(issues) if i.code == "bore_depth"], [])


if __name__ == "__main__":
    unittest.main()


class TestPodiumReference(unittest.TestCase):
    """Depths may be measured from the road or from the podium — the UI says which."""

    def test_podium_is_carried_and_echoed(self):
        from groundmodel.examples import build_payload
        from groundmodel.io.payload import site_from_payload
        from groundmodel.core.levels import reference_rl
        p = build_payload(False)
        p["project"]["podiumRL"] = p["project"]["roadRL"] + 1.5
        p["project"]["levelReference"] = "podium"
        p["project"]["datumRL"] = p["project"]["podiumRL"]
        site = site_from_payload(p)
        self.assertEqual(site.project.reference, "podium")
        self.assertAlmostEqual(reference_rl(site, "podium"), p["project"]["podiumRL"])
        self.assertAlmostEqual(reference_rl(site, "road"), p["project"]["roadRL"])
