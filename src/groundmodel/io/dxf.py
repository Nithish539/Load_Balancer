"""ASCII DXF reader — the same layer conventions as the browser import.

Deliberately dependency-free and deliberately narrow: it pulls the plot
boundary, contour polylines and bore markers, which is all the engine needs.
Binary DWG is not supported; export DXF from AutoCAD (or convert with the ODA
File Converter) first.
"""
from __future__ import annotations

import re
from pathlib import Path

from ..core.geometry import polygon_area
from ..models import BorePoint, Contour, Survey

BOUNDARY_LAYERS = re.compile(r"BOUND|PLOT|PARCEL|SITE", re.I)
CONTOUR_LAYERS = re.compile(r"CONT|LEVEL|RL", re.I)
BORE_LAYERS = re.compile(r"BORE|BH|GEO|TRIAL", re.I)
BORE_LABEL = re.compile(r"^BH[\s-]?\d+", re.I)


def _entities(text: str) -> list[dict]:
    lines = text.splitlines()
    ents: list[dict] = []
    cur: dict | None = None
    for i in range(0, len(lines) - 1, 2):
        try:
            code = int(lines[i].strip())
        except ValueError:
            continue
        value = lines[i + 1].strip()
        if code == 0:
            if cur:
                ents.append(cur)
            cur = None
            if value in {"SECTION", "ENDSEC", "EOF"}:
                continue
            cur = {"type": value, "layer": "", "pts": [], "z": None, "text": "", "name": "", "closed": False}
            continue
        if cur is None:
            continue
        if code == 8:
            cur["layer"] = value
        elif code == 10:
            cur["pts"].append([float(value), None])
        elif code == 20 and cur["pts"]:
            cur["pts"][-1][1] = float(value)
        elif code == 30 and cur["z"] is None:
            cur["z"] = float(value)
        elif code == 38:
            cur["z"] = float(value)
        elif code == 1:
            cur["text"] = value
        elif code == 2 and cur["type"] == "INSERT":
            cur["name"] = value
        elif code == 70 and cur["type"] == "LWPOLYLINE":
            cur["closed"] = bool(int(value) & 1)
    if cur:
        ents.append(cur)
    return [e for e in ents if all(p[1] is not None for p in e["pts"])]


def read_dxf(path: str | Path) -> tuple[Survey, list[BorePoint]]:
    text = Path(path).read_text(errors="ignore")
    ents = _entities(text)
    polys = [e for e in ents if "POLYLINE" in e["type"] and len(e["pts"]) > 2]

    candidates = [e for e in polys if BOUNDARY_LAYERS.search(e["layer"])] or [e for e in polys if e["closed"]]
    if not candidates:
        raise ValueError("No closed plot boundary found — put the parcel outline on a PLOT-BOUNDARY layer.")
    boundary_ent = max(candidates, key=lambda e: polygon_area([(p[0], p[1]) for p in e["pts"]]))
    boundary = [(p[0], p[1]) for p in boundary_ent["pts"]]

    contours = [
        Contour(float(e["z"]), [(p[0], p[1]) for p in e["pts"]])
        for e in polys
        if e is not boundary_ent and e["z"] not in (None, 0)
        and (CONTOUR_LAYERS.search(e["layer"]) or e["z"] is not None)
    ]

    markers = [e for e in ents
               if e["type"] in {"POINT", "CIRCLE", "INSERT"} and e["pts"]
               and BORE_LAYERS.search(f"{e['layer']} {e['name']}")]
    labels = [(e["pts"][0][0], e["pts"][0][1], re.sub(r"[\s-]", "", e["text"]).upper())
              for e in ents if "TEXT" in e["type"] and e["pts"] and BORE_LABEL.match(e["text"])]

    bores: list[BorePoint] = []
    if markers:
        for i, e in enumerate(markers, start=1):
            x, y = e["pts"][0][0], e["pts"][0][1]
            label = None
            if labels:
                lx, ly, lt = min(labels, key=lambda l: (l[0] - x) ** 2 + (l[1] - y) ** 2)
                if (lx - x) ** 2 + (ly - y) ** 2 <= 25 ** 2:
                    label = lt
            bores.append(BorePoint(label or f"BH{i}", x, y, ground_rl=None))
    else:
        for x, y, t in labels:
            bores.append(BorePoint(t, x, y, ground_rl=None))

    levels = sorted({c.elev for c in contours})
    survey = Survey(
        boundary=boundary,
        contours=contours,
        plot_area_m2=polygon_area(boundary),
        contour_interval_m=round(levels[1] - levels[0], 3) if len(levels) > 1 else None,
        ground_range_m=(levels[0], levels[-1]) if levels else (None, None),
    )
    return survey, bores


def ground_rl_from_contours(x: float, y: float, contours: list[Contour]) -> float | None:
    """Level at a point, interpolated between the two nearest contour levels."""
    if not contours:
        return None
    ranked = sorted(
        ((c.elev, min(((px - x) ** 2 + (py - y) ** 2) ** 0.5 for px, py in c.points)) for c in contours),
        key=lambda t: t[1],
    )
    z1, d1 = ranked[0]
    other = next(((z, d) for z, d in ranked if z != z1), None)
    if other is None or d1 < 0.01:
        return z1
    z2, d2 = other
    return z1 + (z2 - z1) * (d1 / (d1 + d2))
