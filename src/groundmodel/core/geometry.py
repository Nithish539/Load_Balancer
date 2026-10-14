"""Polygon geometry, ported from the UI so both ends compute the same areas.

`offset_polygon` reproduces the browser's variable N/S/E/W setback offset: each
edge is pushed inward by a distance blended from its outward normal, then
consecutive edge lines are intersected.
"""
from __future__ import annotations

import numpy as np

Point = tuple[float, float]


def polygon_area(poly) -> float:
    """Shoelace area (always positive)."""
    p = np.asarray(poly, dtype=float)
    x, y = p[:, 0], p[:, 1]
    return float(abs(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) / 2.0)


def bbox(poly) -> tuple[float, float, float, float]:
    p = np.asarray(poly, dtype=float)
    return float(p[:, 0].min()), float(p[:, 1].min()), float(p[:, 0].max()), float(p[:, 1].max())


def is_ccw(poly) -> bool:
    p = np.asarray(poly, dtype=float)
    x, y = p[:, 0], p[:, 1]
    return float(np.dot(x, np.roll(y, -1)) - np.dot(np.roll(x, -1), y)) > 0


def points_in_polygon(xs, ys, poly) -> np.ndarray:
    """Vectorised even-odd test. xs/ys are arrays of any matching shape."""
    xs = np.asarray(xs, dtype=float)
    ys = np.asarray(ys, dtype=float)
    p = np.asarray(poly, dtype=float)
    inside = np.zeros(xs.shape, dtype=bool)
    n = len(p)
    j = n - 1
    for i in range(n):
        xi, yi = p[i]
        xj, yj = p[j]
        cond = ((yi > ys) != (yj > ys))
        with np.errstate(divide="ignore", invalid="ignore"):
            xint = (xj - xi) * (ys - yi) / np.where(yj - yi == 0, np.nan, yj - yi) + xi
        inside ^= cond & (xs < xint)
        j = i
    return inside


def point_in_polygon(pt: Point, poly) -> bool:
    return bool(points_in_polygon(np.array([pt[0]]), np.array([pt[1]]), poly)[0])


def clean_polygon(poly, eps: float = 1e-6) -> list[Point]:
    """Drop repeated consecutive vertices and a closing vertex that repeats the first."""
    out: list[Point] = []
    for q in poly:
        pt = (float(q[0]), float(q[1]))
        if out and abs(out[-1][0] - pt[0]) < eps and abs(out[-1][1] - pt[1]) < eps:
            continue
        out.append(pt)
    while len(out) > 1 and abs(out[0][0] - out[-1][0]) < eps and abs(out[0][1] - out[-1][1]) < eps:
        out.pop()
    return out


def _seg_intersect(a, b, c, d):
    den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
    if abs(den) < 1e-12:
        return None
    t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
    u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
    if t <= 1e-9 or t >= 1 - 1e-9 or u <= 1e-9 or u >= 1 - 1e-9:
        return None
    return (a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t)


def _crossings(a, b, poly) -> list[float]:
    """Parameters along a->b where it crosses the outline of `poly`."""
    ts: set[float] = set()
    n = len(poly)
    for j in range(n):
        c, d = poly[j], poly[(j + 1) % n]
        den = (b[0] - a[0]) * (d[1] - c[1]) - (b[1] - a[1]) * (d[0] - c[0])
        if abs(den) < 1e-12:
            continue
        t = ((c[0] - a[0]) * (d[1] - c[1]) - (c[1] - a[1]) * (d[0] - c[0])) / den
        u = ((c[0] - a[0]) * (b[1] - a[1]) - (c[1] - a[1]) * (b[0] - a[0])) / den
        if 0.0 <= t <= 1.0 and 0.0 <= u <= 1.0:
            ts.add(t)
    return sorted(ts)


