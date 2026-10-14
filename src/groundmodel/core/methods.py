"""Three ways of measuring the same excavation.

Every method integrates the gap between the existing ground surface and the
design surface (the FRL plane) over the excavation footprint:

* ``average``  — the mean-depth method: exact footprint area × mean cut depth
                 over a regular lattice of spot depths.
* ``simpson``  — the prismoidal method: cut areas on parallel cross-sections at
                 equal spacing, combined with Simpson's rule (1, 4, 2, …, 4, 1).
* ``surface``  — 3D surface-to-surface: a TIN of the existing ground from the
                 contour vertices, integrated exactly triangle by triangle and
                 clipped to the footprint.

None of them needs bore data. What the bores give is the strata model, and any
method can slice its cut column with it, so each result also carries a split by
material (Fill, the two gravelly sands, CWR / SDR / MWR / SWR — or Earthwork when
no investigation is used). Each method is run twice — over the excavation
boundary (the footprint) and over the working area, which is that boundary
pushed OUTWARD by the working-area setback — so the working strip between the
two (working area − excavation) is reported on its own for commercial purposes.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import map_coordinates
from scipy.spatial import Delaunay

from .geometry import Grid, bbox, points_in_polygon, polygon_area
from .strata import GroundModel, build_ground_model
from .surfaces import Surface, contour_points, ground_surface
from ..models import densify

UNCLASSIFIED = "UNCLASSIFIED"
_trapz = getattr(np, "trapezoid", None) or np.trapz      # numpy 2 renamed it

METHODS: dict[str, str] = {
    "average": "Average (mean-depth) method",
    "simpson": "Simpson's (prismoidal) method",
    "surface": "3D surface-to-surface",
}


@dataclass
class MethodOptions:
    """Discretisation choices the user can make on the front end."""
    section_spacing_m: float = 5.0        # Simpson's: distance between cross-sections
    section_axis: str = "x"               # "x": sections at constant easting (running N–S); "y": constant northing
    section_sample_m: float = 0.5         # Simpson's: sampling step along each section
    lattice_m: float | None = None        # average: spot-depth spacing (defaults to the engine grid)
    tin_point_step_m: float = 2.0         # surface: contour sampling step for the TIN
    tin_min_area_m2: float = 0.25         # surface: boundary triangles are split down to this size

    @classmethod
    def from_dict(cls, d: dict | None) -> "MethodOptions":
        d = d or {}
        o = cls()
        if d.get("sectionSpacingM") is not None:
            o.section_spacing_m = max(0.5, float(d["sectionSpacingM"]))
        if d.get("sectionAxis") in ("x", "y"):
            o.section_axis = d["sectionAxis"]
        if d.get("sectionSampleM") is not None:
            o.section_sample_m = max(0.1, float(d["sectionSampleM"]))
        if d.get("latticeM") is not None:
            o.lattice_m = max(0.25, float(d["latticeM"]))
        if d.get("tinPointStepM") is not None:
            o.tin_point_step_m = max(0.5, float(d["tinPointStepM"]))
        if d.get("tinMinAreaM2") is not None:
            o.tin_min_area_m2 = max(0.01, float(d["tinMinAreaM2"]))
        return o


# --------------------------------------------------------------------------- #
#  The cut column: ground, design level and the strata in between
# --------------------------------------------------------------------------- #

class Column:
    """Samples the ground model at arbitrary points and slices the cut column.

    Surfaces live on the engine grid; sampling is bilinear so cross-sections and
    lattices finer than the grid stay smooth.
    """

    def __init__(self, model: GroundModel, design_rl: float):
        self.model = model
        self.grid = model.grid
        self.rl = float(design_rl)
        self.codes = [s.code for s in model.strata]

    def _sample(self, z: np.ndarray, X, Y) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        Y = np.asarray(Y, dtype=float)
        ox, oy = self.grid.origin
        cs = self.grid.cell_size
        rows = (Y.ravel() - oy) / cs - 0.5
        cols = (X.ravel() - ox) / cs - 0.5
        out = map_coordinates(z, [rows, cols], order=1, mode="nearest")
        return out.reshape(X.shape)

    def ground(self, X, Y) -> np.ndarray:
        return self._sample(self.model.ground.z, X, Y)

    def depth(self, X, Y) -> np.ndarray:
        """Cut depth: ground above the design level, zero where the ground is below it."""
        return np.clip(self.ground(X, Y) - self.rl, 0.0, None)

    def signed_depth(self, X, Y) -> np.ndarray:
        return self.ground(X, Y) - self.rl

    def breakdown(self, X, Y) -> dict[str, np.ndarray]:
        """Thickness of each material inside the cut column at every point."""
        g = self.ground(X, Y)
        depth = np.clip(g - self.rl, 0.0, None)
        out: dict[str, np.ndarray] = {}
        total = np.zeros_like(depth)
        for s in self.model.strata:
            top = np.minimum(self._sample(s.top.z, X, Y), g)
            base = np.maximum(self._sample(s.base.z, X, Y), self.rl)
            t = np.clip(top - base, 0.0, None)
            t = np.minimum(t, np.clip(depth - total, 0.0, None))   # never more than what is left
            out[s.code] = t
            total = total + t
        out[UNCLASSIFIED] = np.clip(depth - total, 0.0, None)
        return out


# --------------------------------------------------------------------------- #
#  Results
# --------------------------------------------------------------------------- #

@dataclass
class FootprintResult:
    """One method over one polygon."""
    area_m2: float
    cut_m3: float
    fill_m3: float
    materials_m3: dict[str, float]
    mean_depth_m: float
    max_depth_m: float
    detail: dict = field(default_factory=dict)


@dataclass
class MethodResult:
    method: str
    label: str
    excavation: FootprintResult
    working: FootprintResult
    notes: list[str] = field(default_factory=list)

    @property
    def strip_m3(self) -> float:
        """Working strip = working area − excavation footprint (the working area is the larger of the two)."""
        return self.working.cut_m3 - self.excavation.cut_m3

    @property
    def strip_fill_m3(self) -> float:
        """The strip's share of the fill, on the same subtraction the cut uses."""
        return self.working.fill_m3 - self.excavation.fill_m3

    def as_dict(self, names: dict[str, str]) -> dict:
        codes = [c for c in self.excavation.materials_m3 if self.excavation.materials_m3[c] > 1e-9
                 or self.working.materials_m3.get(c, 0.0) > 1e-9]

        def block(fp: FootprintResult) -> dict:
            return {
                "areaM2": round(fp.area_m2, 2),
                "cutM3": round(fp.cut_m3, 2),
                "fillM3": round(fp.fill_m3, 2),
                "meanDepthM": round(fp.mean_depth_m, 3),
                "maxDepthM": round(fp.max_depth_m, 3),
                "byMaterialM3": {c: round(fp.materials_m3.get(c, 0.0), 2) for c in codes},
            }

        strip_mat = {c: round(self.working.materials_m3.get(c, 0.0) - self.excavation.materials_m3.get(c, 0.0), 2)
                     for c in codes}
        return {
            "method": self.method,
            "label": self.label,
            # the total dig is the working area: excavation footprint + working strip
            "totalCutM3": round(self.working.cut_m3, 2),
            "totalFillM3": round(self.working.fill_m3, 2),
            "excavation": block(self.excavation),
            "workingArea": block(self.working),
            "workingStrip": {
                "areaM2": round(self.working.area_m2 - self.excavation.area_m2, 2),
                "cutM3": round(self.strip_m3, 2),
                "fillM3": round(self.strip_fill_m3, 2),
                "byMaterialM3": strip_mat,
            },
            "materials": [{"code": c, "name": names.get(c, c.title())} for c in codes],
            "detail": self.excavation.detail,
            "workingDetail": self.working.detail,
            "notes": list(self.notes),
        }


