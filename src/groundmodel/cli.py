"""Command line: `groundmodel run payload.json --boreholes logs.xlsx --out results/`."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .config import EngineConfig
from .io.boreholes import merge_boreholes, read_boreholes
from .io.payload import load_payload
from .pipeline import run, write_outputs
from .validation import blockers, validate_site


def _engine_config(args) -> EngineConfig:
    cfg = EngineConfig(
        cell_size=args.cell,
        interpolation=args.interpolation,
        ground_source=args.ground_source,
        over_excavation_m=args.over_excavation,
        groundwater_default_rl=args.water_rl,
    )
    if args.config:
        data = json.loads(Path(args.config).read_text())
        for key, value in data.items():
            if hasattr(cfg, key):
                setattr(cfg, key, value)
    return cfg


def _load(args):
    site = load_payload(args.payload)
    notes = []
    if args.boreholes:
        bores = read_boreholes(args.boreholes)
        notes = merge_boreholes(site, bores, replace=args.replace_logs)
    return site, notes


def cmd_run(args) -> int:
    site, notes = _load(args)
    for n in notes:
        print(f"note: {n}")
    cfg = _engine_config(args)
    result = run(site, cfg, strict=not args.force, sections=args.sections,
                 road_rl=args.road_rl, level_reference=args.level_reference)
    write_outputs(result, args.out, figures=not args.no_figures,
                  surfaces=not args.no_surfaces, excel=not args.no_excel,
                  grid_csv=not args.no_grid_csv, grid_csv_gzip=args.grid_csv_gzip,
                  revit=not args.no_revit, revit_cell=args.revit_cell,
                  block_sheet=not args.no_block_sheet,
                  block_sheet_max_rows=args.block_sheet_max_rows)

    cf = result.cutfill
    print(f"\n{site.project.site} — {len(cf.levels)} basement level(s)")
    print(f"  excavation area   {cf.excavation_area_m2:>12,.1f} m²")
    print(f"  total cut         {cf.total_cut_m3:>12,.1f} m³ (in situ)")
    print(f"  total fill        {cf.total_fill_m3:>12,.1f} m³")
    print(f"  net               {cf.net_m3:>12,.1f} m³  ({cf.balance})")
    print(f"  bulked for haul   {cf.total_bulked_m3:>12,.1f} m³")
    if cf.below_water_m3:
        print(f"  below water table {cf.below_water_m3:>12,.1f} m³")
    print("\n  levels against existing ground:")
    for lg in result.cutfill.level_ground:
        print(f"    {lg.label:<4} RL {lg.formation_rl:>8.2f}  {lg.character}")
    print("\n  by material:")
    for code, vol in sorted(cf.materials_m3.items(), key=lambda kv: -kv[1]):
        print(f"    {cfg.material_name(code):<22} {vol:>12,.1f} m³")
    if cf.unclassified_m3:
        print(f"    {'below logged depth':<22} {cf.unclassified_m3:>12,.1f} m³")
    share = result.confidence.area_fraction()
    print(f"\n  confidence: high {share['high']*100:.0f}% · medium {share['medium']*100:.0f}%"
          f" · low {share['low']*100:.0f}% of the excavation area")
    warnings = [i for i in result.issues if i.severity == "warning"]
    for w in warnings:
        print(f"  warning: {w.message}")
    print(f"\nwritten to {Path(args.out).resolve()}")
    return 0


def cmd_validate(args) -> int:
    site, notes = _load(args)
    for n in notes:
        print(f"note: {n}")
    issues = validate_site(site)
    if not issues:
        print("valid — every input passed")
        return 0
    for i in issues:
        print(i)
    return 1 if any(i.severity == "blocker" for i in issues) else 0


def cmd_section(args) -> int:
    site, _ = _load(args)
    cfg = _engine_config(args)
    result = run(site, cfg, strict=not args.force, sections=0)
    from .core.sections import extract_section
    from .report.plots import section_plot
    coords = [tuple(float(v) for v in pair.split(",")) for pair in args.line]
    sec = extract_section(result.model, coords, site, name=args.name, step=max(0.5, cfg.cell_size))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    section_plot(sec, out, cfg)
    print(f"section written to {out.resolve()} ({sec.length:.1f} m long)")
    return 0


def cmd_calc(args) -> int:
    """Run the volume methods the UI offers and print the JSON result."""
    from .core.methods import calculate
    site, config = _load(args)
    issues = validate_site(site)
    hard = blockers(issues)
    for i in issues:
        print(f"[{i.severity}] {i.message}", file=sys.stderr)
    if hard and not args.force:
        print("Validation blockers — fix them or pass --force.", file=sys.stderr)
        return 2
    methods = [m.strip() for m in args.methods.split(",") if m.strip()]
    options = {"sectionSpacingM": args.spacing, "sectionAxis": args.axis}
    result = calculate(site, config, methods, options)
    text = json.dumps(result, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print(f"Wrote {args.out}", file=sys.stderr)
    else:
        print(text)
    for m in result["methods"]:
        mats = ", ".join(f"{k} {v:,.0f}" for k, v in m["excavation"]["byMaterialM3"].items())
        print(f"{m['label']:<32} cut {m['totalCutM3']:>12,.1f} m³   strip {m['workingStrip']['cutM3']:>10,.1f} m³   [{mats}]",
              file=sys.stderr)
    return 0


def cmd_report(args) -> int:
    """Render one method's report from a payload — the styled HTML by default, or a plain PDF."""
    from .api import ApiError, handle_report
    payload = json.load(open(args.payload, encoding="utf-8"))
    methods = [m.strip() for m in args.methods.split(",") if m.strip()]
    preloaded_site = None
    borehole_source = None
    if args.boreholes:
        preloaded_site = load_payload(args.payload)
        bores = read_boreholes(args.boreholes)
        notes = merge_boreholes(preloaded_site, bores, replace=args.replace_logs)
        borehole_source = {
            "file": Path(args.boreholes).name,
            "bores": [b.id for b in bores],
            "layerCounts": {b.id: len(b.layers) for b in bores},
            "notes": notes,
        }
    try:
        data, name, _mime = handle_report({"payload": payload, "method": args.method, "methods": methods,
                                           "format": args.format,
                                           "options": {"sectionSpacingM": args.spacing, "sectionAxis": args.axis}},
                                          EngineConfig(cell_size=args.cell),
                                          preloaded_site=preloaded_site, borehole_source=borehole_source)
    except ApiError as exc:
        print(f"error: {exc.body}", file=sys.stderr)
        return 2
    out = Path(args.out or name)
    out.write_bytes(data)
    print(f"Wrote {out} ({len(data):,} bytes)", file=sys.stderr)
    return 0


