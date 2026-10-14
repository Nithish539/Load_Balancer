"""Excel template for bulk bore-log entry.

Columns: borepointno | from (m) | to (m) | Soil Type. The bore numbers come from
the drawing; depth columns get dropdowns in 0.5 m steps (from 0–49.5, to
0.5–50) and the soil type offers the log classes (Fill, SDR, SWR, … Soil, Soft Rock, Hard Rock, Earthwork).
The dropdowns are suggestions, not restrictions: Excel shows a warning for a
value outside the list and keeps it when the user says so, and the UI accepts
any depth and any soil wording on upload (asking what a non-standard wording
stands for). Nothing is stored server-side — the workbook is generated and sent.
"""
from __future__ import annotations

import io

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

COLUMNS = ["borepointno", "from (m)", "to (m)", "Soil Type"]
SOIL_TYPES = ["Fill", "Severely Disintegrated rock (SDR)", "Slightly weathered rock (SWR)", "Medium dense gravelly sand with silt",
              "Completely weathered rock (CWR)", "Dense gravelly sand with silt", "Moderately Weathered rock (MWR)",
              "Soil", "Soft Rock", "Hard Rock", "Earthwork"]


def build_log_template(bore_ids: list[str], project: str = "", rows_per_bore: int = 6) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.title = "Bore logs"

    # hidden lists sheet drives the depth dropdowns (an inline list is capped at 255 characters)
    lists = wb.create_sheet("Lists")
    froms = [i * 0.5 for i in range(0, 100)]          # 0 … 49.5
    tos = [i * 0.5 for i in range(1, 101)]            # 0.5 … 50
    for i, v in enumerate(froms, start=1):
        lists.cell(row=i, column=1, value=v)
    for i, v in enumerate(tos, start=1):
        lists.cell(row=i, column=2, value=v)
    for i, v in enumerate(SOIL_TYPES, start=1):
        lists.cell(row=i, column=3, value=v)
    lists.sheet_state = "hidden"

    head_fill = PatternFill("solid", fgColor="DDEBE3")
    for c, name in enumerate(COLUMNS, start=1):
        cell = ws.cell(row=1, column=c, value=name)
        cell.font = Font(bold=True)
        cell.fill = head_fill
        cell.alignment = Alignment(horizontal="center")
    ws.column_dimensions["A"].width = 16
    ws.column_dimensions["B"].width = 12
    ws.column_dimensions["C"].width = 12
    ws.column_dimensions["D"].width = 40
    ws.freeze_panes = "A2"

    r = 2
    ids = bore_ids or ["BH1"]
    for bid in ids:
        for i in range(rows_per_bore):
            ws.cell(row=r, column=1, value=bid)
            if i == 0:
                ws.cell(row=r, column=2, value=0)
            r += 1
    last = max(r - 1, 2) + 200                         # validation covers spare rows too

    # errorStyle "warning" = the dropdown suggests, the user may still type their own value (Yes to keep it)
    own = " Your own value is accepted — choose Yes to keep it."
    dv_from = DataValidation(type="list", formula1=f"=Lists!$A$1:$A${len(froms)}", allow_blank=True,
                             showErrorMessage=True, errorStyle="warning", errorTitle="from (m)",
                             error="The list suggests depths from 0 to 49.5 m in 0.5 m steps." + own)
    dv_to = DataValidation(type="list", formula1=f"=Lists!$B$1:$B${len(tos)}", allow_blank=True,
                           showErrorMessage=True, errorStyle="warning", errorTitle="to (m)",
                           error="The list suggests depths from 0.5 to 50 m in 0.5 m steps." + own)
    # the soil-type list is longer than Excel's 255-character inline limit, so it lives on the Lists sheet too
    dv_type = DataValidation(type="list", formula1=f"=Lists!$C$1:$C${len(SOIL_TYPES)}", allow_blank=True,
                             showErrorMessage=True, errorStyle="warning", errorTitle="Soil Type",
                             error="The list suggests the soil / rock classes." + own
                                   + " On upload you will be asked which class a different wording stands for.")
    for dv, col in ((dv_from, "B"), (dv_to, "C"), (dv_type, "D")):
        ws.add_data_validation(dv)
        dv.add(f"{col}2:{col}{last}")

    notes = wb.create_sheet("How to fill")
    lines = [
        f"Bore log template{' — ' + project if project else ''}",
        "",
        "One row per soil layer, top to bottom, for each bore point.",
        "borepointno: the bore number as read from the drawing (already filled in; add rows for a bore as needed).",
        "from (m) / to (m): depth below the bore's ground level. The dropdown suggests 0.5 m steps, but any depth",
        "  may be typed (e.g. 2.35) — answer Yes to Excel's warning to keep it. 'to' must be deeper than 'from',",
        "  and the next layer's 'from' should equal the previous layer's 'to' (no gaps or overlaps).",
        "Soil Type (dropdown): Fill · Severely Disintegrated rock (SDR) · Slightly weathered rock (SWR) ·",
        "  Medium dense gravelly sand with silt · Completely weathered rock (CWR) · Dense gravelly sand with silt ·",
        "  Moderately Weathered rock (MWR) · Soil · Soft Rock · Hard Rock · Earthwork. The short codes (SDR, SWR, CWR, MWR)",
        "  work too. Your own wording",
        "  (e.g. 'Weathered granite', 'Stiff clay') is accepted as well — keep it past Excel's warning; on upload",
        "  you choose which class each wording stands for, and the wording itself is kept on every layer.",
        "Bore points left without any rows are ignored — the model is built from the logged ones only.",
        "Leave unused rows blank. Upload the saved .xlsx (or a .csv with the same four columns) in section 06.",
        "The file is read in the browser and not stored; every value stays editable in the UI afterwards.",
    ]
    for i, t in enumerate(lines, start=1):
        notes.cell(row=i, column=1, value=t)
    notes.column_dimensions["A"].width = 110

    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()