# --------------------------------------------------------------------------- #
#  Method 1 — average (mean-depth)
# --------------------------------------------------------------------------- #

def average_method(col: Column, poly, opts: MethodOptions) -> FootprintResult:
    """Exact footprint area × mean of the spot depths on a regular lattice."""
    step = opts.lattice_m or col.grid.cell_size
    lattice = Grid(poly, step)
    X, Y = lattice.X[lattice.mask], lattice.Y[lattice.mask]
    area = polygon_area(poly)
    if X.size == 0:
        return FootprintResult(area, 0.0, 0.0, {}, 0.0, 0.0, {"latticeM": step, "spots": 0})

    signed = col.signed_depth(X, Y)
    depth = np.clip(signed, 0.0, None)
    fill = np.clip(-signed, 0.0, None)
    parts = col.breakdown(X, Y)
    mean_depth = float(depth.mean())
    return FootprintResult(
        area_m2=area,
        cut_m3=area * mean_depth,
        fill_m3=area * float(fill.mean()),
        materials_m3={c: area * float(t.mean()) for c, t in parts.items()},
        mean_depth_m=mean_depth,
        max_depth_m=float(depth.max()),
        detail={"latticeM": step, "spots": int(X.size),
                "sumDepthM": round(float(depth.sum()), 3), "meanDepthM": round(mean_depth, 4),
                "depthPercentiles": {str(p): round(float(np.percentile(depth, p)), 3) for p in (10, 50, 90)},
                "materialMeanThicknessM": {c: round(float(t.mean()), 4) for c, t in parts.items()},
                "formula": "V = A × mean(d) over the spot depths inside the footprint"},
    )


