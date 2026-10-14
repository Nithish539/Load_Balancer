"""Excel workbook: the deliverable a QS or site engineer actually opens."""
from __future__ import annotations

from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

HEAD_FILL = PatternFill("solid", fgColor="1F5C4A")
HEAD_FONT = Font(color="FFFFFF", bold=True, size=10)
TITLE_FONT = Font(bold=True, size=13, color="17201B")
NOTE_FONT = Font(size=9, color="4C574F", italic=True)
THIN = Side(style="thin", color="D2D9CD")
BORDER = Border(left=THIN, right=THIN, top=THIN, bottom=THIN)


def _table(ws, rows: list[dict], start_row: int = 1, number_format: str = "#,##0.00"):
    if not rows:
        return start_row
    headers = list(rows[0].keys())
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=start_row, column=j, value=h)
        c.fill, c.font, c.border = HEAD_FILL, HEAD_FONT, BORDER
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    for i, row in enumerate(rows, start=start_row + 1):
        for j, h in enumerate(headers, start=1):
            v = row.get(h)
            c = ws.cell(row=i, column=j, value=v)
            c.border = BORDER
            if isinstance(v, (int, float)):
                c.number_format = number_format
                c.alignment = Alignment(horizontal="right")
    for j, h in enumerate(headers, start=1):
        width = max(len(str(h)) + 2, *(len(str(r.get(h, ""))) + 2 for r in rows))
        ws.column_dimensions[get_column_letter(j)].width = min(30, max(11, width))
    ws.freeze_panes = ws.cell(row=start_row + 1, column=1)
    return start_row + len(rows) + 1


def _fast_table(ws, df) -> int:
    """Bulk-write a DataFrame: styled header, plain rows, filter and frozen pane.

    Per-cell styling is skipped deliberately — at a hundred thousand rows it costs
    minutes and tens of megabytes for no gain.
    """
    headers = list(df.columns)
    ws.append(headers)
    for j, h in enumerate(headers, start=1):
        c = ws.cell(row=1, column=j)
        c.fill, c.font = HEAD_FILL, HEAD_FONT
        c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.column_dimensions[get_column_letter(j)].width = min(26, max(11, len(str(h)) + 2))

    for row in df.itertuples(index=False, name=None):
        ws.append(row)

    # values are pre-rounded, so no per-cell number format is applied here:
    # styling a hundred thousand rows costs minutes and megabytes for nothing.
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{len(df) + 1}"
    return len(df)


