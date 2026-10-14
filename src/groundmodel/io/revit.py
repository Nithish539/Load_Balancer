"""Getting the ground model into Revit.

A `.rvt` file cannot be written from outside Revit — the format is closed and
only the Revit API can author it. So this module produces the three things that
do get a model into Revit reliably:

1. **Points files** (comma-delimited X, Y, Z) — Revit's own
   *Toposolid / Topography ▸ Create from Import ▸ Specify Points File*.
2. **IFC** (IFC2X3, the dialect Revit imports most predictably) — every stratum
   surface as a shaded mesh plus one solid per basement level, so the whole
   ground model can be linked or opened in one step.
3. **LandXML** — TIN surfaces for the Civil 3D → Revit route.

and a **pyRevit / RevitPythonShell script** that builds the toposolids from the
points files in one go, so the import is not fifteen manual dialogs.

Survey coordinates are usually far from any origin (hundreds of kilometres),
which Revit does not tolerate. Everything is therefore written in local
coordinates relative to a stated origin, and the offset is recorded in the
README, the IFC site name and `results.json`.
"""
from __future__ import annotations

import base64
import uuid
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from ..core.geometry import polygon_area
from ..core.strata import GroundModel
from ..report.palette import MATERIAL_COLORS

_B64 = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz_$"


def ifc_guid() -> str:
    """22-character IFC GlobalId."""
    n = uuid.uuid4().int
    out = ""
    for _ in range(22):
        out = _B64[n % 64] + out
        n //= 64
    return out[:22]


def _hex_to_rgb(h: str) -> tuple[float, float, float]:
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4))


@dataclass
class Mesh:
    vertices: np.ndarray      # (N, 3)
    triangles: np.ndarray     # (M, 3) zero-based indices

    @property
    def count(self) -> int:
        return len(self.triangles)


def surface_mesh(surface, mask: np.ndarray, step: int = 1) -> Mesh:
    """Triangulate a gridded surface, keeping only cells inside the mask."""
    z = surface.z
    ny, nx = z.shape
    rows = list(range(0, ny, step))
    cols = list(range(0, nx, step))
    if rows[-1] != ny - 1:
        rows.append(ny - 1)
    if cols[-1] != nx - 1:
        cols.append(nx - 1)

    index = -np.ones((len(rows), len(cols)), dtype=int)
    verts: list[tuple[float, float, float]] = []
    for a, r in enumerate(rows):
        for b, c in enumerate(cols):
            if not mask[r, c]:
                continue
            index[a, b] = len(verts)
            verts.append((float(surface.grid.X[r, c]), float(surface.grid.Y[r, c]), float(z[r, c])))

    tris = []
    for a in range(len(rows) - 1):
        for b in range(len(cols) - 1):
            i00, i10, i01, i11 = index[a, b], index[a + 1, b], index[a, b + 1], index[a + 1, b + 1]
            if min(i00, i10, i01, i11) < 0:
                continue
            tris.append((i00, i10, i11))
            tris.append((i00, i11, i01))
    return Mesh(np.array(verts, dtype=float).reshape(-1, 3), np.array(tris, dtype=int).reshape(-1, 3))


def _surfaces_to_export(model: GroundModel, config) -> list[tuple[str, str, object]]:
    """(key, display name, Surface) for everything worth seeing in Revit."""
    out = [("existing_ground", "Existing ground", model.ground)]
    for s in model.strata:
        out.append((f"top_of_{s.code.lower()}", f"Top of {config.material_name(s.code)}", s.top))
    if model.strata:
        deepest = model.strata[-1]
        out.append((f"base_of_{deepest.code.lower()}", f"Base of {config.material_name(deepest.code)}", deepest.base))
    if model.rockhead is not None:
        out.append(("rockhead", "Rockhead", model.rockhead))
    if model.groundwater is not None:
        out.append(("groundwater", "Groundwater table", model.groundwater))
    return out