# --------------------------------------------------------------------------- #
#  Method 2 — Simpson's (prismoidal) across parallel sections
# --------------------------------------------------------------------------- #

def _line_segments(poly, axis: str, c: float) -> list[tuple[float, float]]:
    """Where the line x=c (axis 'x') or y=c (axis 'y') lies inside the polygon."""
    p = np.asarray(poly, dtype=float)
    a = 0 if axis == "x" else 1          # coordinate held constant
    b = 1 - a                            # coordinate that runs along the section
    crossings: list[float] = []
    n = len(p)
    for i in range(n):
        p1, p2 = p[i], p[(i + 1) % n]
        u1, u2 = p1[a] - c, p2[a] - c
        if u1 == u2:
            continue
        # half-open rule so a vertex exactly on the line is counted once
        if (u1 <= 0 < u2) or (u2 <= 0 < u1):
            t = u1 / (u1 - u2)
            crossings.append(float(p1[b] + (p2[b] - p1[b]) * t))
    crossings.sort()
    return [(crossings[k], crossings[k + 1]) for k in range(0, len(crossings) - 1, 2)]


def _section(col: Column, axis: str, c: float, segments, sample: float):
    """Cut area, fill area and per-material areas on one cross-section (m²)."""
    codes = col.codes + [UNCLASSIFIED]
    cut = fill = 0.0
    mats = {k: 0.0 for k in codes}
    max_d = 0.0
    for lo, hi in segments:
        length = hi - lo
        if length <= 0:
            continue
        n = max(2, int(np.ceil(length / sample)) + 1)
        s = np.linspace(lo, hi, n)
        X = np.full(n, c) if axis == "x" else s
        Y = s if axis == "x" else np.full(n, c)
        signed = col.signed_depth(X, Y)
        d = np.clip(signed, 0.0, None)
        cut += float(_trapz(d, s))
        fill += float(_trapz(np.clip(-signed, 0.0, None), s))
        max_d = max(max_d, float(d.max()))
        for k, t in col.breakdown(X, Y).items():
            mats[k] += float(_trapz(t, s))
    return cut, fill, mats, max_d


