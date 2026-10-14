"""The per-method report renders in both formats, is named with project + timestamp, and carries every section."""
import re
import unittest
from datetime import datetime

from groundmodel.api import handle_report
from groundmodel.examples import build_payload


def _indian(v: float) -> str:
    """Total Cost as the report itself renders it: crores at 1 crore and above, lakhs below it."""
    return f"{v / 1e7:,.2f} Cr" if abs(v) >= 1e7 else f"{v / 1e5:,.2f} L"


class TestMethodReport(unittest.TestCase):
    """The default report is the styled Excavation Volume Report, as an HTML document."""

    def test_each_method_renders_the_report(self):
        payload = build_payload(True)
        for m in ("average", "simpson", "surface"):
            data, name, mime = handle_report({"payload": payload, "method": m,
                                              "methods": ["average", "simpson", "surface"]})
            html = data.decode("utf-8")
            self.assertTrue(html.startswith("<!doctype html>"), m)
            self.assertIn("text/html", mime)
            self.assertTrue(name.startswith("EW-01_" + m + "_"), name)
            self.assertRegex(name, r"_\d{8}-\d{4}\.html$")
            for piece in ("Excavation Volume Report", "Result", "By material",
                          "Input File Image", "Images of 3D Model of Site Plan",
                          "Inputs — calculation values used", "Method —", "Engine settings",
                          "Working strip = working area − basement boundary"):
                self.assertIn(piece, html, f"{m}: {piece}")
            self.assertNotIn("{", html.split("<style>")[0])      # no unformatted placeholders
            # the Inputs section now renders last — after Engine settings, before the footer
            self.assertGreater(html.rindex("Inputs — calculation values used"), html.rindex("Engine settings"))

    def test_the_report_is_self_contained(self):
        data, _n, _m = handle_report({"payload": build_payload(True), "method": "simpson"})
        html = data.decode("utf-8")
        # the survey-plan and 3D-model images are embedded inline — "self-contained" means
        # every <img> is a data URI, not that the report carries no images at all
        srcs = re.findall(r'<img[^>]*\bsrc="([^"]*)"', html)
        self.assertGreaterEqual(len(srcs), 3)          # input file image + two 3D model images
        for src in srcs:
            self.assertTrue(src.startswith("data:image/png;base64,"), src)
        self.assertNotIn("http://", html)
        self.assertNotIn("https://", html)

    def test_simpson_carries_the_station_table(self):
        data, _n, _m = handle_report({"payload": build_payload(True), "method": "simpson"})
        html = data.decode("utf-8")
        self.assertIn("Station table · chainage from first extent", html)
        self.assertIn("V = d/3 · Σ w", html)
        self.assertGreaterEqual(html.count('class="pill w'), 20)     # one weight pill per station

    def test_pdf_format_still_renders(self):
        data, name, mime = handle_report({"payload": build_payload(True), "method": "average", "format": "pdf"})
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertEqual(mime, "application/pdf")
        self.assertRegex(name, r"_\d{8}-\d{4}\.pdf$")

    def test_title_has_project_and_stamp(self):
        from groundmodel.core.methods import calculate, prepare
        from groundmodel.io.payload import site_from_payload
        from groundmodel.report.methodpdf import build_method_pdf
        payload = build_payload(True)
        site = site_from_payload(payload)
        ctx = prepare(site)
        res = calculate(site, methods=["average"], context=ctx)
        when = datetime(2026, 9, 10, 14, 5)
        data = build_method_pdf(site, payload, res, "average", ctx, generated=when, engine_version="t")
        self.assertTrue(data.startswith(b"%PDF"))
        self.assertIn(b"D:20260910140500", data)          # the timestamp is stamped into the PDF info
        self.assertIn(b"/Title", data)

    def test_missing_method_is_a_400(self):
        from groundmodel.api import ApiError
        with self.assertRaises(ApiError) as cm:
            handle_report({"payload": build_payload(True), "methods": ["average", "simpson"]})
        self.assertEqual(cm.exception.status, 400)


if __name__ == "__main__":
    unittest.main()


