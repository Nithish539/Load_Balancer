"""Result export: JSON, surface grids, XYZ point clouds and polyline DXF."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from ..core.surfaces import Surface


def write_json(path: str | Path, data: dict) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, default=_default)
    return path


def _default(o):
    if isinstance(o, (np.floating, np.integer)):
        return o.item()
    if isinstance(o, np.ndarray):
        return o.tolist()
    raise TypeError(f"not serialisable: {type(o)}")


def write_surface_xyz(path: str | Path, surface: Surface, mask=None) -> Path:
    """XYZ point file — imports straight into Civil 3D as a surface definition."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    xyz = surface.to_xyz(mask)
    np.savetxt(path, xyz, fmt="%.3f", delimiter=",", header="x,y,z", comments="")
    return path


def write_surface_asc(path: str | Path, surface: Surface) -> Path:
    """ESRI ASCII grid — for QGIS/ArcGIS."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    g = surface.grid
    z = np.where(g.mask, surface.z, -9999.0)[::-1]      # ASC is written top row first
    header = (f"ncols {g.nx}\nnrows {g.ny}\n"
              f"xllcorner {g.origin[0]:.3f}\nyllcorner {g.origin[1]:.3f}\n"
              f"cellsize {g.cell_size:.3f}\nNODATA_value -9999\n")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(header)
        np.savetxt(fh, z, fmt="%.3f")
    return path


def write_polyline_dxf(path: str | Path, polylines: dict[str, list], elevation: float = 0.0) -> Path:
    """Minimal ASCII DXF with one LWPOLYLINE per named layer (boundary, excavation line)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = ["0", "SECTION", "2", "ENTITIES"]
    for layer, pts in polylines.items():
        out += ["0", "LWPOLYLINE", "8", layer, "90", str(len(pts)), "70", "1", "38", f"{elevation:.3f}"]
        for x, y in pts:
            out += ["10", f"{x:.4f}", "20", f"{y:.4f}"]
    out += ["0", "ENDSEC", "0", "EOF"]
    path.write_text("\n".join(out) + "\n")
    return path
