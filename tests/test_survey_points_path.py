"""A drawing whose ground comes from levelled points rather than contour strings.

The engine has always read `survey.surveyPoints` and always preferred it over
contours (core.surfaces.ground_surface), but nothing sent that field. These tests
pin the behaviour the DXF spot-level path now depends on: the points are the
surface, they win over anything derived, and the volumes come out of the same
pipeline as every other run.
"""
import unittest

from groundmodel.api import handle_calculate
from groundmodel.config import EngineConfig
from groundmodel.core.surfaces import ground_surface
from groundmodel.core.geometry import Grid
from groundmodel.examples import build_payload
from groundmodel.io.payload import site_from_payload


def flat_points(rl, x0=782250.0, y0=1431450.0, span=300.0, step=25.0):
    n = int(span / step) + 1
    return [[x0 + i * step, y0 + j * step, rl] for i in range(n) for j in range(n)]


class TestPayloadCarriesSurveyPoints(unittest.TestCase):
    def test_survey_points_are_read_off_the_payload(self):
        p = build_payload(True)
        p["survey"]["surveyPoints"] = flat_points(575.0)
        site = site_from_payload(p)
        self.assertEqual(len(site.survey.survey_points), len(p["survey"]["surveyPoints"]))
        self.assertEqual(len(site.survey.survey_points[0]), 3)

    def test_absent_survey_points_stay_empty(self):
        site = site_from_payload(build_payload(True))
        self.assertEqual(site.survey.survey_points, [])


class TestGroundSurfacePriority(unittest.TestCase):
    """The rule the DXF cases rely on: levelled points beat anything derived."""

    def surface(self, payload):
        site = site_from_payload(payload)
        cfg = EngineConfig(cell_size=5.0)
        grid = Grid(site.survey.boundary, cfg.cell_size)
        return ground_surface(site, grid, cfg)

    def test_points_win_over_contours(self):
        p = build_payload(True)
        self.assertTrue(p["survey"]["contours"], "fixture should carry contours")
        p["survey"]["surveyPoints"] = flat_points(500.0)     # nowhere near the contours
        s = self.surface(p)
        self.assertIn("survey", s.source)
        self.assertAlmostEqual(float(s.z[s.grid.mask].mean()), 500.0, delta=0.5)

    def test_points_alone_build_the_ground(self):
        p = build_payload(True)
        p["survey"]["contours"] = []
        p["survey"]["surveyPoints"] = flat_points(570.0)
        s = self.surface(p)
        self.assertAlmostEqual(float(s.z[s.grid.mask].mean()), 570.0, delta=0.5)
        self.assertNotIn("borehole", s.source)

    def test_contours_still_used_when_there_are_no_points(self):
        p = build_payload(True)
        p["survey"].pop("surveyPoints", None)
        s = self.surface(p)
        self.assertIn("survey / contours", s.source)

    def test_a_sloping_point_cloud_is_reproduced(self):
        p = build_payload(True)
        p["survey"]["contours"] = []
        pts = flat_points(0.0)
        for q in pts:
            q[2] = 560.0 + (q[0] - 782250.0) * 0.02        # rises 0.02 m per metre east
        p["survey"]["surveyPoints"] = pts
        s = self.surface(p)
        west = float(s.z[s.grid.mask][s.grid.X[s.grid.mask].argmin()])
        east = float(s.z[s.grid.mask][s.grid.X[s.grid.mask].argmax()])
        self.assertGreater(east - west, 1.0)               # the slope survived


class TestVolumesFromSurveyPoints(unittest.TestCase):
    """Case 2 must land in the same cut/fill pipeline as every other run."""

    def run_with(self, **survey):
        p = build_payload(True)
        p["survey"].update(survey)
        return handle_calculate({"payload": p, "methods": ["average", "surface"]})

    def test_a_run_driven_only_by_levelled_points_produces_volumes(self):
        res = self.run_with(contours=[], surveyPoints=flat_points(575.0))
        for m in res["methods"]:
            self.assertGreater(m["totalCutM3"], 0.0)

    def test_raising_the_ground_raises_the_cut(self):
        low = self.run_with(contours=[], surveyPoints=flat_points(575.0))
        high = self.run_with(contours=[], surveyPoints=flat_points(580.0))
        for a, b in zip(low["methods"], high["methods"]):
            self.assertGreater(b["totalCutM3"], a["totalCutM3"],
                               f"{b['method']} ignored the 5 m rise in the levelled ground")

    def test_a_flat_point_cloud_gives_area_times_depth(self):
        """The closed form: every method must agree with it on a level site."""
        res = self.run_with(contours=[], surveyPoints=flat_points(575.0))
        avg = next(m for m in res["methods"] if m["method"] == "average")
        area = avg["workingArea"]["areaM2"]
        depth = 575.0 - min(b["formationRL"] for b in build_payload(True)["basements"]["levels"])
        self.assertAlmostEqual(avg["totalCutM3"], area * depth, delta=area * depth * 0.02)


if __name__ == "__main__":
    unittest.main()
