"""End-to-end run: payload in, ground model + quantities + report out."""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

from .config import EngineConfig
from .core.confidence import ConfidenceResult, compute_confidence
from .core.cutfill import CutFillResult, compute_cut_fill
from .core.geometry import Grid, offset_polygon, polygon_area
from .core.gridvolumes import GridVolumes, compute_grid_volumes
from .core.levels import resolve_levels
from .core.sections import cross_section_lines, extract_section
from .core.strata import GroundModel, build_ground_model
from .core.surfaces import ground_surface
from .io.writers import write_json, write_polyline_dxf, write_surface_asc, write_surface_xyz
from .models import SiteModel
from .validation import Issue, blockers, validate_site


@dataclass
class RunResult:
    site: SiteModel
    config: EngineConfig
    grid: Grid
    model: GroundModel
    cutfill: CutFillResult
    confidence: ConfidenceResult
    grid_volumes: GridVolumes
    issues: list[Issue]
    sections: list = field(default_factory=list)
    outputs: dict[str, str] = field(default_factory=dict)

    def summary(self) -> dict:
        cf = self.cutfill
        return {
            "project": {"id": self.site.project.id, "site": self.site.project.site,
                        "datumRL": self.site.project.datum_rl,
                        "source": self.site.project.source_file},
            "areas": {"plotM2": round(cf.plot_area_m2, 2),
                      "excavationM2": round(cf.excavation_area_m2, 2),
                      "gridIntegratedM2": round(cf.grid_area_m2, 2),
                      "notExcavatedM2": round(cf.plot_area_m2 - cf.excavation_area_m2, 2)},
            "volumes": {
                "totalCutM3": round(cf.total_cut_m3, 2),
                "totalFillM3": round(cf.total_fill_m3, 2),
                "netM3": round(cf.net_m3, 2),
                "balance": cf.balance,
                "bulkedM3": round(cf.total_bulked_m3, 2),
                "belowWaterM3": round(cf.below_water_m3, 2),
                "unclassifiedM3": round(cf.unclassified_m3, 2),
                "overExcavationM3": round(cf.over_excavation_m3, 2),
                "byMaterialM3": {k: round(v, 2) for k, v in cf.materials_m3.items()},
            },
            "levels": [l.as_row(self.config.material_names) for l in cf.levels],
            "levelGround": [lg.as_row() for lg in cf.level_ground],
            "gridVolumes": {
                "cellSizeM": self.config.cell_size,
                "plotCells": int(self.grid_volumes.plot_mask.sum()),
                "excavationCells": int(self.grid_volumes.excavation_mask.sum()),
                "byLevelAndSoil": self.grid_volumes.summary_table(self.config).to_dict(orient="records"),
            },
            "surfaces": {
                "existingGround": {"source": self.model.ground.source, **self.model.ground.stats()},
                **{f"topOf{s.code}": {"source": s.top.source, "coverage": round(s.coverage, 3),
                                      **s.top.stats()} for s in self.model.strata},
                **({"rockhead": {"source": self.model.rockhead.source, **self.model.rockhead.stats()}}
                   if self.model.rockhead is not None else {}),
                **({"groundwater": {"source": self.model.groundwater.source, **self.model.groundwater.stats()}}
                   if self.model.groundwater is not None else {}),
            },
            "confidence": {
                "meanBoreSpacingM": round(self.confidence.spacing_m, 2),
                "areaM2": {k: round(v, 1) for k, v in self.confidence.area_m2.items()},
                "areaShare": {k: round(v, 3) for k, v in self.confidence.area_fraction().items()},
                "cutVolumeM3": {k: round(v, 1) for k, v in self.confidence.volume_m3.items()},
            },
            "validation": [{"severity": i.severity, "code": i.code, "message": i.message} for i in self.issues],
            "assumptions": self.cutfill.assumptions,
            "outputs": self.outputs,
        }


