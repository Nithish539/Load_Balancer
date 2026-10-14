"""Build the ground model surfaces in Revit from the exported points files.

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