def _colour_for(key: str) -> tuple[float, float, float]:
    if key.startswith("top_of_") or key.startswith("base_of_"):
        code = key.split("_of_")[1].upper()
        return _hex_to_rgb(MATERIAL_COLORS.get(code, "#9AA0A6"))
    return {"existing_ground": _hex_to_rgb("#4C574F"),
            "rockhead": _hex_to_rgb("#8B6C1E"),
            "groundwater": _hex_to_rgb("#0072B2")}.get(key, (0.6, 0.6, 0.6))


# --------------------------------------------------------------------- points
def write_points_files(model: GroundModel, out_dir: str | Path, config,
                       mask: np.ndarray | None = None, step: int = 1,
                       origin: tuple[float, float] | None = None) -> dict[str, str]:
    """Comma-delimited X,Y,Z points, ready for Revit's points-file import."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mask = model.grid.mask if mask is None else mask
    ox, oy = origin or (0.0, 0.0)

    written = {}
    for key, _name, surface in _surfaces_to_export(model, config):
        mesh = surface_mesh(surface, mask, step)
        v = mesh.vertices.copy()
        v[:, 0] -= ox
        v[:, 1] -= oy
        path = out / f"{key}_points.csv"
        np.savetxt(path, v, fmt="%.4f", delimiter=",")
        written[key] = str(path)
    return written


# -------------------------------------------------------------------- LandXML
def write_landxml(model: GroundModel, out_dir: str | Path, config,
                  mask: np.ndarray | None = None, step: int = 1,
                  origin: tuple[float, float] | None = None,
                  filename: str = "ground_model.xml") -> str:
    """TIN surfaces in LandXML 1.2 — the Civil 3D interchange route."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mask = model.grid.mask if mask is None else mask
    ox, oy = origin or (0.0, 0.0)

    lines = ['<?xml version="1.0" encoding="UTF-8"?>',
             '<LandXML xmlns="http://www.landxml.org/schema/LandXML-1.2" version="1.2" '
             'date="2026-01-01" time="00:00:00">',
             '  <Units><Metric areaUnit="squareMeter" linearUnit="meter" volumeUnit="cubicMeter" '
             'temperatureUnit="celsius" pressureUnit="mmHG"/></Units>',
             '  <Surfaces>']
    for key, name, surface in _surfaces_to_export(model, config):
        mesh = surface_mesh(surface, mask, step)
        if mesh.count == 0:
            continue
        lines.append(f'    <Surface name="{name}"><Definition surfType="TIN">')
        lines.append("      <Pnts>")
        for i, (x, y, z) in enumerate(mesh.vertices, start=1):
            # LandXML orders northing, easting, elevation
            lines.append(f'        <P id="{i}">{y - oy:.4f} {x - ox:.4f} {z:.4f}</P>')
        lines.append("      </Pnts>")
        lines.append("      <Faces>")
        for a, b, c in mesh.triangles + 1:
            lines.append(f"        <F>{a} {b} {c}</F>")
        lines.append("      </Faces>")
        lines.append("    </Definition></Surface>")
    lines += ["  </Surfaces>", "</LandXML>"]
    path = out / filename
    path.write_text("\n".join(lines))
    return str(path)


# ------------------------------------------------------------------------ IFC
class _Step:
    """Tiny STEP writer — entities numbered as they are added."""

    def __init__(self):
        self.lines: list[str] = []
        self.n = 0

    def add(self, text: str) -> str:
        self.n += 1
        self.lines.append(f"#{self.n}={text};")
        return f"#{self.n}"

    def body(self) -> str:
        return "\n".join(self.lines)


