"""Read and write the JSON payload the Cut & Fill UI produces.

Field names follow the UI's `buildPayload()` exactly, so the browser output can
be piped straight into the engine.
"""
from __future__ import annotations

import json
from pathlib import Path

from ..models import BasementLevel, BorePoint, Contour, Project, Setbacks, SiteModel, SoilLayer, Survey
from ..core.geometry import offset_polygon, polygon_area


def site_from_payload(data: dict) -> SiteModel:
    p = data.get("project", {})
    project = Project(
        id=p.get("id", "PRJ"),
        site=p.get("site", "SITE"),
        units=p.get("units", "m"),
        datum_rl=p.get("datumRL"),
        road_rl=p.get("roadRL"),
        podium_rl=p.get("podiumRL"),
        reference=p.get("levelReference") or "road",
        frl=p.get("frl"),
        source_file=(p.get("source") or {}).get("file"),
        source_kind=(p.get("source") or {}).get("kind"),
    )

    s = data.get("survey", {})
    survey = Survey(
        boundary=[tuple(map(float, q)) for q in s.get("boundary", [])],
        excavation_boundary=[tuple(map(float, q)) for q in s.get("excavationBoundary", [])] or None,
        working_area_boundary=[tuple(map(float, q)) for q in s.get("workingAreaBoundary", [])] or None,
        contours=_contours(s.get("contours", [])),
        survey_points=[tuple(map(float, q)) for q in s.get("surveyPoints", [])],
        excavation_source=s.get("excavationSource", "setbacks"),
        excavation_layer=s.get("excavationLayer"),
        plot_area_m2=s.get("plotAreaM2"),
        contour_interval_m=s.get("contourIntervalM"),
        ground_range_m=tuple(s.get("groundElevationRangeM", (None, None))),
    )

    # setbacksM is either the flat {north..west} of the first UI build, or the
    # current {excavation: {...}|null, workingArea: {...}} pair
    sb_block = data.get("setbacksM") or {}
    if "excavation" in sb_block or "workingArea" in sb_block:
        setbacks = _setbacks(sb_block.get("excavation"))
        working = _setbacks(sb_block.get("workingArea"))
    else:
        setbacks = _setbacks(sb_block)
        working = Setbacks()

    b_block = data.get("basements", {}) or {}
    level_reference = b_block.get("reference", "datum")
    basements = [
        BasementLevel(int(b["level"]), float(b["depthM"]), float(b["formationRL"]),
                      b.get("reference", level_reference), b.get("name"))
        for b in b_block.get("levels", [])
    ]

    bores = []
    for b in data.get("borePoints", []):
        layers = [
            SoilLayer(
                from_m=float(l["fromM"]), to_m=float(l["toM"]),
                soil_type=l.get("soilType"), description=l.get("description"),
                uscs=l.get("uscs"), spt_n=l.get("sptN"),
            )
            for l in b.get("soilProfile", []) or []
            if l.get("fromM") is not None and l.get("toM") is not None
        ]
        bores.append(BorePoint(
            id=b["id"], x=float(b["x"]), y=float(b["y"]),
            ground_rl=b.get("groundRL"), end_rl=b.get("boreEndRL"),
            layers=layers,
            groundwater_rl=b.get("groundwaterRL"),
            rockhead_rl=b.get("rockheadRL"),
        ))

    soil_available = bool((data.get("soilInvestigation") or {}).get("available", True))
    site = SiteModel(project, survey, bores, setbacks, basements, level_reference, soil_available, working)

    if survey.boundary and not survey.excavation_boundary and survey.excavation_source != "drawing":
        survey.excavation_boundary = offset_polygon(
            survey.boundary, setbacks.north, setbacks.south, setbacks.east, setbacks.west)
    if survey.excavation_boundary and not survey.working_area_boundary:
        # the working area lies OUTSIDE the excavation boundary: the strip between the two is the
        # room for workers, excavated as well and priced on its own
        survey.working_area_boundary = offset_polygon(
            survey.excavation_boundary, working.north, working.south, working.east, working.west, outward=True)
    if survey.boundary and survey.plot_area_m2 is None:
        survey.plot_area_m2 = polygon_area(survey.boundary)
    return site


def _setbacks(block) -> Setbacks:
    b = block or {}
    return Setbacks(north=float(b.get("north", 0.0)), south=float(b.get("south", 0.0)),
                    east=float(b.get("east", 0.0)), west=float(b.get("west", 0.0)))


def _contours(items) -> list[Contour]:
    """Contours as polylines ({elev, points}) or as the UI's segment lists ({elev, segs})."""
    out: list[Contour] = []
    for c in items or []:
        elev = float(c["elev"])
        if c.get("points"):
            out.append(Contour(elev, [tuple(map(float, q)) for q in c["points"]]))
        for seg in c.get("segs", []) or []:
            out.append(Contour(elev, [tuple(map(float, q)) for q in seg]))
    return out


def load_payload(path: str | Path) -> SiteModel:
    with open(path, "r", encoding="utf-8") as fh:
        return site_from_payload(json.load(fh))


def payload_from_site(site: SiteModel) -> dict:
    """Round-trip back to the UI's shape (used by tests and by re-export)."""
    return {
        "project": {
            "id": site.project.id, "site": site.project.site, "units": site.project.units,
            "datumRL": site.project.datum_rl, "roadRL": site.project.road_rl, "podiumRL": site.project.podium_rl,
            "levelReference": site.project.reference, "frl": site.project.frl,
            "source": {"file": site.project.source_file, "kind": site.project.source_kind},
        },
        "survey": {
            "plotAreaM2": site.survey.plot_area_m2,
            "excavationAreaM2": polygon_area(site.survey.excavation_boundary)
            if site.survey.excavation_boundary else None,
            "excavationSource": site.survey.excavation_source,
            "excavationLayer": site.survey.excavation_layer,
            "contourIntervalM": site.survey.contour_interval_m,
            "groundElevationRangeM": list(site.survey.ground_range_m),
            "boundary": [list(q) for q in site.survey.boundary],
            "excavationBoundary": [list(q) for q in (site.survey.excavation_boundary or [])],
            "workingAreaBoundary": [list(q) for q in (site.survey.working_area_boundary or [])],
            "contours": [{"elev": c.elev, "points": [list(q) for q in c.points]} for c in site.survey.contours],
        },
        "setbacksM": {
            "excavation": None if site.survey.excavation_source == "drawing" else site.setbacks.as_dict(),
            "workingArea": site.working_setbacks.as_dict(),
        },
        "soilInvestigation": {"available": site.soil_investigation_available,
                              "assumedSoilType": None if site.soil_investigation_available else "EARTHWORK"},
        "basements": {
            "count": len(site.basements),
            "inputMode": "depth",
            "reference": site.level_reference,
            "levels": [{"level": b.level, "depthM": b.depth_m, "formationRL": b.formation_rl,
                        "reference": b.reference, "name": b.name}
                       for b in site.basements],
        },
        "borePoints": [
            {
                "id": b.id, "x": b.x, "y": b.y, "groundRL": b.ground_rl, "boreEndRL": b.end_rl,
                "depthM": b.depth, "groundwaterRL": b.groundwater_rl, "rockheadRL": b.rockhead_rl,
                "soilProfile": [
                    {"fromM": l.from_m, "toM": l.to_m, "soilType": l.soil_type,
                     "description": l.description, "uscs": l.uscs, "sptN": l.spt_n}
                    for l in b.sorted_layers()
                ],
            }
            for b in site.bores
        ],
    }