def simpson_method(col: Column, poly, opts: MethodOptions) -> FootprintResult:
    """Simpson's rule across equally spaced parallel sections.

    An even number of intervals is fitted exactly between the footprint's first
    and last extent, so the spacing actually used is the requested one rounded
    down slightly rather than padded with a zero-area station beyond the site.
    """
    axis = opts.section_axis
    minx, miny, maxx, maxy = bbox(poly)
    lo, hi = (minx, maxx) if axis == "x" else (miny, maxy)
    width = hi - lo
    n_int = max(2, int(np.ceil(width / opts.section_spacing_m)))
    if n_int % 2 == 1:
        n_int += 1
    d = width / n_int
    stations = lo + np.arange(n_int + 1) * d

    codes = col.codes + [UNCLASSIFIED]
    areas, fills, max_d = [], [], 0.0
    mat_areas = {k: [] for k in codes}
    rows = []
    for c in stations:
        # the end stations sit exactly on the footprint's extent; evaluate them a
        # hair inside so the boundary edge itself is not lost to the crossing rule
        ce = float(min(max(c, lo + 1e-6), hi - 1e-6))
        segs = _line_segments(poly, axis, ce)
        cut, fill, mats, md = _section(col, axis, ce, segs, opts.section_sample_m)
        areas.append(cut)
        fills.append(fill)
        max_d = max(max_d, md)
        for k in codes:
            mat_areas[k].append(mats[k])
        rows.append({"station": round(float(c), 3), "chainage": round(float(c - lo), 3),
                     "widthM": round(sum(h - l for l, h in segs), 3), "cutAreaM2": round(cut, 3),
                     "fillAreaM2": round(fill, 3),
                     "byMaterialM2": {k: round(mats[k], 3) for k in codes if mats[k] > 1e-9 or k != UNCLASSIFIED}})

    w = np.ones(n_int + 1)
    w[1:-1:2] = 4.0
    w[2:-1:2] = 2.0
    for i, r in enumerate(rows):
        r["weight"] = int(w[i])
        r["weightedM2"] = round(float(w[i] * areas[i]), 3)

    def simpson(vals) -> float:
        return float(d / 3.0 * np.dot(w, np.asarray(vals, dtype=float)))

    area = polygon_area(poly)
    cut = simpson(areas)
    return FootprintResult(
        area_m2=area,
        cut_m3=cut,
        fill_m3=simpson(fills),
        materials_m3={k: simpson(v) for k, v in mat_areas.items()},
        mean_depth_m=cut / area if area > 0 else 0.0,
        max_depth_m=max_d,
        detail={"axis": axis, "spacingM": round(d, 4), "requestedSpacingM": opts.section_spacing_m,
                "sampleM": opts.section_sample_m, "stations": len(stations), "intervals": n_int,
                "sumWeightedM2": round(float(np.dot(w, np.asarray(areas))), 3),
                "sumWeightedByMaterialM2": {k: round(float(np.dot(w, np.asarray(v))), 3) for k, v in mat_areas.items()},
                "formula": "V = d/3 · [A₀ + 4A₁ + 2A₂ + … + 4Aₙ₋₁ + Aₙ]",
                "sections": rows},
    )


# --------------------------------------------------------------------------- #
#  Method 3 — 3D surface-to-surface on a TIN
# --------------------------------------------------------------------------- #

def _orient(ax, ay, bx, by, cx, cy):
    return (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)


def _tri_edges_cross_polygon(tri: np.ndarray, poly: np.ndarray) -> np.ndarray:
    """True for triangles that have an edge crossing a polygon edge. tri: (n,3,2)."""
    n = tri.shape[0]
    m = poly.shape[0]
    A = tri                                            # (n,3,2) edge starts
    B = np.roll(tri, -1, axis=1)                       # (n,3,2) edge ends
    C = poly[None, None, :, :]                         # (1,1,m,2)
    D = np.roll(poly, -1, axis=0)[None, None, :, :]
    Ax, Ay = A[..., 0][..., None], A[..., 1][..., None]   # (n,3,1)
    Bx, By = B[..., 0][..., None], B[..., 1][..., None]
    Cx, Cy, Dx, Dy = C[..., 0], C[..., 1], D[..., 0], D[..., 1]
    o1 = _orient(Ax, Ay, Bx, By, Cx, Cy)
    o2 = _orient(Ax, Ay, Bx, By, Dx, Dy)
    o3 = _orient(Cx, Cy, Dx, Dy, Ax, Ay)
    o4 = _orient(Cx, Cy, Dx, Dy, Bx, By)
    cross = (o1 * o2 < 0) & (o3 * o4 < 0)             # (n,3,m) proper crossings
    return cross.any(axis=(1, 2))


def _points_in_triangles(tri: np.ndarray, pts: np.ndarray) -> np.ndarray:
    """True for triangles containing any of the points. tri: (n,3,2), pts: (m,2)."""
    a, b, c = tri[:, 0, :], tri[:, 1, :], tri[:, 2, :]
    P = pts[None, :, :]
    def o(p, q, r):
        return (q[..., 0] - p[..., 0]) * (r[..., 1] - p[..., 1]) - (q[..., 1] - p[..., 1]) * (r[..., 0] - p[..., 0])
    d1 = o(a[:, None, :], b[:, None, :], P)
    d2 = o(b[:, None, :], c[:, None, :], P)
    d3 = o(c[:, None, :], a[:, None, :], P)
    neg = (d1 < 0) | (d2 < 0) | (d3 < 0)
    pos = (d1 > 0) | (d2 > 0) | (d3 > 0)
    return (~(neg & pos)).any(axis=1)