def clip_polyline(points, poly) -> list[list[Point]]:
    """The parts of a polyline that lie inside a polygon.

    One polyline in, zero or more out: a line that leaves and re-enters comes
    back as separate runs. Cut ends land exactly on the outline rather than on
    the nearest vertex, so a contour stops at the boundary instead of a lattice
    step short of it.
    """
    pts = [(float(x), float(y)) for x, y in points]
    if len(pts) < 2:
        return []

    pieces: list[tuple[Point, Point]] = []
    for a, b in zip(pts, pts[1:]):
        ts = _crossings(a, b, poly)
        edges = [0.0] + [t for t in ts if 0.0 < t < 1.0] + [1.0]
        for t0, t1 in zip(edges, edges[1:]):
            if t1 - t0 < 1e-12:
                continue
            pieces.append((
                (a[0] + (b[0] - a[0]) * t0, a[1] + (b[1] - a[1]) * t0),
                (a[0] + (b[0] - a[0]) * t1, a[1] + (b[1] - a[1]) * t1),
            ))
    if not pieces:
        return []

    mids = np.array([[(p[0] + q[0]) / 2.0, (p[1] + q[1]) / 2.0] for p, q in pieces])
    inside = points_in_polygon(mids[:, 0], mids[:, 1], poly)

    out: list[list[Point]] = []
    run: list[Point] = []
    for (p, q), keep in zip(pieces, inside):
        if keep:
            if not run:
                run = [p]
            run.append(q)
        elif run:
            out.append(run)
            run = []
    if run:
        out.append(run)
    return [r for r in out if len(r) > 1]


def _dist_to_seg(p, a, b) -> float:
    vx, vy = b[0] - a[0], b[1] - a[1]
    l2 = vx * vx + vy * vy
    t = max(0.0, min(1.0, ((p[0] - a[0]) * vx + (p[1] - a[1]) * vy) / l2)) if l2 else 0.0
    return ((p[0] - a[0] - vx * t) ** 2 + (p[1] - a[1] - vy * t) ** 2) ** 0.5


def dist_to_polygon(p, poly) -> float:
    """Shortest distance from a point to the outline of a polygon."""
    n = len(poly)
    return min(_dist_to_seg(p, poly[j], poly[i]) for i, j in zip(range(n), [n - 1] + list(range(n - 1))))


def polygon_self_intersects(poly) -> bool:
    """Does the outline cross itself? (a drawing fault the offsets cannot recover from)"""
    p = clean_polygon(poly)
    n = len(p)
    for i in range(n):
        for j in range(i + 2, n):
            if i == 0 and j == n - 1:
                continue
            if _seg_intersect(p[i], p[(i + 1) % n], p[j], p[(j + 1) % n]) is not None:
                return True
    return False


def simplify_polygon(poly, eps: float = 1e-3) -> list[Point]:
    """Drop tiny edges and straight-through vertices — the two things that turn an offset into a spike."""
    pts = clean_polygon(poly, eps)
    for _ in range(len(pts) + 5):
        if len(pts) <= 3:
            break
        n = len(pts)
        removed = False
        for i in range(n):
            a, b, c = pts[(i - 1) % n], pts[i], pts[(i + 1) % n]
            abx, aby, bcx, bcy = b[0] - a[0], b[1] - a[1], c[0] - b[0], c[1] - b[1]
            la, lb = (abx * abx + aby * aby) ** 0.5, (bcx * bcx + bcy * bcy) ** 0.5
            sin_a = abs(abx * bcy - aby * bcx) / (la * lb) if la and lb else 0.0
            if la < eps or lb < eps or (sin_a < 1e-4 and abx * bcx + aby * bcy > 0):
                del pts[i]
                removed = True
                break
        if not removed:
            break
    return pts


def _remove_loops(pts):
    """Cut out the loops an offset leaves at notches narrower than the offset; keep the larger piece."""
    pts = list(pts)
    for _ in range(50):
        n = len(pts)
        cut = None
        for i in range(n):
            for j in range(i + 2, n):
                if i == 0 and j == n - 1:
                    continue
                x = _seg_intersect(pts[i], pts[(i + 1) % n], pts[j], pts[(j + 1) % n])
                if x is not None:
                    cut = (i, j, x)
                    break
            if cut:
                break
        if not cut:
            return pts
        i, j, x = cut
        inner = [x] + pts[i + 1:j + 1]
        outer = pts[:i + 1] + [x] + pts[j + 1:]
        pts = outer if polygon_area(outer) >= polygon_area(inner) else inner
        if len(pts) < 3:
            return pts
    return pts


def _remove_spikes(pts, eps: float = 1e-6):
    pts = list(pts)
    for _ in range(len(pts) + 5):
        if len(pts) <= 3:
            break
        n = len(pts)
        cut = False
        for i in range(n):
            a, c = pts[(i - 1) % n], pts[(i + 1) % n]
            if abs(a[0] - c[0]) < eps and abs(a[1] - c[1]) < eps:
                del pts[i]
                cut = True
                break
        if not cut:
            break
        pts = clean_polygon(pts, eps)
    return pts