class TestLogTemplate(unittest.TestCase):
    def test_template_has_columns_bores_and_dropdowns(self):
        from openpyxl import load_workbook
        import io
        data, name = handle_report.__globals__["handle_template"]({"bores": ["BH1", "BH2", "BH17"], "project": "EW-01"})
        self.assertEqual(name, "EW-01_bore-log-template.xlsx")
        wb = load_workbook(io.BytesIO(data))
        ws = wb["Bore logs"]
        self.assertEqual([c.value for c in ws[1]], ["borepointno", "from (m)", "to (m)", "Soil Type"])
        ids = {ws.cell(row=r, column=1).value for r in range(2, ws.max_row + 1)}
        self.assertEqual(ids, {"BH1", "BH2", "BH17"})
        self.assertEqual(len(ws.data_validations.dataValidation), 3)
        # the dropdowns suggest; a user-defined value only raises a warning Excel lets through
        self.assertTrue(all(dv.errorStyle == "warning" for dv in ws.data_validations.dataValidation))
        self.assertEqual(wb["Lists"]["A100"].value, 49.5)
        self.assertEqual(wb["Lists"]["B100"].value, 50)


class TestCommercialBlock(unittest.TestCase):
    """The payload's `commercial` block prices and programmes the cut the engine returns."""

    def _payload(self, commercial):
        p = build_payload(True)
        p["commercial"] = commercial
        return p

    AVERAGE = {"rates": {"mode": "average", "currency": "₹", "unit": "m3",
                         "averageRate": 500.0, "bulkageFactor": 1.0},
               "duration": {"mode": "daily", "perDayM3": 2000.0, "targetMonths": None,
                            "bulkageFactor": 1.10, "workingDaysPerMonth": 26}}

    SOIL = {"rates": {"mode": "soil", "currency": "₹", "unit": "m3",
                      "bySoil": {"FILL": {"rate": 400.0, "bulkageFactor": 1.0},
                                 "D_GSS": {"rate": 380.0, "bulkageFactor": 1.0},
                                 "CWR": {"rate": 650.0, "bulkageFactor": 1.0},
                                 "SDR": {"rate": 900.0, "bulkageFactor": 1.0},
                                 "UNCLASSIFIED": {"rate": 500.0, "bulkageFactor": 1.0}}},
            "duration": {"mode": "target", "targetMonths": 12.0, "perDayM3": None,
                         "bulkageFactor": 1.08, "workingDaysPerMonth": 25}}

    def test_average_rate_prices_the_bulked_cut(self):
        data, _n, _m = handle_report({"payload": self._payload(self.AVERAGE), "method": "average"})
        html = data.decode("utf-8")
        self.assertIn("Cost and programme", html)
        self.assertIn("Total cost", html)
        self.assertIn("Average rate over the whole cut", html)
        self.assertIn("Per-day excavation", html)
        self.assertIn("Net excavation area", html)
        # the cost is charged on the cut itself — only the programme bulks
        from groundmodel.api import handle_calculate
        r = handle_calculate({"payload": self._payload(self.AVERAGE), "methods": ["average"]})
        cut = r["methods"][0]["totalCutM3"]
        self.assertIn(_indian(cut * 500.0), html)

    def test_soil_wise_rates_give_a_class_breakup_that_totals(self):
        payload = self._payload(self.SOIL)
        data, _n, _m = handle_report({"payload": payload, "method": "simpson"})
        html = data.decode("utf-8")
        self.assertIn("Cost by soil class", html)
        for label in ("Fill", "Completely weathered rock (CWR)", "Unclassified (below logged depth)"):
            self.assertIn(label, html)
        from groundmodel.api import handle_calculate
        r = handle_calculate({"payload": payload, "methods": ["simpson"]})
        by = r["methods"][0]["workingArea"]["byMaterialM3"]
        rates = self.SOIL["rates"]["bySoil"]
        total = sum(v * rates[c]["rate"] for c, v in by.items() if abs(v) > 1e-9)
        self.assertIn(_indian(total), html)

    def test_target_duration_reports_the_daily_output_it_demands(self):
        payload = self._payload(self.SOIL)
        data, _n, _m = handle_report({"payload": payload, "method": "average"})
        html = data.decode("utf-8")
        from groundmodel.api import handle_calculate
        r = handle_calculate({"payload": payload, "methods": ["average"]})
        cut = r["methods"][0]["totalCutM3"]
        per_day = cut * 1.08 / (12.0 * 25)      # the programme still bulks; the cost does not
        self.assertIn("Required per day", html)
        self.assertIn(f"{per_day:,.0f}", html)

    def test_a_payload_without_the_block_renders_as_before(self):
        data, _n, _m = handle_report({"payload": build_payload(True), "method": "average"})
        html = data.decode("utf-8")
        self.assertNotIn("Cost and programme", html)
        self.assertIn("Engine settings", html)
