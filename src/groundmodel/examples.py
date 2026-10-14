"""SITE-A example data — the same synthetic survey the UI ships as its sample.

Keeping the two in step means a payload produced in the browser and the example
here exercise identical geometry, so a difference in results is a real
difference in the engine, not in the test data.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

from .core.geometry import point_in_polygon, polygon_area, offset_polygon

E0, N0 = 782400.0, 1431600.0
TYPE_SEQUENCE = ("FILL", "D_GSS", "CWR", "SDR")
DESCRIPTIONS = {
    "FILL": "Loose brown FILL with brick and gravel",
    "D_GSS": "Dense gravelly SAND with silt",
    "CWR": "Completely weathered SILTSTONE (CWR)",
    "SDR": "Severely disintegrated SANDSTONE (SDR)",
}
SPT = {"FILL": 8, "D_GSS": 34, "CWR": 52, "SDR": 100}


def surface_z(x: float, y: float) -> float:
    dx, dy = x - E0, y - N0
    return (579.6 + 0.014 * dx + 0.009 * dy
            + 2.35 * math.sin(dx / 58) + 1.55 * math.cos(dy / 74)
            + 0.6 * math.sin((dx + dy) / 120))


def boundary_polygon() -> list[tuple[float, float]]:
    radii = [128, 142, 150, 138, 120, 112, 124, 136]
    poly = []
    for i, rad in enumerate(radii):
        a = (i / len(radii)) * 2 * math.pi - 0.35
        poly.append((E0 + math.cos(a) * rad * 1.35, N0 + math.sin(a) * rad))
    return poly


def bore_points(boundary) -> list[dict]:
    bores = []
    k = 0
    for row in range(4):
        for col in range(6):
            if len(bores) >= 15:
                break
            x = E0 - 155 + col * 62 + (16 if row % 2 else -8)
            y = N0 - 87 + row * 58 + (15 if col % 2 else -8)
            if not point_in_polygon((x, y), boundary):
                continue
            k += 1
            bores.append({"id": f"BH{k}", "x": round(x, 2), "y": round(y, 2),
                          "ground": round(surface_z(x, y), 2)})
    return bores


def contours(boundary, step: float = 6.0, interval: float = 1.0) -> list[dict]:
    """1 m contours by marching squares — stands in for the surveyed contour file."""
    xs = [p[0] for p in boundary]
    ys = [p[1] for p in boundary]
    segments: dict[int, list] = {}
    x = min(xs)
    while x < max(xs):
        y = min(ys)
        while y < max(ys):
            corners = [(x, y), (x + step, y), (x + step, y + step), (x, y + step)]
            zs = [surface_z(*c) for c in corners]
            for level in range(math.ceil(min(zs)), math.floor(max(zs)) + 1):
                pts = []
                for i in range(4):
                    a, b = corners[i], corners[(i + 1) % 4]
                    za, zb = zs[i], zs[(i + 1) % 4]
                    if (za - level) * (zb - level) < 0:
                        t = (level - za) / (zb - za)
                        pts.append((a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t))
                if len(pts) == 2 and (point_in_polygon(pts[0], boundary) or point_in_polygon(pts[1], boundary)):
                    segments.setdefault(level, []).append(pts)
            y += step
        x += step
    return [{"elev": float(level), "points": [list(p) for seg in segs for p in seg]}
            for level, segs in sorted(segments.items())]


def _layers(ground: float, end: float, i: int) -> list[dict]:
    depth = ground - end
    top = 1.5 + (i % 3) * 0.5
    mid = top + 3 + (i % 4) * 0.5
    low = max(mid + 2, round((depth - 2.5) * 2) / 2)
    base = max(round(depth * 2) / 2, low + 0.5)
    bounds = [(0.5, top), (top, mid), (mid, low), (low, base)]
    return [{"fromM": a, "toM": b, "soilType": t} for (a, b), t in zip(bounds, TYPE_SEQUENCE)]


def build_payload(include_contours: bool = True) -> dict:
    """The payload the current UI produces for SITE-A: road-referenced levels, the
    basement-driven excavation setback (3 basements → 4.0 m), a 1.2 m working-area
    setback, and the contour strings."""
    boundary = boundary_polygon()
    bores = bore_points(boundary)
    road = round(sum(b["ground"] for b in bores) / len(bores) + 0.35, 2)
    exc_sb = {"north": 4.0, "south": 4.0, "east": 4.0, "west": 4.0}          # 3 m + 0.5 m × 2 extra basements
    work_sb = {"north": 1.2, "south": 1.2, "east": 1.2, "west": 1.2}
    excavation = offset_polygon(boundary, **exc_sb)
    working = offset_polygon(excavation, **work_sb, outward=True)   # the working area lies outside the excavation boundary

    payload_bores = []
    for i, b in enumerate(bores):
        end = round(b["ground"] - (12 + ((i * 7) % 9) * 0.5 + (i % 3) * 0.75), 2)
        payload_bores.append({
            "id": b["id"], "x": b["x"], "y": b["y"],
            "groundRL": b["ground"], "boreEndRL": end,
            "depthM": round(b["ground"] - end, 2),
            "soilProfile": _layers(b["ground"], end, i),
        })

    thick = (3.2, 3.2, 3.2)
    extra = 0.5
    levels, cum = [], 0.0
    for i, t in enumerate(thick):
        cum = round(cum + t, 2)
        levels.append({"level": i + 1, "name": f"B{i + 1}", "depthM": cum, "formationRL": round(road - cum, 2),
                       "thicknessM": t, "isFrl": False})
    cum = round(cum + extra, 2)
    levels.append({"level": len(thick) + 1, "name": "FRL", "depthM": cum, "formationRL": round(road - cum, 2),
                   "thicknessM": extra, "isFrl": True})
    frl = levels[-1]["formationRL"]

    plot_a, exc_a, work_a = polygon_area(boundary), polygon_area(excavation), polygon_area(working)
    survey = {
        "plotAreaM2": round(plot_a, 2),
        "excavationAreaM2": round(exc_a, 2),
        "notExcavatedM2": round(plot_a - work_a, 2),
        "workingAreaM2": round(work_a, 2),
        "workingStripM2": round(work_a - exc_a, 2),
        "excavationSource": "setbacks",
        "excavationLayer": None,
        "contourIntervalM": 1.0,
        "groundElevationRangeM": [min(b["ground"] for b in bores), max(b["ground"] for b in bores)],
        "boundary": [[round(x, 3), round(y, 3)] for x, y in boundary],
        "excavationBoundary": [[round(x, 3), round(y, 3)] for x, y in excavation],
        "workingAreaBoundary": [[round(x, 3), round(y, 3)] for x, y in working],
    }
    if include_contours:
        survey["contours"] = contours(boundary)

    return {
        "project": {"id": "EW-01", "site": "SITE-A", "units": "m", "datumRL": road, "roadRL": road, "frl": frl,
                    "source": {"file": "SITE-A_TOPO_R3.dxf", "kind": "Sample survey"}},
        "survey": survey,
        "setbacksM": {
            "excavation": exc_sb,
            "excavationRule": {"auto": True, "basement1M": 3.0, "perAdditionalBasementM": 0.5,
                               "basements": len(thick), "derivedM": 4.0},
            "workingArea": work_sb,
        },
        "soilInvestigation": {"available": True, "assumedSoilType": None, "borePointsUsed": True},
        "basements": {"mode": "basements", "reference": "road", "count": len(thick), "additionalDepthM": extra,
                      "frlRL": frl, "totalDepthM": cum, "levels": levels},
        "borePoints": payload_bores,
    }


def build_borehole_rows() -> list[dict]:
    """The richer borehole database: descriptions, USCS, SPT, water and rockhead."""
    payload = build_payload(include_contours=False)
    uscs = {"FILL": None, "D_GSS": "SM", "CWR": None, "SDR": None}
    rows = []
    for i, b in enumerate(payload["borePoints"]):
        gwl = round(b["groundRL"] - (5.0 + (i % 4) * 0.6), 2)
        rock_top = next((l["fromM"] for l in b["soilProfile"] if l["soilType"] == "SDR"), None)
        rockhead = round(b["groundRL"] - rock_top, 2) if rock_top is not None else None
        for l in b["soilProfile"]:
            t = l["soilType"]
            rows.append({
                "BH": b["id"], "X": b["x"], "Y": b["y"], "GL": b["groundRL"],
                "From": l["fromM"], "To": l["toM"], "Soil": t,
                "Description": DESCRIPTIONS[t], "USCS": uscs[t], "SPT": SPT[t],
                "GWL": gwl, "Rockhead": rockhead, "End": b["boreEndRL"],
            })
    return rows


def write_example(out_dir: str | Path) -> dict[str, str]:
    import pandas as pd

    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    payload_path = out / "site_a_payload.json"
    payload_path.write_text(json.dumps(build_payload(), indent=2))

    rows = build_borehole_rows()
    csv_path = out / "site_a_boreholes.csv"
    xlsx_path = out / "site_a_boreholes.xlsx"
    df = pd.DataFrame(rows)
    df.to_csv(csv_path, index=False)
    try:
        df.to_excel(xlsx_path, index=False, sheet_name="Borehole log")
    except Exception:
        xlsx_path = None

    paths = {"payload": str(payload_path), "boreholes_csv": str(csv_path)}
    if xlsx_path:
        paths["boreholes_xlsx"] = str(xlsx_path)
    return paths