def write_ifc(model: GroundModel, site, out_dir: str | Path, config,
              mask: np.ndarray | None = None, step: int = 5,
              origin: tuple[float, float] | None = None,
              filename: str = "ground_model.ifc") -> str:
    """IFC2X3 with one shaded surface per stratum and one solid per basement level."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    mask = model.grid.mask if mask is None else mask
    ox, oy = origin or (0.0, 0.0)

    f = _Step()
    dir_z = f.add("IFCDIRECTION((0.,0.,1.))")
    dir_x = f.add("IFCDIRECTION((1.,0.,0.))")
    p0 = f.add("IFCCARTESIANPOINT((0.,0.,0.))")
    axis = f.add(f"IFCAXIS2PLACEMENT3D({p0},{dir_z},{dir_x})")
    placement = f.add(f"IFCLOCALPLACEMENT($,{axis})")
    ctx = f.add(f"IFCGEOMETRICREPRESENTATIONCONTEXT($,'Model',3,1.E-05,{axis},$)")
    unit_l = f.add("IFCSIUNIT(*,.LENGTHUNIT.,$,.METRE.)")
    unit_a = f.add("IFCSIUNIT(*,.AREAUNIT.,$,.SQUARE_METRE.)")
    unit_v = f.add("IFCSIUNIT(*,.VOLUMEUNIT.,$,.CUBIC_METRE.)")
    units = f.add(f"IFCUNITASSIGNMENT(({unit_l},{unit_a},{unit_v}))")
    project = f.add(f"IFCPROJECT('{ifc_guid()}',$,'{site.project.id} — ground model',$,$,$,$,({ctx}),{units})")
    site_name = f"{site.project.site} (local origin E {ox:.3f}, N {oy:.3f})"
    ifc_site = f.add(f"IFCSITE('{ifc_guid()}',$,'{site_name}',$,$,{placement},$,$,.ELEMENT.,$,$,$,$,$)")
    f.add(f"IFCRELAGGREGATES('{ifc_guid()}',$,$,$,{project},({ifc_site}))")

    products: list[str] = []

    def styled(rep_item: str, colour: tuple[float, float, float], name: str) -> None:
        rgb = f.add(f"IFCCOLOURRGB('{name}',{colour[0]:.4f},{colour[1]:.4f},{colour[2]:.4f})")
        rendering = f.add(f"IFCSURFACESTYLERENDERING({rgb},0.,$,$,$,$,IFCNORMALISEDRATIOMEASURE(0.5),$,.NOTDEFINED.)")
        surf_style = f.add(f"IFCSURFACESTYLE('{name}',.BOTH.,({rendering}))")
        assignment = f.add(f"IFCPRESENTATIONSTYLEASSIGNMENT(({surf_style}))")
        f.add(f"IFCSTYLEDITEM({rep_item},({assignment}),$)")

    # --- stratum surfaces as shaded meshes
    for key, name, surface in _surfaces_to_export(model, config):
        mesh = surface_mesh(surface, mask, step)
        if mesh.count == 0:
            continue
        point_ids = [f.add(f"IFCCARTESIANPOINT(({x-ox:.4f},{y-oy:.4f},{z:.4f}))") for x, y, z in mesh.vertices]
        faces = []
        for a, b, c in mesh.triangles:
            loop = f.add(f"IFCPOLYLOOP(({point_ids[a]},{point_ids[b]},{point_ids[c]}))")
            bound = f.add(f"IFCFACEOUTERBOUND({loop},.T.)")
            faces.append(f.add(f"IFCFACE(({bound}))"))
        shell = f.add(f"IFCOPENSHELL(({','.join(faces)}))")
        model_item = f.add(f"IFCSHELLBASEDSURFACEMODEL(({shell}))")
        styled(model_item, _colour_for(key), name)
        rep = f.add(f"IFCSHAPEREPRESENTATION({ctx},'Body','SurfaceModel',({model_item}))")
        shape = f.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,({rep}))")
        proxy = f.add(f"IFCBUILDINGELEMENTPROXY('{ifc_guid()}',$,'{name}',"
                      f"'ground model surface',$,{placement},{shape},$,.NOTDEFINED.)")
        products.append(proxy)

    # --- basement levels as solids between formation levels
    poly = site.survey.excavation_boundary or site.survey.boundary
    if poly and site.basements:
        levels = sorted(site.basements, key=lambda b: b.formation_rl, reverse=True)
        ground_mean = float(model.ground.z[mask].mean()) if mask.any() else 0.0
        top = ground_mean
        pts2d = [f.add(f"IFCCARTESIANPOINT(({x-ox:.4f},{y-oy:.4f}))") for x, y in poly]
        ring = f.add(f"IFCPOLYLINE(({','.join(pts2d)},{pts2d[0]}))")
        profile = f.add(f"IFCARBITRARYCLOSEDPROFILEDEF(.AREA.,'excavation',{ring})")
        for b in levels:
            height = top - b.formation_rl
            if height <= 0.01:
                top = min(top, b.formation_rl)
                continue
            base_pt = f.add(f"IFCCARTESIANPOINT((0.,0.,{b.formation_rl:.4f}))")
            base_axis = f.add(f"IFCAXIS2PLACEMENT3D({base_pt},{dir_z},{dir_x})")
            solid = f.add(f"IFCEXTRUDEDAREASOLID({profile},{base_axis},{dir_z},{height:.4f})")
            styled(solid, _hex_to_rgb("#A93A22"), f"{b.label} excavation")
            rep = f.add(f"IFCSHAPEREPRESENTATION({ctx},'Body','SweptSolid',({solid}))")
            shape = f.add(f"IFCPRODUCTDEFINITIONSHAPE($,$,({rep}))")
            proxy = f.add(f"IFCBUILDINGELEMENTPROXY('{ifc_guid()}',$,'{b.label} excavation "
                          f"(RL {b.formation_rl:.2f})','excavation volume',$,{placement},{shape},$,.NOTDEFINED.)")
            products.append(proxy)
            top = b.formation_rl

    if products:
        f.add(f"IFCRELCONTAINEDINSPATIALSTRUCTURE('{ifc_guid()}',$,$,$,({','.join(products)}),{ifc_site})")

    path = out / filename
    header = (
        "ISO-10303-21;\n"
        "HEADER;\n"
        f"FILE_DESCRIPTION((''),'2;1');\n"
        f"FILE_NAME('{filename}','2026-01-01T00:00:00',(''),(''),"
        "'groundmodel 0.2.0','groundmodel','');\n"
        "FILE_SCHEMA(('IFC2X3'));\n"
        "ENDSEC;\n"
        "DATA;\n"
    )
    path.write_text(header + f.body() + "\nENDSEC;\nEND-ISO-10303-21;\n")
    return str(path)


# ------------------------------------------------------------- pyRevit script
PYREVIT_SCRIPT = '''"""Build the ground model surfaces in Revit from the exported points files.