def run(site: SiteModel, config: EngineConfig | None = None, *, strict: bool = True,
        sections: int = 2, road_rl: float | None = None,
        level_reference: str | None = None) -> RunResult:
    """Build the ground model and compute quantities for a validated site.

    The calculation grid covers the whole plot, so the extrapolated ground model
    exists across the parcel; the excavation footprint is a mask on that grid.
    """
    config = config or EngineConfig()
    if road_rl is not None or level_reference:
        resolve_levels(site, road_rl=road_rl, level_reference=level_reference)

    issues = validate_site(site)
    hard = blockers(issues)
    if hard and strict:
        raise ValueError("Payload failed validation:\n  " + "\n  ".join(i.message for i in hard))

    if not site.survey.excavation_boundary:
        sb = site.setbacks
        site.survey.excavation_boundary = offset_polygon(site.survey.boundary, sb.north, sb.south, sb.east, sb.west)
    if site.survey.plot_area_m2 is None:
        site.survey.plot_area_m2 = polygon_area(site.survey.boundary)

    grid = Grid(site.survey.boundary, config.cell_size)
    excavation_mask = grid.sub_mask(site.survey.excavation_boundary) & grid.mask
    ground = ground_surface(site, grid, config)
    model = build_ground_model(site, grid, ground, config)
    cf = compute_cut_fill(site, grid, model, config, excavation_mask, site.survey.excavation_boundary)
    conf = compute_confidence(site.bores, grid, config, cf.cut_depth_grid, excavation_mask)
    gv = compute_grid_volumes(site, grid, model, config, excavation_mask)

    secs = []
    for i, line in enumerate(cross_section_lines(site.survey.excavation_boundary, sections), start=1):
        letter = chr(ord("A") + i - 1)
        secs.append(extract_section(model, line, site, name=f"Section {letter}–{letter}",
                                    step=max(0.5, config.cell_size)))
    return RunResult(site, config, grid, model, cf, conf, gv, issues, secs)


def write_outputs(result: RunResult, out_dir: str | Path, *, figures: bool = True,
                  surfaces: bool = True, excel: bool = True, grid_csv: bool = True,
                  grid_csv_gzip: bool = False, revit: bool = True, revit_cell: float = 5.0,
                  block_sheet: bool = True, block_sheet_max_rows: int = 250_000) -> RunResult:
    """Write the report pack: JSON, Excel, figures, per-block CSVs, surfaces, Revit pack."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    site, model, cf, conf, config = result.site, result.model, result.cutfill, result.confidence, result.config

    if excel:
        from .report.excel import write_report
        p = write_report(out / "cutfill_report.xlsx", site, cf, model, conf, result.issues, config,
                         result.grid_volumes, block_sheet=block_sheet,
                         block_sheet_max_rows=block_sheet_max_rows)
        result.outputs["excel"] = str(p)

    if grid_csv:
        written = result.grid_volumes.write_csvs(out / "grid", config, compress=grid_csv_gzip)
        result.outputs.update({f"grid_{k}": v for k, v in written.items()})

    if revit:
        from .io.revit import write_revit_pack
        step = max(1, int(round(revit_cell / config.cell_size)))
        result.outputs.update({f"revit_{k}": v for k, v in
                               write_revit_pack(model, site, out / "revit", config,
                                                model.grid.mask, step).items()})

    if figures:
        from .report.plots import confidence_map, plan_cut_depth, section_plot, volume_by_level
        figs = out / "figures"
        figs.mkdir(exist_ok=True)
        result.outputs["plan"] = str(plan_cut_depth(cf, site, figs / "cut_depth_plan.png"))
        result.outputs["volumes"] = str(volume_by_level(cf, config, figs / "volume_by_level.png"))
        result.outputs["confidence"] = str(confidence_map(conf, site, figs / "confidence_map.png"))
        for i, sec in enumerate(result.sections, start=1):
            letter = chr(ord("A") + i - 1)
            result.outputs[f"section_{letter}"] = str(
                section_plot(sec, figs / f"section_{letter}{letter}.png", config))

    if surfaces:
        sdir = out / "surfaces"
        sdir.mkdir(exist_ok=True)
        write_surface_xyz(sdir / "existing_ground.csv", model.ground)
        write_surface_asc(sdir / "existing_ground.asc", model.ground)
        for s in model.strata:
            write_surface_xyz(sdir / f"top_of_{s.code.lower()}.csv", s.top)
        if model.rockhead is not None:
            write_surface_xyz(sdir / "rockhead.csv", model.rockhead)
        if model.groundwater is not None:
            write_surface_xyz(sdir / "groundwater.csv", model.groundwater)
        write_polyline_dxf(sdir / "boundaries.dxf", {
            "PLOT-BOUNDARY": site.survey.boundary,
            "EXCAVATION-BOUNDARY": site.survey.excavation_boundary or [],
        })
        result.outputs["surfaces"] = str(sdir)

    write_json(out / "results.json", result.summary())
    result.outputs["json"] = str(out / "results.json")
    return result
