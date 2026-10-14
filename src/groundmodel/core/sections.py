"""Vertical sections through the ground model — ground, strata, water, formations."""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

from .strata import GroundModel


@dataclass
class Section:
    name: str
    chainage: np.ndarray                       # distance along the line, m
    xy: np.ndarray                             # sampled coordinates
    ground: np.ndarray
    strata: dict[str, tuple[np.ndarray, np.ndarray]] = field(default_factory=dict)  # code -> (top, base)
    groundwater: np.ndarray | None = None
    formations: list[tuple[str, float]] = field(default_factory=list)
    nearby_bores: list[tuple[str, float, float]] = field(default_factory=list)      # id, chainage, offset

    @property
    def length(self) -> float:
        return float(self.chainage[-1]) if len(self.chainage) else 0.0


def extract_section(model: GroundModel, line, site=None, name: str = "Section",
                    step: float = 1.0, bore_window: float = 25.0) -> Section:
    """Sample the model along a polyline given as [(x, y), (x, y), ...]."""
    pts = np.asarray(line, dtype=float).reshape(-1, 2)
    if len(pts) < 2:
        raise ValueError("a section needs at least two points")

    xs, ys, ch = [], [], []
    run = 0.0
    for i in range(len(pts) - 1):
        a, b = pts[i], pts[i + 1]
        seg = float(np.hypot(*(b - a)))
        n = max(1, int(seg / step))
        for k in range(n):
            t = k / n
            xs.append(a[0] + (b[0] - a[0]) * t)
            ys.append(a[1] + (b[1] - a[1]) * t)
            ch.append(run + seg * t)
        run += seg
    xs.append(pts[-1][0]); ys.append(pts[-1][1]); ch.append(run)

    X, Y, C = np.array(xs), np.array(ys), np.array(ch)
    sec = Section(name, C, np.column_stack([X, Y]), model.ground.at(X, Y))

    for s in model.strata:
        sec.strata[s.code] = (s.top.at(X, Y), s.base.at(X, Y))
    if model.groundwater is not None:
        sec.groundwater = model.groundwater.at(X, Y)

    if site is not None:
        sec.formations = [(f"B{b.level}", float(b.formation_rl)) for b in site.basements]
        for b in site.bores:
            d = np.hypot(X - b.x, Y - b.y)
            i = int(np.argmin(d))
            if d[i] <= bore_window:
                sec.nearby_bores.append((b.id, float(C[i]), float(d[i])))
    return sec


def cross_section_lines(polygon, n: int = 2) -> list[list[tuple[float, float]]]:
    """Default section lines: `n` evenly spaced cuts across the site, W→E."""
    p = np.asarray(polygon, dtype=float)
    minx, maxx = p[:, 0].min(), p[:, 0].max()
    miny, maxy = p[:, 1].min(), p[:, 1].max()
    lines = []
    for i in range(n):
        y = miny + (maxy - miny) * (i + 1) / (n + 1)
        lines.append([(minx, y), (maxx, y)])
    return lines
