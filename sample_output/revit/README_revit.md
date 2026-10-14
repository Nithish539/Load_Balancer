# Ground model → Revit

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
