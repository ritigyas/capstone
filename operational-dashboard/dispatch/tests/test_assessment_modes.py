from unittest.mock import patch

import numpy as np
from django.test import TestCase
from django.urls import reverse

from dispatch.models import District, FloodEvent
from dispatch.services.assessment import quality_checks, rounded_partition, spatial_additions


class AssessmentModesTests(TestCase):
    def test_quality_checks_withhold_unverified_sensor_and_keep_eligible_sensor(self):
        unet, prithvi = "unet_sar", "prithvi_optical"
        profile = {
            "area_km2": 100, "weights": {unet: 0.75, prithvi: 0.25},
            "quality_thresholds": {
                "max_area_share": 0.5, "max_population_share": 0.5, "max_invalid_overlap": 0.02,
                "min_intermodel_iou": 0.05, "min_reference_overlap": 0.1,
                "max_zero_depth_share": 0.5, "min_coverage": 0.8,
            },
        }
        coverage = {
            "district_raster_extent_share": 0.95, "comparable_observation_coverage": 0.9,
            "invalid_overlap_share": 0.01, "acquired_at": "2025-09-02",
        }
        depth = {"zero_depth_pixels": 2, "flooded_pixels": 10}
        summary = {
            "positive_footprint_agreement": {
                unet: {"prediction_km2": 10, "positive_footprint_iou": 0.25},
                prithvi: {"prediction_km2": 65, "positive_footprint_iou": 0.03},
                "intersection": {"prediction_km2": 8}, "union": {"prediction_km2": 67},
            },
            "legacy_raster_extent": {
                unet: coverage,
                prithvi: {**coverage, "acquired_at": None, "invalid_overlap_share": None},
            },
            "depth_proxies": {unet: depth, prithvi: depth},
            "exposure_people": {unet: 50, prithvi: 820, "district_total": 1000},
        }
        result = quality_checks(summary, profile)
        self.assertEqual(result[unet]["effective_weight"], 0.75)
        self.assertEqual(result[prithvi]["effective_weight"], 0)
        self.assertIn("Large flood footprint", result[prithvi]["warnings"])
        self.assertIn("Acquisition date unavailable", result[prithvi]["warnings"])

    def test_screened_votes_cannot_expand_footprint_and_rounding_conserves_people(self):
        reference = np.array([[True, False, False]])
        predictions = {"radar": np.ones_like(reference)}
        terrain = np.array([[20, 21, 25]])
        rejected = spatial_additions(reference, predictions, terrain, {"radar": 0}, 90, 2, 0.5, (30, 30))
        np.testing.assert_array_equal(rejected, [[False, False, False]])
        retained = spatial_additions(reference, predictions, terrain, {"radar": 0.75}, 90, 2, 0.5, (30, 30))
        np.testing.assert_array_equal(retained, [[False, True, False]])
        np.testing.assert_array_equal(rounded_partition(np.array([2.8, 3.7, 4.1])), [3, 4, 4])

    @patch("dispatch.assessment_views.load_reference", return_value=None)
    def test_missing_reference_never_falls_back_to_raw_or_demo(self, load_reference):
        district = District.objects.create(code="ASR2025", name="Amritsar", state="Punjab", boundary_geojson={})
        response = self.client.get(reverse("reference-assessment", args=[district.pk]))
        self.assertEqual(response.status_code, 503)
        load_reference.assert_called_once_with(district.code)

    def test_production_operations_api_rejects_simulated_population(self):
        district = District.objects.create(code="ASR2025", name="Amritsar", state="Punjab", boundary_geojson={})
        path = reverse("operations-api", args=[district.pk, "routes"])
        self.assertEqual(self.client.get(path, {"basis": "simulated"}).status_code, 400)

    @patch("dispatch.assessment_views.load_demo")
    @patch("dispatch.assessment_views.load_reference")
    def test_reported_count_matches_bulletin_across_all_four_modes(self, reference, demo):
        district = District.objects.create(code="ASR2025", name="Amritsar", state="Punjab", boundary_geojson={})
        reference.return_value = {"flood_event": {"data_notes": {"population": {"people": 6882}}}}
        demo.return_value = {"flood_event": {"data_notes": {"population": {"people": 2775}}}}
        checks = [(reverse("reference-assessment", args=[district.pk]), {}, 6882),
                  (reverse("demo-assessment", args=[district.pk]), {}, 2775)]
        for model, count in (("unet_sar", 79000), ("prithvi_optical", 1989000)):
            FloodEvent.objects.create(district=district, source_model=model, flood_extent_km2=2,
                                      mask_geojson={"type": "FeatureCollection", "features": []},
                                      data_notes={"population": {"people": count}})
            checks.append((reverse("live-command-map", args=[district.pk]),
                           {"view": "operations", "model": model}, count))
        for path, query, count in checks:
            response = self.client.get(path, query).json()
            self.assertEqual(response["reported_impact"]["people"], 136105)
            self.assertEqual(response["flood_event"]["data_notes"]["population"]["people"], count)