def cmd_serve(args) -> int:
    from .api import serve
    serve(args.host, args.port, EngineConfig(cell_size=args.cell))
    return 0


def cmd_example(args) -> int:
    from .examples import write_example
    paths = write_example(args.out)
    for k, v in paths.items():
        print(f"{k}: {v}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="groundmodel",
                                description="Ground model and cut & fill engine for the excavation module.")
    sub = p.add_subparsers(dest="command", required=True)

    def common(sp, payload_required=True):
        sp.add_argument("payload", help="JSON payload exported by the Cut & Fill UI")
        sp.add_argument("--boreholes", help="borehole log workbook (.xlsx/.csv)")
        sp.add_argument("--replace-logs", action="store_true",
                        help="let the workbook overwrite soil profiles already in the payload")
        sp.add_argument("--cell", type=float, default=1.0, help="calculation grid size in metres (default 1.0)")
        sp.add_argument("--interpolation", choices=["idw", "linear", "nearest"], default="idw")
        sp.add_argument("--ground-source", choices=["auto", "survey", "boreholes"], default="auto")
        sp.add_argument("--over-excavation", type=float, default=0.0,
                        help="allowance below the deepest formation, metres")
        sp.add_argument("--water-rl", type=float, default=None,
                        help="assumed groundwater RL when the logs record none")
        sp.add_argument("--config", help="JSON file of EngineConfig overrides")
        sp.add_argument("--force", action="store_true", help="run even when validation reports blockers")
        sp.add_argument("--road-rl", type=float, default=None,
                        help="finished road / entry level RL; levels entered against the road are "
                             "recomputed from it")
        sp.add_argument("--level-reference", choices=["datum", "road", "absolute"], default=None,
                        help="what the basement depths are measured from")

    c = sub.add_parser("calc", help="cut volume by the Average, Simpson's and 3D surface methods")
    common(c)
    c.add_argument("--methods", default="average,simpson,surface",
                   help="comma-separated: average, simpson, surface (default: all three)")
    c.add_argument("--spacing", type=float, default=5.0, help="Simpson's section spacing, m (default 5)")
    c.add_argument("--axis", choices=["x", "y"], default="x",
                   help="Simpson's sections at constant easting (x, running N–S) or northing (y)")
    c.add_argument("--out", default=None, help="write the JSON result here instead of stdout")
    c.set_defaults(func=cmd_calc)

    rp = sub.add_parser("report", help="Excavation Volume Report for one method (result, inputs, full calculation)")
    rp.add_argument("payload", help="JSON payload exported by the Cut & Fill UI")
    rp.add_argument("--method", choices=["average", "simpson", "surface"], required=True)
    rp.add_argument("--methods", default="average,simpson,surface", help="methods to run for the comparison table")
    rp.add_argument("--boreholes", help="borehole soil-profile workbook (.xlsx/.csv) to merge in before reporting")
    rp.add_argument("--replace-logs", action="store_true",
                    help="let the workbook overwrite soil profiles already in the payload")
    rp.add_argument("--spacing", type=float, default=5.0)
    rp.add_argument("--axis", choices=["x", "y"], default="x")
    rp.add_argument("--cell", type=float, default=1.0)
    rp.add_argument("--format", choices=["html", "pdf"], default="html",
                    help="html — the styled report, printed to PDF from the browser (default); pdf — plain rendering")
    rp.add_argument("--out", default=None, help="output file (default: <project>_<method>_<stamp>.<format>)")
    rp.set_defaults(func=cmd_report)

    sv = sub.add_parser("serve", help="serve the calculation API for the UI (POST /calculate)")
    sv.add_argument("--host", default="127.0.0.1")
    sv.add_argument("--port", type=int, default=8765)
    sv.add_argument("--cell", type=float, default=1.0, help="engine grid cell size, m")
    sv.set_defaults(func=cmd_serve)

    r = sub.add_parser("run", help="full run: model, quantities, report pack")
    common(r)
    r.add_argument("--out", default="results", help="output directory (default: results/)")
    r.add_argument("--sections", type=int, default=2, help="number of automatic cross sections")
    r.add_argument("--no-figures", action="store_true")
    r.add_argument("--no-grid-csv", action="store_true", help="skip the per-block CSVs")
    r.add_argument("--grid-csv-gzip", action="store_true", help="gzip the per-block CSVs")
    r.add_argument("--no-block-sheet", action="store_true",
                   help="leave the block-by-block tab out of the workbook (it is the slow, large one)")
    r.add_argument("--block-sheet-max-rows", type=int, default=250_000,
                   help="row cap for the block-by-block tab (default 250,000)")
    r.add_argument("--no-revit", action="store_true", help="skip the Revit/IFC/LandXML pack")
    r.add_argument("--revit-cell", type=float, default=5.0,
                   help="mesh spacing for the Revit surfaces in metres (default 5)")
    r.add_argument("--no-surfaces", action="store_true")
    r.add_argument("--no-excel", action="store_true")
    r.set_defaults(func=cmd_run)

    v = sub.add_parser("validate", help="run the UI's checks against a payload")
    common(v)
    v.set_defaults(func=cmd_validate)

    s = sub.add_parser("section", help="draw one section along a given line")
    common(s)
    s.add_argument("--line", nargs="+", required=True, metavar="X,Y",
                   help="two or more points, e.g. --line 782300,1431500 782600,1431700")
    s.add_argument("--name", default="Section")
    s.add_argument("--out", default="section.png")
    s.set_defaults(func=cmd_section)

    e = sub.add_parser("example", help="write the SITE-A example payload and borehole log")
    e.add_argument("--out", default="examples", help="directory to write into")
    e.set_defaults(func=cmd_example)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (ValueError, FileNotFoundError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
