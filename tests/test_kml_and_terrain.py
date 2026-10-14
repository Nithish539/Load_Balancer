"""KML/KMZ boundary reading, the UTM projection, and the DEM-derived terrain.

Nothing here touches the network: the projection is checked against a numerical
integration of the ellipsoid, and the terrain functions are driven with a
synthetic grid built by hand, so they run wherever rasterio does not.
"""
import io
import math
import unittest
import zipfile

import numpy as np
from scipy.integrate import quad

from groundmodel.api import ApiError, handle_boundary, handle_terrain
from groundmodel.io import kml, terrain
from groundmodel.models import BorePoint

LON, LAT = 77.5946, 12.9716          # a site in UTM zone 43N


def kml_doc(*placemarks: str) -> bytes:
    return ('<?xml version="1.0" encoding="UTF-8"?>'
            '<kml xmlns="http://www.opengis.net/kml/2.2"><Document>'
            + "".join(placemarks) +
            "</Document></kml>").encode("utf-8")


def polygon_pm(name: str, ring, holes=False) -> str:
    coords = " ".join(f"{lon},{lat},0" for lon, lat in ring)
    inner = ('<innerBoundaryIs><LinearRing><coordinates>'
             f'{coords}</coordinates></LinearRing></innerBoundaryIs>') if holes else ""
    return (f"<Placemark><name>{name}</name><Polygon><outerBoundaryIs><LinearRing>"
            f"<coordinates>{coords}</coordinates>"
            f"</LinearRing></outerBoundaryIs>{inner}</Polygon></Placemark>")


def line_pm(name: str, ring) -> str:
    coords = " ".join(f"{lon},{lat}" for lon, lat in ring)
    return (f"<Placemark><name>{name}</name><LineString>"
            f"<coordinates>{coords}</coordinates></LineString></Placemark>")


def box(lon=LON, lat=LAT, d=0.0009, close=True):
    ring = [(lon - d, lat - d), (lon + d, lat - d), (lon + d, lat + d), (lon - d, lat + d)]
    return ring + [ring[0]] if close else ring


def kmz(data: bytes, name: str = "doc.kml") -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr(name, data)
    return buf.getvalue()


class TestProjection(unittest.TestCase):
    """The UTM forward series, against the ellipsoid it claims to model."""

    def test_central_meridian_is_the_false_easting(self):
        x, y = kml.to_utm(75.0, 0.0, 43)
        self.assertAlmostEqual(x, 500000.0, places=6)
        self.assertAlmostEqual(y, 0.0, places=6)

    def test_northing_matches_the_integrated_meridian_arc(self):
        """Sub-millimetre against quadrature of the meridional radius of curvature."""
        def arc(deg):
            f = lambda t: kml._A * (1 - kml._E2) / (1 - kml._E2 * math.sin(t) ** 2) ** 1.5
            return quad(f, 0.0, math.radians(deg), epsabs=1e-10)[0]

        for lat in (0.0, 12.9716, 40.5, 60.0, 84.0):
            _, y = kml.to_utm(75.0, lat, 43)
            self.assertAlmostEqual(y, kml._K0 * arc(lat), places=2, msg=f"lat {lat}")

    def test_zone_and_epsg(self):
        self.assertEqual(kml.utm_zone(LON, LAT), (43, "EPSG:32643"))
        self.assertEqual(kml.utm_zone(LON, -LAT), (43, "EPSG:32743"))
        self.assertEqual(kml.utm_zone(-73.5, 40.5), (18, "EPSG:32618"))

    def test_southern_hemisphere_gets_the_false_northing(self):
        _, y = kml.to_utm(75.0, -1.0, 43)
        self.assertGreater(y, 9_800_000.0)

    def test_scale_factor_is_small_and_positive_away_from_the_meridian(self):
        a, _ = kml.to_utm(LON, LAT, 43)
        b, _ = kml.to_utm(LON + 0.01, LAT, 43)
        ground = math.radians(0.01) * kml._A * math.cos(math.radians(LAT))
        self.assertLess(abs((b - a) / ground - 1.0), 0.002)


