"""Scattered-point interpolation used for every surface in the model.

IDW is the default because it degrades gracefully with the handful of boreholes
a normal investigation provides. `linear` (Delaunay) is available where survey
coverage is dense; both fall back to nearest-neighbour outside the data hull,
which is flagged in the confidence map rather than hidden.
"""
from __future__ import annotations

import numpy as np
from scipy.spatial import cKDTree

try:  # SciPy's Delaunay interpolator is optional at runtime
    from scipy.interpolate import LinearNDInterpolator
except Exception:  # pragma: no cover
    LinearNDInterpolator = None


class Interpolator:
    """Fits scattered (x, y, z) samples and evaluates them on any grid."""

    def __init__(self, points, values, method: str = "idw", power: float = 2.0, neighbours: int = 8):
        self.points = np.asarray(points, dtype=float).reshape(-1, 2)
        self.values = np.asarray(values, dtype=float).ravel()
        if len(self.points) != len(self.values):
            raise ValueError("points and values must be the same length")
        if len(self.points) == 0:
            raise ValueError("no samples to interpolate")
        self.method = method
        self.power = power
        self.neighbours = max(1, min(neighbours, len(self.points)))
        self.tree = cKDTree(self.points)
        self._linear = None
        if method == "linear" and LinearNDInterpolator is not None and len(self.points) >= 3:
            try:
                self._linear = LinearNDInterpolator(self.points, self.values)
            except Exception:
                self._linear = None

    def __call__(self, X, Y) -> np.ndarray:
        X = np.asarray(X, dtype=float)
        Y = np.asarray(Y, dtype=float)
        shape = X.shape
        q = np.column_stack([X.ravel(), Y.ravel()])

        if self.method == "nearest" or len(self.points) == 1:
            _, idx = self.tree.query(q, k=1)
            return self.values[idx].reshape(shape)

        if self._linear is not None:
            z = self._linear(q)
            gaps = ~np.isfinite(z)
            if gaps.any():                       # outside the hull → nearest
                _, idx = self.tree.query(q[gaps], k=1)
                z[gaps] = self.values[idx]
            return z.reshape(shape)

        # inverse distance weighting on the k nearest samples
        k = self.neighbours
        dist, idx = self.tree.query(q, k=k)
        if k == 1:
            dist = dist[:, None]
            idx = idx[:, None]
        exact = dist < 1e-9
        with np.errstate(divide="ignore"):
            w = 1.0 / np.power(dist, self.power)
        w[exact] = 1.0
        rows = exact.any(axis=1)
        w[rows] = exact[rows]                    # a sample sitting on the node wins outright
        z = np.sum(w * self.values[idx], axis=1) / np.sum(w, axis=1)
        return z.reshape(shape)

    def distance_to_data(self, X, Y) -> np.ndarray:
        q = np.column_stack([np.asarray(X).ravel(), np.asarray(Y).ravel()])
        d, _ = self.tree.query(q, k=1)
        return d.reshape(np.asarray(X).shape)


def mean_sample_spacing(points) -> float:
    """Mean nearest-neighbour distance — the natural scale of an investigation."""
    p = np.asarray(points, dtype=float).reshape(-1, 2)
    if len(p) < 2:
        return float("nan")
    tree = cKDTree(p)
    d, _ = tree.query(p, k=2)
    return float(np.mean(d[:, 1]))