Run inside Revit with pyRevit or RevitPythonShell (IronPython 2.7 / CPython):
place this file next to the *_points.csv files written by groundmodel and run it.

Revit 2024 and later get Toposolids; earlier versions fall back to
TopographySurface. Points are metres in the local coordinate system stated in
README_revit.md — set the project base point to that origin, or leave the model
local and locate it with a shared-coordinates acquire.
"""
import csv
import os

from Autodesk.Revit.DB import (BuiltInCategory, ElementId, FilteredElementCollector,
                               Transaction, XYZ)

doc = __revit__.ActiveUIDocument.Document          # noqa: F821  (pyRevit global)

M_TO_FT = 1.0 / 0.3048
FOLDER = os.path.dirname(__file__)

SURFACES = [f for f in os.listdir(FOLDER) if f.endswith("_points.csv")]


def read_points(path):
    pts = []
    with open(path, "r") as fh:
        for row in csv.reader(fh):
            if len(row) < 3:
                continue
            try:
                x, y, z = (float(v) for v in row[:3])
            except ValueError:
                continue                            # skip a header row if present
            pts.append(XYZ(x * M_TO_FT, y * M_TO_FT, z * M_TO_FT))
    return pts


def first_level_id():
    levels = FilteredElementCollector(doc).OfCategory(BuiltInCategory.OST_Levels).WhereElementIsNotElementType()
    for level in levels:
        return level.Id
    return ElementId.InvalidElementId


def first_toposolid_type_id():
    from Autodesk.Revit.DB import ElementType
    for t in FilteredElementCollector(doc).OfClass(ElementType):
        if t.FamilyName and "Toposolid" in t.FamilyName:
            return t.Id
    return ElementId.InvalidElementId


def create_surface(points, name):
    """Toposolid on Revit 2024+, TopographySurface before that."""
    try:
        from Autodesk.Revit.DB.Architecture import Toposolid
        type_id = first_toposolid_type_id()
        if type_id != ElementId.InvalidElementId:
            solid = Toposolid.Create(doc, points, type_id, first_level_id())
            solid.LookupParameter("Comments") and solid.LookupParameter("Comments").Set(name)
            return solid
    except Exception as exc:
        print("Toposolid unavailable (%s) — falling back to TopographySurface" % exc)

    from Autodesk.Revit.DB.Architecture import TopographySurface
    surface = TopographySurface.Create(doc, points)
    param = surface.LookupParameter("Comments")
    if param:
        param.Set(name)
    return surface


t = Transaction(doc, "Import ground model surfaces")
t.Start()
try:
    for filename in sorted(SURFACES):
        name = filename.replace("_points.csv", "").replace("_", " ").title()
        points = read_points(os.path.join(FOLDER, filename))
        if len(points) < 3:
            print("skipped %s — fewer than three points" % filename)
            continue
        create_surface(points, name)
        print("created %s from %d points" % (name, len(points)))
    t.Commit()
except Exception:
    t.RollBack()
    raise
'''

README_REVIT = """# Ground model → Revit

