import numpy as np
from django.test import SimpleTestCase

from tools.fuse_aligned_probabilities import combine


class ProbabilityFusionTests(SimpleTestCase):
    def test_cloud_unknown_falls_back_to_radar(self):
        sar = np.array([[0.8, 0.8, -1, -1, 0.1]])
        optical = np.array([[0.9, -1, 0.9, -1, 0.5]])
        values, evidence = combine(sar, optical, sar_weight=0.5, threshold=0.6)
        np.testing.assert_allclose(values, [[0.85, 0.8, 0.9, -1, 0.3]])
        np.testing.assert_array_equal(evidence, [[3, 2, 2, -1, 1]])

    def test_confidence_values_above_one_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "Flood probabilities"):
            combine(np.array([[4]]), np.array([[0.4]]), sar_weight=0.5, threshold=0.6)
