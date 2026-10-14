import re
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from tempfile import TemporaryDirectory

from fixtures import flat_site

from groundmodel.config import EngineConfig
from groundmodel.io.revit import surface_mesh, write_revit_pack
from groundmodel.pipeline import run

CFG = EngineConfig(cell_size=1.0, ground_source="boreholes")


class TestRevitPack(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.result = run(flat_site(levels=(4.0, 8.0)), CFG, sections=0)
        cls.tmp = TemporaryDirectory()
        cls.out = Path(cls.tmp.name)
        cls.written = write_revit_pack(cls.result.model, cls.result.site, cls.out, CFG,
                                       cls.result.model.grid.mask, mesh_step=10)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_mesh_is_closed_over_the_masked_area(self):
        mesh = surface_mesh(self.result.model.ground, self.result.model.grid.mask, step=10)
        self.assertGreater(mesh.count, 0)
        self.assertEqual(mesh.triangles.shape[1], 3)
        self.assertLess(mesh.triangles.max(), len(mesh.vertices))

    def test_points_files_are_three_columns(self):
        path = self.out / "existing_ground_points.csv"
        self.assertTrue(path.exists())
        first = path.read_text().splitlines()[0]
        self.assertEqual(len(first.split(",")), 3)

    def test_points_are_local_to_the_stated_origin(self):
        ox, oy = (float(v) for v in self.written["origin"].split(","))
        xs = [float(line.split(",")[0]) for line in
              (self.out / "existing_ground_points.csv").read_text().splitlines()]
        self.assertGreaterEqual(min(xs), -1e-6)          # shifted to the plot corner
        self.assertAlmostEqual(ox, 0.0, places=3)        # the test plot starts at the origin
        self.assertAlmostEqual(oy, 0.0, places=3)

    def test_ifc_is_a_well_formed_step_file(self):
        text = (self.out / "ground_model.ifc").read_text()
        self.assertTrue(text.startswith("ISO-10303-21;"))
        self.assertTrue(text.rstrip().endswith("END-ISO-10303-21;"))
        self.assertIn("FILE_SCHEMA(('IFC2X3'))", text)
        self.assertIn("IFCPROJECT", text)
        self.assertIn("IFCSHELLBASEDSURFACEMODEL", text)

    def test_every_ifc_reference_resolves(self):
        text = (self.out / "ground_model.ifc").read_text()
        defined = {int(m) for m in re.findall(r"^#(\d+)=", text, flags=re.M)}
        used = {int(m) for m in re.findall(r"#(\d+)(?!\s*=)", text)}
        self.assertEqual(used - defined, set())

    def test_ifc_carries_a_solid_per_basement_level(self):
        text = (self.out / "ground_model.ifc").read_text()
        self.assertEqual(text.count("IFCEXTRUDEDAREASOLID"), 2)

    def test_landxml_parses_and_has_surfaces(self):
        root = ET.parse(self.out / "ground_model.xml").getroot()
        ns = {"lx": "http://www.landxml.org/schema/LandXML-1.2"}
        surfaces = root.findall(".//lx:Surface", ns)
        self.assertGreaterEqual(len(surfaces), 1)
        self.assertGreater(len(surfaces[0].findall(".//lx:F", ns)), 0)

    def test_the_pyrevit_script_and_readme_ship(self):
        self.assertTrue((self.out / "create_toposolids.py").exists())
        self.assertIn("Toposolid", (self.out / "create_toposolids.py").read_text())
        self.assertIn("points file", (self.out / "README_revit.md").read_text().lower())


if __name__ == "__main__":
    unittest.main()