def write_report(path: str | Path, site, result, model, conf, issues, config,
                 grid_volumes=None, block_sheet: bool = True,
                 block_sheet_max_rows: int = 250_000) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # --- Summary -----------------------------------------------------------
    ws = wb.active
    ws.title = "Summary"
    ws["A1"] = f"{site.project.site} — cut & fill summary"
    ws["A1"].font = TITLE_FONT
    summary = [
        ("Project", f"{site.project.id} / {site.project.site}"),
        ("Drawing", site.project.source_file or "—"),
        ("Site datum RL (m)", site.project.datum_rl),
        ("Plot area (m²)", round(result.plot_area_m2, 1)),
        ("Excavation area (m²)", round(result.excavation_area_m2, 1)),
        ("Not excavated (m²)", round(result.plot_area_m2 - result.excavation_area_m2, 1)),
        ("Area integrated on the grid (m²)", round(result.grid_area_m2, 1)),
        ("Basement levels", len(site.basements)),
        ("Levels set from", site.level_reference + (f" (road RL {site.project.road_rl:.2f} m)"
                                                    if site.project.road_rl is not None else "")),
        ("Deepest formation RL (m)", round(min(l.formation_rl for l in result.levels), 3) if result.levels else None),
        ("Total cut, in situ (m³)", round(result.total_cut_m3, 1)),
        ("Total fill (m³)", round(result.total_fill_m3, 1)),
        ("Net (m³)", round(result.net_m3, 1)),
        ("Balance", result.balance),
        ("Bulked cut for haulage (m³)", round(result.total_bulked_m3, 1)),
        ("Cut below water table (m³)", round(result.below_water_m3, 1)),
        ("Cut below logged bore depth (m³)", round(result.unclassified_m3, 1)),
        ("Over-excavation allowance (m³)", round(result.over_excavation_m3, 1)),
    ]
    r = 3
    for k, v in summary:
        ws.cell(row=r, column=1, value=k).font = Font(bold=True, size=10)
        ws.cell(row=r, column=2, value=v)
        r += 1
    ws.column_dimensions["A"].width = 34
    ws.column_dimensions["B"].width = 26

    r += 1
    ws.cell(row=r, column=1, value="Assumptions and notes").font = Font(bold=True, size=11)
    r += 1
    for note in result.assumptions:
        ws.cell(row=r, column=1, value=f"• {note}").font = NOTE_FONT
        r += 1

    # --- Volumes by level --------------------------------------------------
    ws = wb.create_sheet("Volumes by level")
    _table(ws, [l.as_row(config.material_names) for l in result.levels])

    # --- Levels against the existing ground --------------------------------
    ws = wb.create_sheet("Levels vs ground")
    _table(ws, [lg.as_row() for lg in result.level_ground])
    ws.cell(row=len(result.level_ground) + 3, column=1,
            value="A level whose footprint is at or above existing ground is a platform: "
                  "it is reported as fill, and no bulk excavation is counted for it.").font = NOTE_FONT

    # --- Volume by soil: site totals, then the same thing block by block ---
    if grid_volumes is not None:
        ws = wb.create_sheet("Volume by level and soil")
        df = grid_volumes.summary_table(config)
        _table(ws, df.to_dict(orient="records"))
        r0 = len(df) + 3
        blocks = int(grid_volumes.excavation_mask.sum())
        ws.cell(row=r0, column=1, value=f"Summed from the {config.cell_size:g} m calculation grid — "
                                        f"{blocks:,} blocks inside the excavation footprint.").font = NOTE_FONT
        ws.cell(row=r0 + 1, column=1,
                value="The next sheet carries these same columns block by block. The whole-plot soil "
                      "profile is in grid/grid_soil_profile.csv.").font = NOTE_FONT

        if block_sheet:
            block_df = grid_volumes.block_table(config)
            truncated = len(block_df) > block_sheet_max_rows
            if truncated:
                block_df = block_df.head(block_sheet_max_rows)
            ws2 = wb.create_sheet("Volume by block and soil")
            _fast_table(ws2, block_df)
            note = (f"One row per {config.cell_size:g} m block per level: {blocks:,} blocks × "
                    f"{len(grid_volumes.levels)} levels.")
            if truncated:
                note += (f" Only the first {block_sheet_max_rows:,} rows fit here — the complete set is in "
                         "grid/grid_volumes_<level>.csv.")
            ws.cell(row=r0 + 2, column=1, value=note).font = NOTE_FONT

    # --- Volumes by material ----------------------------------------------
    ws = wb.create_sheet("Volumes by material")
    rows = []
    for code, vol in sorted(result.materials_m3.items(), key=lambda kv: -kv[1]):
        rows.append({
            "Code": code,
            "Material": config.material_name(code),
            "In-situ volume (m³)": round(vol, 1),
            "Share of cut (%)": round(100 * vol / result.total_cut_m3, 1) if result.total_cut_m3 else 0.0,
            "Bulking factor": config.bulking_factor(code),
            "Bulked volume (m³)": round(vol * config.bulking_factor(code), 1),
            "Rock": "yes" if code in config.rock_codes else "no",
        })
    if result.unclassified_m3 > 0:
        rows.append({
            "Code": "UNKNOWN", "Material": "Below logged bore depth",
            "In-situ volume (m³)": round(result.unclassified_m3, 1),
            "Share of cut (%)": round(100 * result.unclassified_m3 / result.total_cut_m3, 1)
            if result.total_cut_m3 else 0.0,
            "Bulking factor": config.bulking_factor("FILL"),
            "Bulked volume (m³)": round(result.unclassified_m3 * config.bulking_factor("FILL"), 1),
            "Rock": "unknown",
        })
    _table(ws, rows)

    # --- Bore points -------------------------------------------------------
    ws = wb.create_sheet("Bore points")
    rows = []
    for b in site.bores:
        rows.append({
            "Bore": b.id, "X": b.x, "Y": b.y,
            "Ground RL (m)": b.ground_rl, "Bore end RL (m)": b.end_rl,
            "Depth (m)": b.depth, "Layers": len(b.layers),
            "Groundwater RL (m)": b.groundwater_rl,
            "Rockhead RL (m)": b.rockhead_rl,
        })
    _table(ws, rows)

    # --- Soil log ----------------------------------------------------------
    ws = wb.create_sheet("Soil log")
    rows = []
    for c in model.columns:
        for s in c.strata:
            rows.append({
                "Bore": c.bore_id, "Code": s.code, "Material": config.material_name(s.code),
                "From (m)": round(c.ground_rl - s.top_rl, 2),
                "To (m)": round(c.ground_rl - s.base_rl, 2),
                "Top RL (m)": round(s.top_rl, 3),
                "Base RL (m)": round(s.base_rl, 3),
                "Thickness (m)": round(s.thickness, 2),
            })
    _table(ws, rows)

    # --- Surfaces ----------------------------------------------------------
    ws = wb.create_sheet("Surfaces")
    rows = [{"Surface": "Existing ground", "Source": model.ground.source,
             **{k.title(): (round(v, 3) if v is not None else None)
                for k, v in model.ground.stats().items()}}]
    for s in model.strata:
        for surf, kind in ((s.top, "Top"), (s.base, "Base")):
            rows.append({"Surface": f"{kind} of {s.code}", "Source": surf.source,
                         **{k.title(): (round(v, 3) if v is not None else None)
                            for k, v in surf.stats().items()}})
    if model.rockhead is not None:
        rows.append({"Surface": "Rockhead", "Source": model.rockhead.source,
                     **{k.title(): round(v, 3) for k, v in model.rockhead.stats().items()}})
    if model.groundwater is not None:
        rows.append({"Surface": "Groundwater", "Source": model.groundwater.source,
                     **{k.title(): round(v, 3) for k, v in model.groundwater.stats().items()}})
    _table(ws, rows)

    # --- Confidence --------------------------------------------------------
    ws = wb.create_sheet("Confidence")
    frac = conf.area_fraction()
    _table(ws, [
        {"Band": band.title(),
         "Rule": f"within {conf.high_radius_m:.0f} m of a bore" if band == "high"
                 else (f"within {conf.medium_radius_m:.0f} m" if band == "medium"
                       else f"beyond {conf.medium_radius_m:.0f} m"),
         "Area (m²)": round(conf.area_m2[band], 1),
         "Share of site (%)": round(frac[band] * 100, 1),
         "Cut volume in band (m³)": round(conf.volume_m3[band], 1)}
        for band in ("high", "medium", "low")
    ])
    ws.cell(row=6, column=1, value=f"Mean bore spacing {conf.spacing_m:.1f} m; "
                                  f"bands are {conf.high_radius_m/conf.spacing_m:.2f}× and "
                                  f"{conf.medium_radius_m/conf.spacing_m:.2f}× that spacing.").font = NOTE_FONT

    # --- Validation --------------------------------------------------------
    ws = wb.create_sheet("Validation")
    if issues:
        _table(ws, [{"Severity": i.severity, "Check": i.code, "Message": i.message} for i in issues])
    else:
        ws["A1"] = "No issues — every input passed validation."
        ws["A1"].font = Font(bold=True, color="2C7A4E")

    wb.save(path)
    return path
