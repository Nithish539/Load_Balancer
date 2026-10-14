"""Where the ground model is evidence-based and where it is extrapolation.

Confidence is banded on distance to the nearest borehole, scaled by the mean
bore spacing of the investigation, so the same rules work on a tight residential
plot and a spread-out industrial site.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from .geometry import Grid
from .interpolation import mean_sample_spacing


@dataclass
class ConfidenceResult:
    grid: Grid
    distance: np.ndarray
    classes: np.ndarray            # 0 high, 1 medium, 2 low
    spacing_m: float
    high_radius_m: float
    medium_radius_m: float
    area_m2: dict[str, float]
    volume_m3: dict[str, float]

    def area_fraction(self) -> dict[str, float]:
        total = sum(self.area_m2.values()) or 1.0
        return {k: v / total for k, v in self.area_m2.items()}


def compute_confidence(bores, grid: Grid, config, cut_depth: np.ndarray | None = None,
                       mask: np.ndarray | None = None) -> ConfidenceResult:
    pts = np.array([[b.x, b.y] for b in bores], dtype=float)
    if len(pts) == 0:
        raise ValueError("no bore points")

    spacing = mean_sample_spacing(pts) if len(pts) > 1 else grid.cell_size * 10
    high_r = config.confidence_high * spacing
    med_r = config.confidence_medium * spacing

    d, _ = cKDTree(pts).query(np.column_stack([grid.X.ravel(), grid.Y.ravel()]), k=1)
    d = d.reshape(grid.X.shape)

    classes = np.full(d.shape, 2, dtype=int)
    classes[d <= med_r] = 1
    classes[d <= high_r] = 0

    area_mask = grid.mask if mask is None else (mask & grid.mask)
    labels = {0: "high", 1: "medium", 2: "low"}
    area, volume = {}, {}
    for k, name in labels.items():
        sel = (classes == k) & area_mask
        area[name] = float(sel.sum()) * grid.cell_area
        volume[name] = float(np.sum(cut_depth[sel]) * grid.cell_area) if cut_depth is not None else 0.0

    return ConfidenceResult(grid, d, classes, spacing, high_r, med_r, area, volume)
