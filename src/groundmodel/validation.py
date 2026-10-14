"""Server-side mirror of the UI's pre-processing checks.

The browser gates its Process button on exactly these rules; running them again
here means a payload that arrives by API, script or file gets the same treatment.
"""
from __future__ import annotations

from dataclasses import dataclass

from .core.geometry import point_in_polygon, polygon_area, polygon_self_intersects
from .models import SiteModel


@dataclass
class Issue:
    severity: str          # "blocker" | "warning"
    code: str
    message: str

    def __str__(self) -> str:
        return f"[{self.severity}] {self.message}"


def validate_site(site: SiteModel) -> list[Issue]:
    issues: list[Issue] = []
    add = lambda sev, code, msg: issues.append(Issue(sev, code, msg))

    if not site.survey.boundary or len(site.survey.boundary) < 3:
        add("blocker", "boundary", "No plot boundary — import a survey drawing.")
    elif polygon_self_intersects(site.survey.boundary):
        add("blocker", "boundary", "The plot boundary polyline crosses itself — the outline cannot be offset; fix it in the drawing.")
    soil_available = getattr(site, "soil_investigation_available", True)
    if not site.bores and soil_available:
        add("blocker", "bores", "No bore points in the payload.")
    if not soil_available:
        add("warning", "soil_profile",
            "No soil investigation — the whole plot is calculated as Earthwork.")

    # bore points without any log are ignored — the strata model is built from the logged ones only
    unlogged = [b.id for b in site.bores if not b.layers]
    if soil_available and unlogged:
        if len(unlogged) == len(site.bores):
            add("blocker", "soil_profile", "No bore point has a soil profile — log at least one, or switch the soil investigation off.")
        else:
            add("warning", "soil_profile",
                f"{len(unlogged)} bore point(s) without a log are ignored: "
                f"{', '.join(unlogged[:8])}{'…' if len(unlogged) > 8 else ''}. "
                f"The strata model uses the {len(site.bores) - len(unlogged)} logged bore(s).")

    for b in site.bores:
        if b.ground_rl is None:
            add("warning", "ground_rl", f"{b.id}: no ground level from the contour data.")
        layers = b.sorted_layers()
        if not layers:
            continue
        if b.end_rl is None:
            if soil_available:
                add("blocker", "end_rl", f"{b.id}: no logged depth for this bore.")
        elif b.ground_rl is not None and b.ground_rl - b.end_rl <= 0:
            add("blocker", "end_rl", f"{b.id}: bore end elevation is at or above ground level.")
        for i, l in enumerate(layers, start=1):
            if l.to_m <= l.from_m:
                add("blocker", "layer_range", f"{b.id} layer {i}: 'to' must be deeper than 'from'.")
            if not l.soil_type and not l.description and not l.uscs:
                add("blocker", "layer_type", f"{b.id} layer {i}: no soil type.")
        for i in range(1, len(layers)):
            if layers[i].from_m < layers[i - 1].to_m - 1e-9:
                add("blocker", "layer_overlap",
                    f"{b.id}: layers overlap between {layers[i-1].from_m:.1f}–{layers[i-1].to_m:.1f} m "
                    f"and {layers[i].from_m:.1f}–{layers[i].to_m:.1f} m.")
            elif layers[i].from_m > layers[i - 1].to_m + 1e-9:
                add("blocker", "layer_gap",
                    f"{b.id}: gap in the log between {layers[i-1].to_m:.1f} m and {layers[i].from_m:.1f} m.")
        if layers and b.depth is not None and layers[-1].to_m < b.depth - 1e-3:
            add("warning", "layer_coverage",
                f"{b.id}: profile stops at {layers[-1].to_m:.1f} m but the bore reached {b.depth:.1f} m.")

    sb = site.setbacks
    if min(sb.north, sb.south, sb.east, sb.west) < 0:
        add("blocker", "setback", "Setbacks cannot be negative.")
    if site.survey.excavation_boundary:
        exc = polygon_area(site.survey.excavation_boundary)
        plot = polygon_area(site.survey.boundary) if site.survey.boundary else 0.0
        if exc <= 0 or (plot and exc > plot):
            add("blocker", "setback", "The setbacks leave no valid excavation area.")
    # the working area is the excavation boundary pushed OUTWARD by the working-area setback; it must
    # stay inside the plot, so the working-area setback has to be smaller than the excavation setback
    ws = site.working_setbacks
    if min(ws.north, ws.south, ws.east, ws.west) < 0:
        add("blocker", "working_setback", "Working-area setbacks cannot be negative.")
    if site.survey.excavation_source != "drawing":
        for face, w, e in (("north", ws.north, sb.north), ("south", ws.south, sb.south),
                           ("east", ws.east, sb.east), ("west", ws.west, sb.west)):
            if w > 0 and w >= e:
                add("blocker", "working_setback",
                    f"Working-area setback on the {face} face ({w:g} m) must be smaller than the excavation setback ({e:g} m) "
                    "so that some of the plot stays unexcavated.")
    if site.survey.working_area_boundary and site.survey.boundary:
        outside = [q for q in site.survey.working_area_boundary if not point_in_polygon(q, site.survey.boundary)]
        if outside:
            add("blocker", "working_setback",
                "The working area extends beyond the plot boundary — reduce the working-area setback.")
        else:
            not_exc = polygon_area(site.survey.boundary) - polygon_area(site.survey.working_area_boundary)
            if not_exc <= 0:
                add("blocker", "working_setback", "The working area leaves no unexcavated part of the plot.")

    if not site.basements and site.project.frl is None:
        add("blocker", "basements", "No basement levels or FRL defined.")
    for b in site.basements:
        if b.depth_m <= 0:
            add("blocker", "basement_depth", f"Basement {b.level}: depth must be greater than 0 m.")
    depths = [b.depth_m for b in sorted(site.basements, key=lambda x: x.level)]
    if any(depths[i] <= depths[i - 1] for i in range(1, len(depths))):
        add("warning", "basement_order", "Basement levels are not strictly deeper level by level.")

    deepest = site.max_depth()
    if deepest is not None and soil_available:
        shallow = [b.id for b in site.bores if b.depth is not None and b.depth < deepest]
        if shallow:
            add("warning", "bore_depth",
                f"{len(shallow)} bore(s) are shallower than the deepest excavation level "
                f"({deepest:.2f} m): {', '.join(shallow[:8])}{'…' if len(shallow) > 8 else ''}. "
                "Strata below formation are unknown there.")
    return issues


def blockers(issues: list[Issue]) -> list[Issue]:
    return [i for i in issues if i.severity == "blocker"]