`.rvt` is a closed format: only Revit itself can write one. These files are the
three routes that work, in order of least effort.

## 1. IFC (fastest look)

`ground_model.ifc` — IFC2X3. Every stratum surface as a shaded mesh, plus one
solid per basement level.

*Revit ▸ Insert ▸ Link IFC* (or *Open ▸ IFC*). Surfaces arrive as generic
models; the basement solids show the excavation against the strata.

## 2. Points files + pyRevit script (native topography)

`*_points.csv` are comma-delimited X, Y, Z in metres, one file per surface.

* **Manually:** *Massing & Site ▸ Toposolid (or Toposurface) ▸ Create from Import
  ▸ Specify Points File*, choose the CSV, units **Meters**. Repeat per surface.
* **In one run:** open `create_toposolids.py` in pyRevit or RevitPythonShell with
  the CSVs beside it and run it — it builds every surface in a single transaction.

## 3. LandXML (Civil 3D route)

`ground_model.xml` — TIN surfaces. Import into Civil 3D, then link the Civil 3D
model into Revit, or convert with the Civil 3D ▸ Revit workflow your office uses.

## Coordinates

Survey coordinates sit hundreds of kilometres from any origin, which Revit does
not handle well, so everything here is written **local to the origin stated in
`results.json` (`revit.originEasting` / `revit.originNorthing`)**. Set the project
base point to that easting/northing to place the model on the survey grid.

Levels are true RLs in metres. Revit works internally in feet — the script
converts; the manual import asks for the units and converts for you.

## Mesh density

Surfaces are meshed at the export step size, not the 1 m calculation grid, so the
Revit model stays workable. Re-export with `--revit-cell 2` for a denser mesh or
`10` for a lighter one.
"""


def write_revit_pack(model: GroundModel, site, out_dir: str | Path, config,
                     mask: np.ndarray | None = None, mesh_step: int = 5,
                     origin: tuple[float, float] | None = None) -> dict[str, str]:
    """Everything needed to see the ground model in Revit."""
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)

    if origin is None:
        xs = [p[0] for p in site.survey.boundary]
        ys = [p[1] for p in site.survey.boundary]
        origin = (round(min(xs), 3), round(min(ys), 3))

    written = write_points_files(model, out, config, mask, mesh_step, origin)
    written["ifc"] = write_ifc(model, site, out, config, mask, mesh_step, origin)
    written["landxml"] = write_landxml(model, out, config, mask, mesh_step, origin)
    (out / "create_toposolids.py").write_text(PYREVIT_SCRIPT)
    (out / "README_revit.md").write_text(README_REVIT)
    written["pyrevit_script"] = str(out / "create_toposolids.py")
    written["readme"] = str(out / "README_revit.md")
    written["origin"] = f"{origin[0]},{origin[1]}"
    return written