def _tin_points(col: Column, site, ground: Surface, poly, opts: MethodOptions) -> tuple[np.ndarray, str]:
    pts = list(site.survey.survey_points)
    source = "survey points"
    if not pts and site.survey.contours:
        pts = contour_points(site.survey.contours, step=opts.tin_point_step_m)
        source = "contour vertices"
    if len(pts) < 3:
        # no terrain strings at all: triangulate the engine's ground grid instead
        m = ground.grid.mask
        pts = list(zip(ground.grid.X[m], ground.grid.Y[m], ground.z[m]))
        source = "ground grid (no contours in the survey)"
    P = np.asarray(pts, dtype=float).reshape(-1, 3)
    # close the TIN over the footprint: its outline and a ring just outside it
    ring = np.asarray(densify(list(poly) + [poly[0]], opts.tin_point_step_m), dtype=float)
    minx, miny, maxx, maxy = bbox(poly)
    pad = 2.0 * opts.tin_point_step_m
    frame = np.array([[minx - pad, miny - pad], [maxx + pad, miny - pad],
                      [maxx + pad, maxy + pad], [minx - pad, maxy + pad]])
    extra = np.vstack([ring, frame])
    extra_z = col.ground(extra[:, 0], extra[:, 1])
    P = np.vstack([P, np.column_stack([extra, extra_z])])
    # drop exact duplicates, which upset the triangulation
    P = np.unique(np.round(P, 6), axis=0)
    return P, source


def surface_method(col: Column, poly, opts: MethodOptions, site, ground: Surface) -> FootprintResult:
    """Exact prism volumes on a TIN of the existing ground, clipped to the footprint.

    Triangles fully inside the footprint and wholly in cut integrate exactly
    (area × mean vertex depth). Triangles that straddle the footprint edge, or
    where the ground crosses the design plane, are quartered until they are
    smaller than ``tin_min_area_m2`` and then classified by their centroid.
    """
    P, source = _tin_points(col, site, ground, poly, opts)
    tri_idx = Delaunay(P[:, :2]).simplices
    xy = P[tri_idx][:, :, :2]                        # (n,3,2)
    dz = P[tri_idx][:, :, 2] - col.rl                # signed depth at the vertices
    poly_arr = np.asarray(poly, dtype=float)

    codes = col.codes + [UNCLASSIFIED]
    cut = fill = 0.0
    mats = {k: 0.0 for k in codes}
    max_d = float(np.clip(dz, 0, None).max()) if dz.size else 0.0
    n_tin = xy.shape[0]
    resolved = 0
    levels = 0
    tally = {"exact": [0, 0.0], "refined": [0, 0.0]}     # prisms, m³

    while xy.shape[0]:
        levels += 1
        a, b, c = xy[:, 0], xy[:, 1], xy[:, 2]
        area = 0.5 * np.abs(_orient(a[:, 0], a[:, 1], b[:, 0], b[:, 1], c[:, 0], c[:, 1]))
        inside = np.stack([points_in_polygon(xy[:, k, 0], xy[:, k, 1], poly_arr) for k in range(3)], axis=1)
        all_in = inside.all(axis=1)
        all_out = ~inside.any(axis=1)
        touches = _points_in_triangles(xy, poly_arr) | _tri_edges_cross_polygon(xy, poly_arr)
        edge_mixed = ~(all_in | all_out) | touches
        sign_mixed = (dz.min(axis=1) < 0) & (dz.max(axis=1) > 0)
        small = area <= opts.tin_min_area_m2

        drop = all_out & ~touches
        exact = all_in & ~touches & ~sign_mixed
        by_centroid = ~drop & ~exact & small
        split = ~drop & ~exact & ~small

        def accumulate(sel, weight_inside=None):
            nonlocal cut, fill, resolved
            bucket = "refined" if weight_inside is not None else "exact"
            if not sel.any():
                return
            A = area[sel]
            D = dz[sel]
            cen = xy[sel].mean(axis=1)
            if weight_inside is not None:
                keep = points_in_polygon(cen[:, 0], cen[:, 1], poly_arr)
                A, D, cen = A[keep], D[keep], cen[keep]
                if A.size == 0:
                    return
            depth_mean = np.clip(D, 0.0, None).mean(axis=1)
            fill_mean = np.clip(-D, 0.0, None).mean(axis=1)
            v = A * depth_mean
            cut += float(v.sum())
            fill += float((A * fill_mean).sum())
            resolved += int(A.size)
            tally[bucket][0] += int(A.size)
            tally[bucket][1] += float(v.sum())
            parts = col.breakdown(cen[:, 0], cen[:, 1])
            depth_c = np.clip(col.signed_depth(cen[:, 0], cen[:, 1]), 0.0, None)
            with np.errstate(divide="ignore", invalid="ignore"):
                for k in codes:
                    frac = np.where(depth_c > 1e-9, parts[k] / depth_c, 0.0)
                    mats[k] += float((v * frac).sum())
            # where the centroid column has no depth but the prism does, keep the volume classified
            missing = v[depth_c <= 1e-9].sum()
            if missing > 0:
                mats[UNCLASSIFIED] += float(missing)

        accumulate(exact)
        accumulate(by_centroid, weight_inside=True)

        if not split.any():
            break
        # quarter the remaining triangles: corners plus edge midpoints (z is linear on a face)
        T = xy[split]
        Z = dz[split]
        mab, mbc, mca = (T[:, 0] + T[:, 1]) / 2, (T[:, 1] + T[:, 2]) / 2, (T[:, 2] + T[:, 0]) / 2
        zab, zbc, zca = (Z[:, 0] + Z[:, 1]) / 2, (Z[:, 1] + Z[:, 2]) / 2, (Z[:, 2] + Z[:, 0]) / 2
        xy = np.concatenate([
            np.stack([T[:, 0], mab, mca], axis=1),
            np.stack([mab, T[:, 1], mbc], axis=1),
            np.stack([mca, mbc, T[:, 2]], axis=1),
            np.stack([mab, mbc, mca], axis=1),
        ])
        dz = np.concatenate([
            np.stack([Z[:, 0], zab, zca], axis=1),
            np.stack([zab, Z[:, 1], zbc], axis=1),
            np.stack([zca, zbc, Z[:, 2]], axis=1),
            np.stack([zab, zbc, zca], axis=1),
        ])

    area = polygon_area(poly)
    return FootprintResult(
        area_m2=area,
        cut_m3=cut,
        fill_m3=fill,
        materials_m3=mats,
        mean_depth_m=cut / area if area > 0 else 0.0,
        max_depth_m=max_d,
        detail={"tinPoints": int(P.shape[0]), "tinTriangles": int(n_tin), "tinSource": source,
                "prismsResolved": int(resolved), "refinementLevels": int(levels),
                "minTriangleM2": opts.tin_min_area_m2, "pointStepM": opts.tin_point_step_m,
                "exactPrisms": tally["exact"][0], "exactVolumeM3": round(tally["exact"][1], 3),
                "refinedPrisms": tally["refined"][0], "refinedVolumeM3": round(tally["refined"][1], 3),
                "formula": "V = Σ prisms  A_tri × mean(z_ground − FRL) over the clipped TIN"},
    )