class TestKmlBoundary(unittest.TestCase):
    def test_polygon_area_is_metres_not_degrees(self):
        found, crs, zone, _ = kml.candidates(kml_doc(polygon_pm("boundary", box())))
        self.assertEqual((crs, zone), ("EPSG:32643", 43))
        self.assertEqual(len(found), 1)
        c = found[0]
        # ~200 m x ~195 m on the ground
        self.assertGreater(c.area_m2, 30_000)
        self.assertLess(c.area_m2, 45_000)
        self.assertGreater(c.points[0][0], 700_000)     # a real easting, not a longitude

    def test_closing_vertex_is_dropped(self):
        closed, = kml.candidates(kml_doc(polygon_pm("b", box(close=True))))[0]
        opened, = kml.candidates(kml_doc(polygon_pm("b", box(close=False))))[0]
        self.assertEqual(len(closed.points), 4)
        self.assertEqual(len(opened.points), 4)
        self.assertTrue(closed.was_closed)
        self.assertAlmostEqual(closed.area_m2, opened.area_m2, places=6)

    def test_lat_lon_are_not_swapped(self):
        """A lon,lat file must not be read as lat,lon — the classic silent failure."""
        c = kml.candidates(kml_doc(polygon_pm("b", box())))[0][0]
        lon, lat = c.lonlat[0]
        self.assertAlmostEqual(lon, LON, delta=0.01)
        self.assertAlmostEqual(lat, LAT, delta=0.01)

    def test_kmz_reads_the_same_as_kml(self):
        doc = kml_doc(polygon_pm("boundary", box()))
        a = kml.candidates(doc)[0][0]
        b = kml.candidates(kmz(doc))[0][0]
        self.assertAlmostEqual(a.area_m2, b.area_m2, places=6)

    def test_named_boundary_outranks_a_larger_unnamed_polygon(self):
        doc = kml_doc(polygon_pm("Neighbouring parcel", box(d=0.004)),
                      polygon_pm("boundary", box(d=0.0009)))
        found, _, _, _ = kml.candidates(doc)
        self.assertEqual(found[0].name, "boundary")
        self.assertLess(found[0].area_m2, found[1].area_m2)

    def test_largest_wins_when_no_name_hints(self):
        doc = kml_doc(polygon_pm("A", box(d=0.0009)), polygon_pm("B", box(d=0.004)))
        found, _, _, _ = kml.candidates(doc)
        self.assertEqual(found[0].name, "B")

    def test_closed_linestring_is_accepted_and_flagged(self):
        found, _, _, warnings = kml.candidates(kml_doc(line_pm("traced", box())))
        self.assertEqual(found[0].kind, "LineString")
        self.assertTrue(any("path, not a polygon" in w for w in warnings))

    def test_open_linestring_is_not_a_boundary(self):
        with self.assertRaises(ValueError):
            kml.candidates(kml_doc(line_pm("path", box(close=False))))

    def test_holes_are_reported(self):
        found, _, _, warnings = kml.candidates(kml_doc(polygon_pm("b", box(), holes=True)))
        self.assertTrue(found[0].has_holes)
        self.assertTrue(any("inner rings" in w for w in warnings))

    def test_points_only_file_is_rejected(self):
        pm = ("<Placemark><name>BH1</name><Point>"
              f"<coordinates>{LON},{LAT},0</coordinates></Point></Placemark>")
        with self.assertRaises(ValueError):
            kml.candidates(kml_doc(pm))


