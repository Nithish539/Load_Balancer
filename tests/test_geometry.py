import unittest

from groundmodel.core.geometry import Grid, offset_polygon, point_in_polygon, polygon_area

SQUARE = [(0, 0), (100, 0), (100, 100), (0, 100)]


class TestGeometry(unittest.TestCase):
    def test_area(self):
        self.assertAlmostEqual(polygon_area(SQUARE), 10000.0)

    def test_area_is_orientation_independent(self):
        self.assertAlmostEqual(polygon_area(SQUARE[::-1]), polygon_area(SQUARE))

    def test_directional_offset_matches_hand_calculation(self):
        off = offset_polygon(SQUARE, north=5, south=2, east=3, west=1)
        self.assertAlmostEqual(polygon_area(off), (100 - 1 - 3) * (100 - 5 - 2))

    def test_offset_keeps_vertex_order(self):
        off = offset_polygon(SQUARE, 1, 1, 1, 1)
        self.assertEqual(len(off), 4)
        self.assertAlmostEqual(off[0][0], 1.0)
        self.assertAlmostEqual(off[0][1], 1.0)

    def test_point_in_polygon(self):
        self.assertTrue(point_in_polygon((50, 50), SQUARE))
        self.assertFalse(point_in_polygon((150, 50), SQUARE))

    def test_grid_area_matches_polygon(self):
        g = Grid(SQUARE, 1.0)
        self.assertEqual(g.nx, 100)
        self.assertEqual(g.ny, 100)
        self.assertAlmostEqual(g.masked_area, 10000.0)


if __name__ == "__main__":
    unittest.main()


class TestOffsetRobustness(unittest.TestCase):
    """Awkward outlines must offset cleanly: the working area is the basement outline + strip, never more."""

    def _check(self, poly):
        from groundmodel.core.geometry import offset_polygon, polygon_area, point_in_polygon
        exc = offset_polygon(poly, 3, 3, 3, 3)
        work = offset_polygon(exc, 1.2, 1.2, 1.2, 1.2, outward=True)
        self.assertTrue(exc and work)
        self.assertLess(polygon_area(exc), polygon_area(poly))
        self.assertGreater(polygon_area(work), polygon_area(exc))
        self.assertLess(polygon_area(work), polygon_area(poly))
        self.assertTrue(all(point_in_polygon(q, poly) for q in work))
        return polygon_area(exc), polygon_area(work)

    def test_square_is_exact(self):
        exc, work = self._check([(0, 0), (200, 0), (200, 200), (0, 200)])
        self.assertAlmostEqual(exc, 194.0 ** 2, places=6)
        self.assertAlmostEqual(work, 196.4 ** 2, places=6)

    def test_clockwise_outline_gives_the_same_answer(self):
        exc, work = self._check([(0, 0), (0, 200), (200, 200), (200, 0)])
        self.assertAlmostEqual(exc, 194.0 ** 2, places=6)

    def test_narrow_notch_needle_and_strip(self):
        self._check([(0, 0), (200, 0), (200, 200), (104, 200), (104, 150), (100, 150), (100, 200), (0, 200)])
        self._check([(0, 0), (200, 0), (200, 200), (100, 200), (100, 600), (99, 200), (0, 200)])
        self._check([(0, 0), (200, 0), (200, 200), (106, 200), (106, 300), (100, 300), (100, 200), (0, 200)])

    def test_self_crossing_outline_is_reported(self):
        from groundmodel.core.geometry import polygon_self_intersects, offset_polygon
        bowtie = [(0, 0), (200, 200), (200, 0), (0, 200)]
        self.assertTrue(polygon_self_intersects(bowtie))
        self.assertEqual(offset_polygon(bowtie, 3, 3, 3, 3), [])
