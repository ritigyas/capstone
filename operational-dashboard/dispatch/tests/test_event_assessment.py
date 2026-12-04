from django.test import SimpleTestCase
import numpy as np

from dispatch.management.commands.prepare_punjab_event_assessment import evidence_assisted, overlap


class EventAssessmentTests(SimpleTestCase):
    def test_predictions_only_extend_the_nearby_published_footprint(self):
        known = np.array([[True, False, False, False, False]])
        proposed = np.array([[False, False, True, True, True]])
        actual = evidence_assisted(known, proposed, (30, 30))
        np.testing.assert_array_equal(actual, [[True, False, True, True, False]])
        np.testing.assert_array_equal(evidence_assisted(np.zeros_like(known), proposed, (30, 30)), np.zeros_like(known))

    def test_overlap_uses_only_positive_footprints(self):
        predicted = np.array([[True, True, False, False]])
        reference = np.array([[True, False, True, False]])
        self.assertEqual(overlap(predicted, reference), {"mapped_flood_recovered": 0.5, "positive_iou": 1 / 3})
        self.assertIsNone(overlap(predicted, np.zeros_like(reference))["mapped_flood_recovered"])
