import unittest

import numpy as np

from groundmodel.core.interpolation import Interpolator, mean_sample_spacing


class TestInterpolation(unittest.TestCase):
    pts = [(0, 0), (10, 0), (0, 10), (10, 10)]
    vals = [10.0, 20.0, 20.0, 30.0]

    def test_idw_is_exact_at_samples(self):
        it = Interpolator(self.pts, self.vals)
        z = it(np.array([p[0] for p in self.pts]), np.array([p[1] for p in self.pts]))
        np.testing.assert_allclose(z, self.vals)

    def test_idw_centre_is_the_mean_of_symmetric_samples(self):
        it = Interpolator(self.pts, self.vals)
        self.assertAlmostEqual(float(it(np.array([5.0]), np.array([5.0]))[0]), 20.0)

    def test_linear_falls_back_to_nearest_outside_the_hull(self):
        it = Interpolator(self.pts, self.vals, method="linear")
        self.assertAlmostEqual(float(it(np.array([-50.0]), np.array([-50.0]))[0]), 10.0)

    def test_constant_field_stays_constant(self):
        it = Interpolator(self.pts, [7.0] * 4)
        z = it(np.linspace(0, 10, 5), np.linspace(0, 10, 5))
        np.testing.assert_allclose(z, 7.0)

    def test_mean_spacing(self):
        self.assertAlmostEqual(mean_sample_spacing(self.pts), 10.0)


if __name__ == "__main__":
    unittest.main()