def offset_polygon(poly, north: float, south: float, east: float, west: float, outward: bool = False):
    """Offset with a different distance per compass direction — inward by
    default (plot boundary → excavation boundary), outward when asked
    (excavation boundary → working area).

    Mirrors `offsetPoly()` in the UI: each edge is shifted by
    |nx|·(east|west) + |ny|·(north|south) along its outward unit normal;
    consecutive shifted edges are joined with a mitre (a bevel when the mitre
    would run away), loops at narrow notches are cut out, vertices that end up
    on the wrong side of the original outline are dropped, and the result must
    lie fully inside (inward) or contain (outward) the original — otherwise []
    is returned so the caller can report an outline that cannot be offset.
    """
    src = simplify_polygon(poly)
    n = len(src)
    if n < 3:
        return []
    sign = -1.0 if outward else 1.0
    dmin, dmax = min(north, south, east, west), max(north, south, east, west)
    if dmax <= 0:
        return [tuple(q) for q in src]
    ccw = is_ccw(src)

    segs = []
    for i in range(n):
        ax, ay = src[i]
        bx, by = src[(i + 1) % n]
        ex, ey = bx - ax, by - ay
        length = (ex * ex + ey * ey) ** 0.5 or 1.0
        ex, ey = ex / length, ey / length
        nx, ny = (ey, -ex) if ccw else (-ey, ex)      # outward normal
        d = sign * (abs(nx) * (east if nx > 0 else west) + abs(ny) * (north if ny > 0 else south))
        segs.append((ax - nx * d, ay - ny * d, bx - nx * d, by - ny * d, ex, ey, abs(d)))

    raw = []
    for i in range(n):
        ax1, ay1, bx1, by1, dx1, dy1, d1 = segs[(i - 1) % n]
        ax2, ay2, bx2, by2, dx2, dy2, d2 = segs[i]
        vx, vy = src[i]
        den = dx1 * dy2 - dy1 * dx2
        limit = 3 * max(d1, d2) + 1e-9
        if abs(den) > 1e-12:
            t = ((ax2 - ax1) * dy2 - (ay2 - ay1) * dx2) / den
            X = (ax1 + dx1 * t, ay1 + dy1 * t)
            if ((X[0] - vx) ** 2 + (X[1] - vy) ** 2) ** 0.5 <= limit:
                raw.append(X)
                continue
        raw.append((bx1, by1))
        raw.append((ax2, ay2))

    pts = _remove_loops(clean_polygon(raw))
    pts = [q for q in pts if point_in_polygon(q, src) == (not outward) and dist_to_polygon(q, src) >= dmin * 0.999 - 1e-6]
    pts = _remove_spikes(_remove_loops(clean_polygon(pts)))
    if len(pts) < 3:
        return []
    a0, a1 = polygon_area(src), polygon_area(pts)
    if not outward and (a1 > a0 + 1e-6 or not all(point_in_polygon(q, src) for q in pts)):
        return []
    if outward and (a1 < a0 - 1e-6 or not all(point_in_polygon(q, pts) for q in src)):
        return []
    return pts


class Grid:
    """Regular calculation grid clipped to a polygon."""

    def __init__(self, poly, cell_size: float, pad: float = 0.0):
        minx, miny, maxx, maxy = bbox(poly)
        minx, miny = minx - pad, miny - pad
        maxx, maxy = maxx + pad, maxy + pad
        self.cell_size = float(cell_size)
        self.nx = max(1, int(np.ceil((maxx - minx) / cell_size)))
        self.ny = max(1, int(np.ceil((maxy - miny) / cell_size)))
        # cell centres
        self.x = minx + (np.arange(self.nx) + 0.5) * cell_size
        self.y = miny + (np.arange(self.ny) + 0.5) * cell_size
        self.X, self.Y = np.meshgrid(self.x, self.y)
        self.origin = (minx, miny)
        self.polygon = [tuple(map(float, q)) for q in poly]
        self.mask = points_in_polygon(self.X, self.Y, self.polygon)

    @property
    def cell_area(self) -> float:
        return self.cell_size ** 2

    @property
    def masked_area(self) -> float:
        return float(self.mask.sum()) * self.cell_area

    @property
    def extent(self):
        minx, miny = self.origin
        return (minx, minx + self.nx * self.cell_size, miny, miny + self.ny * self.cell_size)

    def points(self):
        """(N, 2) array of the cell centres inside the polygon."""
        return np.column_stack([self.X[self.mask], self.Y[self.mask]])

    def sub_mask(self, poly) -> np.ndarray:
        return points_in_polygon(self.X, self.Y, poly)

    def __repr__(self) -> str:
        return (f"Grid({self.nx}x{self.ny} @ {self.cell_size} m, "
                f"{int(self.mask.sum())} cells inside, {self.masked_area:,.0f} m²)")
