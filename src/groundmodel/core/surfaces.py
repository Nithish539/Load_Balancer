"""Gridded surfaces: existing ground, every stratum contact, rockhead, groundwater."""
from __future__ import annotations

from dataclasses import dataclass, replace

import numpy as np

from .geometry import Grid
from .interpolation import Interpolator
from ..models import Contour, densify


@dataclass
class Surface:
    """A single elevation grid — one entry in the stack of ground surfaces."""
    name: str
    grid: Grid
    z: np.ndarray
    source: str = ""
    present: np.ndarray | None = None      # False where the stratum is absent

    def __post_init__(self):
        self.z = np.asarray(self.z, dtype=float)
        if self.present is None:
            self.present = np.ones_like(self.z, dtype=bool)

    def at(self, X, Y) -> np.ndarray:
        """Nearest-cell sampling, for sections and spot levels."""
        gx = np.clip(((np.asarray(X) - self.grid.origin[0]) / self.grid.cell_size - 0.5).round().astype(int),
                     0, self.grid.nx - 1)
        gy = np.clip(((np.asarray(Y) - self.grid.origin[1]) / self.grid.cell_size - 0.5).round().astype(int),
                     0, self.grid.ny - 1)
        return self.z[gy, gx]

    def stats(self, mask: np.ndarray | None = None) -> dict:
        m = self.grid.mask if mask is None else (mask & self.grid.mask)
        vals = self.z[m]
        if vals.size == 0:
            return {"min": None, "max": None, "mean": None}
        return {"min": float(vals.min()), "max": float(vals.max()), "mean": float(vals.mean())}

    def clipped_below(self, other: "Surface", gap: float = 0.0) -> "Surface":
        """Force this surface to sit at or below `other` — stops contacts crossing."""
        return Surface(self.name, self.grid, np.minimum(self.z, other.z - gap), self.source, self.present)

    def to_xyz(self, mask: np.ndarray | None = None) -> np.ndarray:
        m = self.grid.mask if mask is None else (mask & self.grid.mask)
        return np.column_stack([self.grid.X[m], self.grid.Y[m], self.z[m]])


def surface_from_points(name: str, grid: Grid, points, config, source: str = "") -> Surface:
    """Interpolate scattered XYZ onto the calculation grid."""
    pts = np.asarray(points, dtype=float).reshape(-1, 3)
    interp = Interpolator(pts[:, :2], pts[:, 2], method=config.interpolation,
                          power=config.idw_power, neighbours=config.idw_neighbours)
    return Surface(name, grid, interp(grid.X, grid.Y), source or f"{len(pts)} points")


def contour_points(contours: list[Contour], step: float) -> list[tuple[float, float, float]]:
    """Sample contour polylines into XYZ, the usual way a DTM is built from CAD."""
    out: list[tuple[float, float, float]] = []
    for c in contours:
        if len(c.points) < 2:
            out.extend((p[0], p[1], c.elev) for p in c.points)
            continue
        for x, y in densify(c.points, step):
            out.append((x, y, c.elev))
    return out


def ground_surface(site, grid: Grid, config) -> Surface:
    """Existing ground DTM.

    Contours (or survey points) give a true terrain model. Borehole ground
    levels are only an approximation of the surface and are used when nothing
    better exists — the run flags this in its assumptions.
    """
    survey_pts: list[tuple[float, float, float]] = list(site.survey.survey_points)
    if not survey_pts and site.survey.contours:
        survey_pts = contour_points(site.survey.contours, step=max(grid.cell_size, 2.0))

    use_survey = config.ground_source in ("auto", "survey") and len(survey_pts) >= 3
    if config.ground_source == "boreholes":
        use_survey = False

    if use_survey:
        method = config.ground_interpolation or config.interpolation
        cfg = replace(config, interpolation=method)
        return surface_from_points(
            "Existing ground", grid, survey_pts, cfg,
            source=f"survey / contours ({len(survey_pts)} points, {method.upper()} triangulation)")

    pts = site.ground_points()
    if len(pts) < 1:
        raise ValueError("No survey data and no bore ground levels — cannot build a ground surface.")
    return surface_from_points("Existing ground", grid, pts, config,
                               source=f"borehole ground levels ({len(pts)} points) — approximate")


def plane(name: str, grid: Grid, rl: float, source: str = "design level") -> Surface:
    return Surface(name, grid, np.full((grid.ny, grid.nx), float(rl)), source)


def volume_between(upper: Surface, lower: Surface, mask: np.ndarray) -> float:
    """In-situ volume between two surfaces over the masked cells, m³."""
    t = np.clip(upper.z - lower.z, 0.0, None)
    return float(np.sum(t[mask]) * upper.grid.cell_area)