class TestKmlHardening(unittest.TestCase):
    def test_doctype_is_refused(self):
        evil = (b'<?xml version="1.0"?><!DOCTYPE k [<!ENTITY a "boom">]>'
                b'<kml><Document/></kml>')
        with self.assertRaises(ValueError) as cm:
            kml.candidates(evil)
        self.assertIn("DOCTYPE", str(cm.exception))

    def test_kmz_with_too_many_entries_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            for i in range(kml.MAX_ENTRIES + 5):
                zf.writestr(f"f{i}.txt", b"x")
        with self.assertRaises(ValueError):
            kml.kml_bytes(buf.getvalue())

    def test_kmz_that_expands_too_far_is_refused(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
            zf.writestr("doc.kml", b"\0" * (kml.MAX_UNPACKED + 1))
        with self.assertRaises(ValueError):
            kml.kml_bytes(buf.getvalue())

    def test_kmz_without_a_kml_is_refused(self):
        with self.assertRaises(ValueError):
            kml.kml_bytes(kmz(b"nope", name="readme.txt"))


def plane(grid_m=5.0, nx=41, ny=41, x0=780000.0, y0=1430000.0, slope=0.05, base=575.0):
    """A synthetic Terrain: a plane tilted `slope` m per metre eastward."""
    xs = x0 + np.arange(nx) * grid_m
    ys = y0 + (ny - 1) * grid_m - np.arange(ny) * grid_m
    z = np.tile(base + (xs - xs[0]) * slope, (ny, 1)).astype("float32")
    return terrain.Terrain(z=z, xs=xs, ys=ys, crs="EPSG:32643", zone=43,
                           grid_m=grid_m, fetched="2026-01-01T00:00:00+00:00")


class TestTerrainOnASyntheticGrid(unittest.TestCase):
    def test_bilinear_sample_recovers_the_plane(self):
        t = plane()
        x = float(t.xs[0]) + 12.5
        self.assertAlmostEqual(t.sample(x, float(t.ys[5])), 575.0 + 12.5 * 0.05, places=3)
        self.assertIsNone(t.sample(float(t.xs[0]) - 100.0, float(t.ys[0])))

    def test_contours_are_grouped_by_level_in_segs_shape(self):
        cs = terrain.contours(plane(), interval_m=1.0)
        self.assertTrue(cs)
        for c in cs:
            self.assertIn("elev", c)
            self.assertIn("segs", c)                       # the shape the browser draws
            self.assertNotIn("points", c)
            self.assertTrue(all(len(sg) > 1 for sg in c["segs"]))
            self.assertEqual(len(c["segs"][0][0]), 2)
        elevs = [c["elev"] for c in cs]
        self.assertEqual(elevs, sorted(elevs))
        self.assertAlmostEqual(elevs[1] - elevs[0], 1.0, places=6)

    def test_contouring_works_off_the_main_thread(self):
        """/terrain runs in the threaded server; pyplot would open a GUI backend there."""
        import threading
        out, err = [], []

        def work():
            try:
                out.append(terrain.contours(plane(), 1.0))
            except Exception as exc:                       # pragma: no cover - the bug it guards
                err.append(exc)

        t = threading.Thread(target=work)
        t.start()
        t.join(30)
        self.assertFalse(err, f"contouring failed off the main thread: {err}")
        self.assertTrue(out and out[0])

    def test_contouring_leaves_no_pyplot_figures_behind(self):
        import matplotlib.pyplot as plt
        before = plt.get_fignums()
        terrain.contours(plane(), 1.0)
        self.assertEqual(plt.get_fignums(), before)

    def test_contour_levels_span_the_relief(self):
        t = plane(slope=0.05)                              # 200 m wide -> 10 m of fall
        cs = terrain.contours(t, interval_m=1.0)
        self.assertAlmostEqual(min(c["elev"] for c in cs), 575.0, delta=1.0)
        self.assertAlmostEqual(max(c["elev"] for c in cs), 585.0, delta=1.0)

    def test_payload_contour_shape_round_trips_through_the_engine_reader(self):
        from groundmodel.io.payload import _contours
        parsed = _contours(terrain.contours(plane(), 1.0))
        self.assertTrue(parsed)
        self.assertTrue(all(len(c.points) > 1 for c in parsed))

    def test_contours_are_cut_back_to_the_boundary(self):
        """The lattice runs past the site by the pad; the contours must not."""
        from groundmodel.core.geometry import point_in_polygon
        t = plane()
        x0, y0 = float(t.xs[0]), float(t.ys[-1])
        poly = [(x0 + 50, y0 + 50), (x0 + 130, y0 + 50),
                (x0 + 130, y0 + 130), (x0 + 50, y0 + 130)]

        wide = terrain.contours(t, 1.0)
        cut = terrain.contours(t, 1.0, poly)
        self.assertTrue(cut)
        self.assertLess(sum(len(sg) for c in cut for sg in c["segs"]),
                        sum(len(sg) for c in wide for sg in c["segs"]))
        for c in cut:
            for sg in c["segs"]:
                for i in range(len(sg) - 1):
                    mid = ((sg[i][0] + sg[i + 1][0]) / 2, (sg[i][1] + sg[i + 1][1]) / 2)
                    self.assertTrue(point_in_polygon(mid, poly),
                                    f"{c['elev']} m runs outside the boundary at {mid}")

    def test_clipped_ends_land_on_the_boundary_not_a_lattice_step_short(self):
        from groundmodel.core.geometry import dist_to_polygon
        t = plane()
        x0, y0 = float(t.xs[0]), float(t.ys[-1])
        poly = [(x0 + 50, y0 + 50), (x0 + 130, y0 + 50),
                (x0 + 130, y0 + 130), (x0 + 50, y0 + 130)]
        for c in terrain.contours(t, 1.0, poly):
            for sg in c["segs"]:
                for end in (sg[0], sg[-1]):
                    self.assertLess(dist_to_polygon(end, poly), 0.05)

    def test_a_contour_leaving_and_re_entering_comes_back_as_two_runs(self):
        from groundmodel.core.geometry import clip_polyline
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        line = [(-5.0, 5.0), (3.0, 5.0), (3.0, 15.0), (7.0, 15.0), (7.0, 5.0), (15.0, 5.0)]
        runs = clip_polyline(line, square)
        self.assertEqual(len(runs), 2)
        # it enters at x=0 and leaves at x=10, and the excursion above y=10 is gone
        self.assertEqual(runs[0][0], (0.0, 5.0))
        self.assertEqual(runs[-1][-1], (10.0, 5.0))
        for r in runs:
            for x, y in r:
                self.assertTrue(-1e-9 <= x <= 10.0 + 1e-9)
                self.assertTrue(-1e-9 <= y <= 10.0 + 1e-9)

    def test_a_polyline_entirely_outside_clips_to_nothing(self):
        from groundmodel.core.geometry import clip_polyline
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        self.assertEqual(clip_polyline([(20.0, 20.0), (30.0, 30.0)], square), [])

    def test_a_polyline_entirely_inside_is_returned_whole(self):
        from groundmodel.core.geometry import clip_polyline
        square = [(0.0, 0.0), (10.0, 0.0), (10.0, 10.0), (0.0, 10.0)]
        line = [(2.0, 2.0), (5.0, 5.0), (8.0, 3.0)]
        runs = clip_polyline(line, square)
        self.assertEqual(len(runs), 1)
        self.assertEqual(len(runs[0]), 3)

    def test_survey_points_are_clipped_to_the_boundary(self):
        t = plane()
        x0, y0 = float(t.xs[0]), float(t.ys[-1])
        poly = [(x0 + 20, y0 + 20), (x0 + 80, y0 + 20), (x0 + 80, y0 + 80), (x0 + 20, y0 + 80)]
        pts = terrain.survey_points(t, poly)
        self.assertTrue(pts)
        self.assertLess(len(pts), t.z.size)
        for x, y, _z in pts:
            self.assertTrue(x0 + 20 <= x <= x0 + 80)
            self.assertTrue(y0 + 20 <= y <= y0 + 80)

    def test_voids_are_left_out_of_the_points(self):
        t = plane()
        t.z = t.z.copy()
        t.z[0, :] = np.nan
        poly = [(float(t.xs[0]) - 10, float(t.ys[-1]) - 10),
                (float(t.xs[-1]) + 10, float(t.ys[-1]) - 10),
                (float(t.xs[-1]) + 10, float(t.ys[0]) + 10),
                (float(t.xs[0]) - 10, float(t.ys[0]) + 10)]
        pts = terrain.survey_points(t, poly)
        self.assertEqual(len(pts), t.z.size - t.z.shape[1])
        self.assertTrue(all(math.isfinite(p[2]) for p in pts))
        self.assertEqual(terrain.voids_inside(t, poly), t.z.shape[1])

    def test_voids_in_the_padding_are_not_counted_against_the_site(self):
        """The lattice runs past the site, so edge voids are normal and irrelevant."""
        t = plane()
        t.z = t.z.copy()
        t.z[:2, :] = np.nan                       # a void band along the north edge
        t.z[-2:, :] = np.nan
        x0, y0 = float(t.xs[0]), float(t.ys[-1])
        inner = [(x0 + 40, y0 + 40), (x0 + 120, y0 + 40),
                 (x0 + 120, y0 + 120), (x0 + 40, y0 + 120)]
        self.assertEqual(terrain.voids_inside(t, inner), 0)
        self.assertGreater(t.z[~np.isfinite(t.z)].size, 0)
        self.assertTrue(terrain.survey_points(t, inner))


class TestDatumTie(unittest.TestCase):
    """The scatter, not the mean, is what says whether the DEM is bare ground."""

    def bores(self, offsets):
        t = plane()
        out = []
        for i, d in enumerate(offsets):
            x = float(t.xs[4 + i * 6])
            y = float(t.ys[10])
            out.append(BorePoint(id=f"BH{i + 1}", x=x, y=y,
                                 ground_rl=t.sample(x, y) - d))
        return t, out

    def test_constant_offset_is_a_clean_tie(self):
        t, bores = self.bores([2.14] * 5)
        tie = terrain.datum_tie(t, bores)
        self.assertAlmostEqual(tie.offset_m, 2.14, places=3)
        self.assertLess(tie.scatter_m, 0.01)
        self.assertTrue(tie.trustworthy)
        self.assertIn("tied to the site datum", tie.note)

    def test_canopy_at_some_bores_fails_the_check(self):
        """Two of five bores on canopy: MAD would shrug this off, the verdict must not."""
        t, bores = self.bores([2.1, 2.2, 12.0, 2.0, 14.0])
        tie = terrain.datum_tie(t, bores)
        self.assertFalse(tie.trustworthy)
        self.assertEqual(tie.outliers, ["BH3", "BH5"])
        self.assertAlmostEqual(tie.max_deviation_m, 11.8, places=2)
        self.assertLess(tie.scatter_m, 1.0)                    # MAD alone would have passed it
        self.assertIn("canopy or a roof", tie.note)

    def test_one_outlier_does_not_move_the_offset_but_does_fail_the_verdict(self):
        t, bores = self.bores([2.0, 2.0, 2.0, 2.0, 30.0])
        tie = terrain.datum_tie(t, bores)
        self.assertAlmostEqual(tie.offset_m, 2.0, places=2)     # median, not mean
        self.assertFalse(tie.trustworthy)
        self.assertEqual(tie.outliers, ["BH5"])

    def test_shift_lands_the_grid_on_the_site_datum(self):
        t, bores = self.bores([2.14] * 4)
        tie = terrain.datum_tie(t, bores)
        t.shift(tie.offset_m)
        for b in bores:
            self.assertAlmostEqual(t.sample(b.x, b.y), b.ground_rl, places=3)

    def test_scatter_is_withheld_when_too_few_bores_to_mean_anything(self):
        """On two residuals MAD-sigma can exceed the deviation it describes."""
        t, bores = self.bores([3.455, 5.026])
        tie = terrain.datum_tie(t, bores)
        self.assertIsNone(tie.scatter_m)
        self.assertTrue(tie.weak)
        self.assertTrue(tie.trustworthy)
        self.assertNotIn("scatter", tie.note)
        self.assertIn("provisional", tie.note)
        self.assertIsNone(tie.as_dict()["scatterM"])

    def test_scatter_is_reported_once_there_are_enough_bores(self):
        t, bores = self.bores([2.0, 2.1, 2.2, 2.05])
        tie = terrain.datum_tie(t, bores)
        self.assertIsNotNone(tie.scatter_m)
        self.assertFalse(tie.weak)
        self.assertLessEqual(tie.max_deviation_m, 0.2)
        self.assertIn("scatter", tie.note)

    def test_no_ground_levels_means_no_tie(self):
        t = plane()
        self.assertIsNone(terrain.datum_tie(t, []))
        self.assertIsNone(terrain.datum_tie(
            t, [BorePoint(id="BH1", x=float(t.xs[3]), y=float(t.ys[3]), ground_rl=None)]))

    def test_bores_outside_the_grid_are_ignored(self):
        t = plane()
        far = BorePoint(id="BH9", x=1.0, y=1.0, ground_rl=100.0)
        near = BorePoint(id="BH1", x=float(t.xs[3]), y=float(t.ys[3]),
                         ground_rl=t.sample(float(t.xs[3]), float(t.ys[3])) - 1.0)
        tie = terrain.datum_tie(t, [far, near])
        self.assertEqual([b for b, _ in tie.per_bore], ["BH1"])


class TestInverseProjection(unittest.TestCase):
    def test_round_trip_is_sub_millimetre_across_a_zone(self):
        worst = 0.0
        for lat in (-60.0, -34.0, -1.0, 0.0, 12.97, 17.44, 40.5, 60.0, 72.0):
            for dlon in (-2.9, -1.5, 0.0, 1.5, 2.9):
                zone = 44
                lon = zone * 6 - 183 + dlon
                south = lat < 0
                x, y = kml.to_utm(lon, lat, zone, south)
                lo, la = kml.from_utm(x, y, zone, south)
                dx = (lo - lon) * 111_320.0 * math.cos(math.radians(lat))
                dy = (la - lat) * 110_574.0
                worst = max(worst, math.hypot(dx, dy))
        self.assertLess(worst, 0.005, f"round trip out by {worst * 1000:.2f} mm")

    def test_false_easting_maps_back_to_the_central_meridian(self):
        lon, lat = kml.from_utm(500000.0, 0.0, 43)
        self.assertAlmostEqual(lon, 75.0, places=9)
        self.assertAlmostEqual(lat, 0.0, places=9)

    def test_southern_hemisphere_round_trips(self):
        x, y = kml.to_utm(-58.4, -34.6, 21, south=True)
        lo, la = kml.from_utm(x, y, 21, south=True)
        self.assertAlmostEqual(lo, -58.4, places=7)
        self.assertAlmostEqual(la, -34.6, places=7)


class TestKmlExport(unittest.TestCase):
    def setUp(self):
        self.t = plane()
        x0, y0 = float(self.t.xs[0]), float(self.t.ys[-1])
        self.poly = [(x0 + 40, y0 + 40), (x0 + 140, y0 + 40),
                     (x0 + 140, y0 + 140), (x0 + 40, y0 + 140)]
        self.cs = terrain.contours(self.t, 1.0, self.poly)
        self.pts = terrain.survey_points(self.t, self.poly)

    def doc(self):
        return terrain.to_kml(self.t, self.cs, self.pts, self.poly, name="Test site")

    def test_parses_back_as_kml_with_the_expected_geometry(self):
        found, crs, _zone, _w = kml.candidates(self.doc().encode("utf-8"))
        self.assertEqual(crs, "EPSG:32643")
        self.assertEqual(found[0].name, "Site boundary")
        self.assertAlmostEqual(found[0].area_m2, 100.0 * 100.0, delta=60.0)

    def test_grid_lines_sit_on_the_lattice_the_points_use(self):
        runs = terrain.grid_lines(self.t, self.poly)
        self.assertTrue(runs)
        lattice_x = {round(float(v), 3) for v in self.t.xs}
        lattice_y = {round(float(v), 3) for v in self.t.ys}
        for run in runs:
            vertical = abs(run[0][0] - run[-1][0]) < 1e-6
            key = round(run[0][0] if vertical else run[0][1], 3)
            self.assertIn(key, lattice_x if vertical else lattice_y)

    def test_grid_lines_are_clipped_to_the_boundary(self):
        from groundmodel.core.geometry import point_in_polygon
        for run in terrain.grid_lines(self.t, self.poly):
            for a, b in zip(run, run[1:]):
                mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
                self.assertTrue(point_in_polygon(mid, self.poly))

    def test_grid_spacing_matches_the_configured_lattice(self):
        t = plane(grid_m=5.0)
        x0, y0 = float(t.xs[0]), float(t.ys[-1])
        poly = [(x0 + 20, y0 + 20), (x0 + 120, y0 + 20),
                (x0 + 120, y0 + 120), (x0 + 20, y0 + 120)]
        verticals = sorted({round(r[0][0], 3) for r in terrain.grid_lines(t, poly)
                            if abs(r[0][0] - r[-1][0]) < 1e-6})
        gaps = {round(b - a, 3) for a, b in zip(verticals, verticals[1:])}
        self.assertEqual(gaps, {5.0})

    def test_every_placemark_declares_its_kind(self):
        """The viewer maps features to roles off this, so nothing may go untagged."""
        import re
        d = self.doc()
        kinds = re.findall(r'<Data name="kind"><value>(\w+)</value>', d)
        self.assertEqual(len(kinds), d.count("<Placemark"))
        self.assertEqual(set(kinds), {"boundary", "contour", "point", "grid"})
        self.assertEqual(kinds.count("boundary"), 1)
        self.assertEqual(kinds.count("point"), len(self.pts))
        self.assertEqual(kinds.count("grid"), len(terrain.grid_lines(self.t, self.poly)))
        self.assertEqual(kinds.count("contour"), sum(len(c["segs"]) for c in self.cs))

    def test_kml_carries_the_grid_folder(self):
        d = self.doc()
        self.assertIn("Sampling grid (5 m,", d)
        self.assertIn("styleUrl>#grid<", d)

    def test_carries_the_contours_and_every_point(self):
        d = self.doc()
        self.assertEqual(d.count("<LineString>"),
                         sum(len(c["segs"]) for c in self.cs)
                         + len(terrain.grid_lines(self.t, self.poly)))
        self.assertEqual(d.count("<Point>"), len(self.pts))
        self.assertIn("Elevation points", d)
        self.assertIn("styleUrl>#major<", d)

    def test_coordinates_are_lon_lat_in_the_right_place(self):
        import re
        lon, lat = (float(v) for v in
                    re.search(r"<coordinates>([-\d.]+),([-\d.]+),0", self.doc()).groups()[:2])
        back = kml.to_utm(lon, lat, 43)
        self.assertAlmostEqual(back[0], self.poly[0][0], delta=0.01)
        self.assertAlmostEqual(back[1], self.poly[0][1], delta=0.01)

    def test_name_is_escaped(self):
        d = terrain.to_kml(self.t, self.cs, self.pts, self.poly, name='A & B <site>')
        self.assertIn("A &amp; B &lt;site&gt;", d)
        self.assertNotIn("<site>", d)

    def test_southern_hemisphere_terrain_writes_southern_coordinates(self):
        t = plane()
        t.zone, t.south, t.crs = 21, True, "EPSG:32721"
        d = terrain.to_kml(t, self.cs, self.pts[:5], self.poly)
        import re
        lat = float(re.search(r"<coordinates>[-\d.]+,([-\d.]+),0", d).group(1))
        self.assertLess(lat, 0.0)


class TestProvenance(unittest.TestCase):
    def test_states_the_native_resolution_not_the_lattice(self):
        p = terrain.provenance(plane(grid_m=5.0), 1.0, None)
        self.assertEqual(p["nativeResolutionM"], 30.0)
        self.assertEqual(p["gridM"], 5.0)
        self.assertEqual(p["oversampleFactor"], 6.0)
        self.assertFalse(p["bareEarth"])
        self.assertEqual(p["model"], "DSM")
        self.assertEqual(p["verticalDatum"], "EGM2008")
        self.assertIn("interpolation, not measurement", p["note"])

    def test_tie_changes_the_stated_datum(self):
        tie = terrain.DatumTie(2.0, 0.3, [("BH1", 2.0)], [], True, scatter_m=0.2)
        p = terrain.provenance(plane(), 1.0, tie)
        self.assertIn("site datum", p["verticalDatum"])
        self.assertEqual(p["datumTie"]["offsetM"], 2.0)
        self.assertTrue(p["datumTie"]["trustworthy"])

    def test_tile_name_format(self):
        self.assertEqual(terrain.tile_name(12, 77),
                         "Copernicus_DSM_COG_10_N12_00_E077_00_DEM")
        self.assertEqual(terrain.tile_name(-34, -59),
                         "Copernicus_DSM_COG_10_S34_00_W059_00_DEM")


class TestProjectedBoundaryInput(unittest.TestCase):
    """A drawing sends project metres plus its CRS; KML keeps sending lon/lat."""

    HYD = [[220668.29, 1929674.02], [221067.18, 1929674.02],
           [221067.18, 1930190.07], [220668.29, 1930190.07]]

    def test_epsg_maps_to_zone_and_hemisphere(self):
        self.assertEqual(kml.utm_from_epsg("EPSG:32644"), (44, False))
        self.assertEqual(kml.utm_from_epsg(32644), (44, False))
        self.assertEqual(kml.utm_from_epsg("epsg:32721"), (21, True))

    def test_a_non_utm_epsg_is_refused(self):
        for code in ("EPSG:4326", "EPSG:3857", "EPSG:27700", "EPSG:32661"):
            with self.assertRaises(ValueError, msg=code):
                kml.utm_from_epsg(code)

    def test_nonsense_epsg_is_refused(self):
        for code in ("", "WGS84", "UTM44N", "EPSG:", None):
            with self.assertRaises(ValueError):
                kml.utm_from_epsg(code)

    def test_local_site_grids_are_not_plausible_utm(self):
        self.assertFalse(kml.utm_plausible(2677.3, 1839.7))      # the Desktop drawing
        self.assertFalse(kml.utm_plausible(0.0, 0.0))
        self.assertTrue(kml.utm_plausible(220668.29, 1929674.02))

    def test_the_hyderabad_drawing_unprojects_onto_its_site(self):
        for x, y in self.HYD:
            lon, lat = kml.from_utm(x, y, 44)
            self.assertAlmostEqual(lon, 78.372, delta=0.005)
            self.assertAlmostEqual(lat, 17.438, delta=0.005)

    def test_a_projected_boundary_without_a_crs_is_a_400(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"boundary": self.HYD})
        self.assertEqual(cm.exception.status, 400)
        self.assertIn("epsg", cm.exception.body["error"].lower())

    def test_a_local_grid_is_refused_rather_than_located(self):
        local = [[2677.3, 1839.8], [3076.2, 1839.8], [3076.2, 2355.8], [2677.3, 2355.8]]
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"boundary": local, "epsg": "EPSG:32644"})
        self.assertEqual(cm.exception.status, 422)
        self.assertIn("local site grid", cm.exception.body["error"])

    def test_a_geographic_crs_is_refused(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"boundary": self.HYD, "epsg": "EPSG:4326"})
        self.assertEqual(cm.exception.status, 422)

    def test_neither_form_supplied_is_a_400(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({})
        self.assertEqual(cm.exception.status, 400)


class TestEndpoints(unittest.TestCase):
    def test_boundary_endpoint_returns_ranked_candidates(self):
        import base64
        doc = kml_doc(polygon_pm("Plot A", box(d=0.004)), polygon_pm("boundary", box()))
        res = handle_boundary({"file": base64.b64encode(kmz(doc)).decode(), "name": "site.kmz"})
        self.assertEqual(res["crs"], "EPSG:32643")
        self.assertEqual(res["suggested"], 0)
        self.assertEqual(res["candidates"][0]["name"], "boundary")
        self.assertIn("areaHa", res["candidates"][0])
        self.assertEqual(len(res["candidates"][0]["lonlat"][0]), 2)

    def test_boundary_accepts_a_data_url(self):
        import base64
        doc = kml_doc(polygon_pm("boundary", box()))
        payload = "data:application/vnd.google-earth.kml+xml;base64," + \
                  base64.b64encode(doc).decode()
        self.assertTrue(handle_boundary({"file": payload})["candidates"])

    def test_boundary_without_a_file_is_a_400(self):
        with self.assertRaises(ApiError) as cm:
            handle_boundary({})
        self.assertEqual(cm.exception.status, 400)

    def test_boundary_with_undecodable_content_is_a_422(self):
        import base64
        with self.assertRaises(ApiError) as cm:
            handle_boundary({"file": base64.b64encode(b"not xml at all").decode()})
        self.assertEqual(cm.exception.status, 422)

    def test_terrain_without_lonlat_is_a_400(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"lonlat": [[LON, LAT]]})
        self.assertEqual(cm.exception.status, 400)

    def test_grid_bounds_match_what_the_ui_offers(self):
        self.assertEqual(terrain.DEFAULT_GRID_M, 5.0)
        self.assertEqual(terrain.NATIVE_M, 30.0)

    def test_terrain_rejects_an_absurd_grid(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"lonlat": box(), "gridM": 0.1})
        self.assertEqual(cm.exception.status, 400)

    def test_terrain_rejects_an_absurd_interval(self):
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"lonlat": box(), "contourIntervalM": 500})
        self.assertEqual(cm.exception.status, 400)

    def test_terrain_without_rasterio_is_a_503_not_a_crash(self):
        import importlib.util
        if importlib.util.find_spec("rasterio"):
            self.skipTest("rasterio is installed; the live path is covered elsewhere")
        with self.assertRaises(ApiError) as cm:
            handle_terrain({"lonlat": box()})
        self.assertEqual(cm.exception.status, 503)
        self.assertIn("rasterio", cm.exception.body["error"])


if __name__ == "__main__":
    unittest.main()
