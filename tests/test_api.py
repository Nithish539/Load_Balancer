"""The calculation API validates, runs and reports errors without a live socket."""
import unittest

from groundmodel.api import ApiError, describe_methods, handle_calculate
from groundmodel.examples import build_payload


class TestCalculateEndpoint(unittest.TestCase):
    def test_methods_listing(self):
        d = describe_methods()
        self.assertEqual([m["id"] for m in d["methods"]], ["average", "simpson", "surface"])
        self.assertFalse(d["requiresBoreData"])

    def test_full_request(self):
        res = handle_calculate({"payload": build_payload(True), "methods": ["average", "surface"],
                                "options": {"sectionSpacingM": 5}})
        self.assertEqual([m["method"] for m in res["methods"]], ["average", "surface"])
        self.assertIn("engine", res)
        self.assertGreater(res["methods"][0]["totalCutM3"], 0)

    def test_bare_payload_with_methods_key(self):
        p = build_payload(True)
        p["methods"] = ["simpson"]
        res = handle_calculate(p)
        self.assertEqual([m["method"] for m in res["methods"]], ["simpson"])

    def test_unknown_method_is_a_400(self):
        with self.assertRaises(ApiError) as cm:
            handle_calculate({"payload": build_payload(True), "methods": ["magic"]})
        self.assertEqual(cm.exception.status, 400)

    def test_invalid_payload_is_a_422_with_blockers(self):
        with self.assertRaises(ApiError) as cm:
            handle_calculate({"payload": {"project": {}}, "methods": ["average"]})
        self.assertEqual(cm.exception.status, 422)
        self.assertTrue(cm.exception.body["blockers"])


if __name__ == "__main__":
    unittest.main()


class TestUnloggedBores(unittest.TestCase):
    """The UI sends the bore points even when the soil investigation is switched off — with no logs and no end level."""

    def _payload(self):
        p = build_payload(True)
        p["soilInvestigation"] = {"available": False, "assumedSoilType": "EARTHWORK", "borePointsUsed": True}
        for b in p["borePoints"]:
            b["soilProfile"] = []
            b["boreEndRL"] = None
            b["depthM"] = None
        return p

    def test_calculates_as_earthwork(self):
        res = handle_calculate({"payload": self._payload(), "methods": ["average", "surface"]})
        self.assertFalse(res["soilInvestigationUsed"])
        for m in res["methods"]:
            self.assertEqual([c for c, v in m["excavation"]["byMaterialM3"].items() if v > 1], ["EARTHWORK"])

    def test_bore_without_ground_level_is_a_warning_not_a_crash(self):
        p = self._payload()
        p["soilInvestigation"]["available"] = True
        p["borePoints"][0]["groundRL"] = None
        p["borePoints"][0]["soilProfile"] = [{"fromM": 0, "toM": 5, "soilType": "SOIL"}]
        p["borePoints"][0]["boreEndRL"] = None
        with self.assertRaises(ApiError) as cm:      # other bores have no logs → blockers, but no TypeError
            handle_calculate({"payload": p, "methods": ["average"]})
        self.assertEqual(cm.exception.status, 422)
        self.assertTrue(cm.exception.body.get("blockers"))


class TestUserDefinedLogValues(unittest.TestCase):
    """Bulk-uploaded logs may carry any depth and the user's own soil wording (as the description)."""

    def test_free_depths_and_wordings_calculate(self):
        p = build_payload(True)
        for b in p["borePoints"]:
            b["soilProfile"] = [
                {"fromM": 0, "toM": 2.35, "soilType": "D_GSS", "description": "Stiff brown clay"},
                {"fromM": 2.35, "toM": 6.8, "soilType": "SDR", "description": "Laterite"},
                {"fromM": 6.8, "toM": 14.25, "soilType": None, "description": "Fresh grey granite"},   # left unassigned → classified from the wording
            ]
            b["depthM"] = 14.25
            b["boreEndRL"] = (b["groundRL"] or 0) - 14.25
        res = handle_calculate({"payload": p, "methods": ["average", "surface"]})
        for m in res["methods"]:
            mats = m["excavation"]["byMaterialM3"]
            self.assertGreater(mats.get("D_GSS", 0), 0)
            self.assertIn("HARD_ROCK", mats)          # "Fresh grey granite" classified from the wording