# --------------------------------------------------------------------------- #
#  Runner
# --------------------------------------------------------------------------- #

@dataclass
class Context:
    """The ground model behind a calculation — kept so a report can draw from it."""
    grid: Grid
    ground: Surface
    model: GroundModel
    col: Column
    design_rl: float
    exc_poly: list
    work_poly: list


def prepare(site, config=None) -> Context:
    from ..config import EngineConfig
    config = config or EngineConfig()
    if not site.survey.boundary:
        raise ValueError("The payload has no plot boundary.")
    exc_poly = site.survey.excavation_boundary or site.survey.boundary
    work_poly = site.survey.working_area_boundary or exc_poly
    design_rl = site.design_rl()
    if design_rl is None:
        raise ValueError("No FRL / formation level in the payload — nothing to excavate to.")
    grid = Grid(site.survey.boundary, config.cell_size)
    ground = ground_surface(site, grid, config)
    model = build_ground_model(site, grid, ground, config)
    return Context(grid, ground, model, Column(model, design_rl), design_rl, exc_poly, work_poly)


def calculate(site, config=None, methods=("average", "simpson", "surface"),
              options: MethodOptions | dict | None = None, context: Context | None = None) -> dict:
    """Run the chosen methods on a validated site and return a JSON-ready result."""
    from ..config import EngineConfig
    config = config or EngineConfig()
    opts = options if isinstance(options, MethodOptions) else MethodOptions.from_dict(options)
    chosen = [m for m in methods if m in METHODS]
    unknown = [m for m in methods if m not in METHODS]
    if not chosen:
        raise ValueError(f"No known method requested; choose from {', '.join(METHODS)}")

    ctx = context or prepare(site, config)
    grid, ground, model, col = ctx.grid, ctx.ground, ctx.model, ctx.col
    design_rl, exc_poly, work_poly = ctx.design_rl, ctx.exc_poly, ctx.work_poly

    notes = list(model.notes)
    if "ground grid" in ground.source or "borehole" in ground.source:
        notes.append("Existing ground is interpolated from borehole ground levels only — the survey "
                     "carried no contours, so every method is working from an approximate surface.")

    results: list[MethodResult] = []
    for m in chosen:
        if m == "average":
            e = average_method(col, exc_poly, opts)
            w = average_method(col, work_poly, opts)
            mn = [f"Spot depths every {e.detail['latticeM']:g} m; volume is the exact footprint area × mean depth."]
        elif m == "simpson":
            e = simpson_method(col, exc_poly, opts)
            w = simpson_method(col, work_poly, opts)
            axis_txt = "N–S sections at constant easting" if opts.section_axis == "x" else "E–W sections at constant northing"
            mn = [f"{e.detail['stations']} {axis_txt}, {e.detail['spacingM']:g} m apart, "
                  f"sampled every {opts.section_sample_m:g} m along each section."]
            if abs(e.detail["spacingM"] - opts.section_spacing_m) > 1e-6:
                mn.append(f"Spacing adjusted from {opts.section_spacing_m:g} m so an even number of "
                          "intervals spans the footprint exactly, as Simpson's rule requires.")
        else:
            e = surface_method(col, exc_poly, opts, site, ground)
            w = surface_method(col, work_poly, opts, site, ground)
            mn = [f"TIN of {e.detail['tinTriangles']:,} triangles from {e.detail['tinSource']}; "
                  f"boundary prisms refined to {opts.tin_min_area_m2:g} m² before clipping."]
        if not site.soil_investigation_available or not model.columns:
            mn.append("No soil investigation in use — the whole cut is reported as "
                      f"{config.material_name(config.assumed_soil_code)}.")
        results.append(MethodResult(m, METHODS[m], e, w, mn))

    names = dict(config.material_names)
    names[UNCLASSIFIED] = "Unclassified (below logged depth)"
    totals = [r.working.cut_m3 for r in results]          # the whole dig: footprint + working strip
    fills = [r.working.fill_m3 for r in results]          # the same footprint, where ground sits below the FRL
    spread = (max(totals) - min(totals)) if totals else 0.0
    fill_spread = (max(fills) - min(fills)) if fills else 0.0
    return {
        "designRL": round(design_rl, 3),
        "roadRL": site.project.road_rl,
        "podiumRL": site.project.podium_rl,
        "referenceLevel": site.project.reference,                 # "road" | "podium" — what every depth was measured from
        "referenceRL": site.project.datum_rl,
        "areas": {
            "plotM2": round(polygon_area(site.survey.boundary), 2),
            "excavationM2": round(polygon_area(exc_poly), 2),
            "workingAreaM2": round(polygon_area(work_poly), 2),
            "workingStripM2": round(polygon_area(work_poly) - polygon_area(exc_poly), 2),
            "notExcavatedM2": round(polygon_area(site.survey.boundary) - polygon_area(work_poly), 2),
        },
        "ground": {"source": ground.source, **{k: (round(v, 3) if v is not None else None)
                                              for k, v in ground.stats().items()}},
        "materials": [{"code": c, "name": names.get(c, c)} for c in col.codes],
        "soilInvestigationUsed": bool(site.soil_investigation_available and model.columns),
        "methods": [r.as_dict(names) for r in results],
        "comparison": {
            "minCutM3": round(min(totals), 2) if totals else None,
            "maxCutM3": round(max(totals), 2) if totals else None,
            "spreadM3": round(spread, 2),
            "spreadPct": round(100.0 * spread / max(totals), 2) if totals and max(totals) > 0 else 0.0,
            "minFillM3": round(min(fills), 2) if fills else None,
            "maxFillM3": round(max(fills), 2) if fills else None,
            "fillSpreadM3": round(fill_spread, 2),
            "fillSpreadPct": round(100.0 * fill_spread / max(fills), 2) if fills and max(fills) > 0 else 0.0,
        },
        "notes": notes,
        "ignoredMethods": unknown,
        "options": {"sectionSpacingM": opts.section_spacing_m, "sectionAxis": opts.section_axis,
                    "sectionSampleM": opts.section_sample_m,
                    "latticeM": opts.lattice_m or config.cell_size,
                    "tinPointStepM": opts.tin_point_step_m, "tinMinAreaM2": opts.tin_min_area_m2},
    }
