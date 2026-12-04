from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from dispatch.models import District, FloodEvent


class DistrictReportTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.district = District.objects.create(
            code="ASR2025", name="Amritsar", state="Punjab", boundary_geojson={},
        )
        FloodEvent.objects.create(
            district=cls.district, source_model="unet_sar", flood_extent_km2=87.741,
            mask_geojson={"type": "FeatureCollection", "features": []},
            data_notes={"population": {"people": 79257, "screened_people": 18422}},
        )

    @patch("dispatch.report_pages.raw_profile", return_value={"residents": 120000})
    def test_comparison_page_uses_selected_bulletin(self, raw_profile):
        response = self.client.get(reverse("model-comparison"), {
            "district": self.district.pk, "date": "2025-09-03",
        })
        self.assertContains(response, "117,534")
        self.assertContains(response, "2,466 more")
        self.assertContains(response, "120,000")
        self.assertContains(response, "Inside the footprint or within 500 m")
        self.assertContains(response, "Reference sources")

    @patch("dispatch.report_pages.raw_profile", return_value={"residents": 120000})
    def test_comparison_and_accuracy_api_keep_maps_out_of_reports(self, raw_profile):
        path = reverse("model-comparison-api", args=[self.district.pk])
        data = self.client.get(path).json()
        self.assertEqual(data["benchmarks"][0]["models"]["unet_sar"]["full"]["people"], -56848)
        self.assertEqual(data["benchmarks"][0]["models"]["unet_sar"]["nearby_500m"]["people"], -16105)
        self.assertNotIn("observed_geojson", data["event_assessment"])
        self.assertNotIn("road_access", data)
        self.assertEqual(self.client.post(path).status_code, 405)
        accuracy = self.client.get(reverse("model-accuracy-api", args=[self.district.pk])).json()
        self.assertIn("held_out", accuracy)
        self.assertNotIn("benchmarks", accuracy)
        self.assertEqual(accuracy["population_comparison"], data["population_comparison"])

    def test_operations_page_still_serves_map_and_clusters(self):
        page = self.client.get(reverse("command-dashboard", args=[self.district.pk]))
        self.assertContains(page, 'id="map"')
        self.assertContains(page, "Priority relief zones")
        self.assertNotContains(page, "Reported impact and model estimates")
        url = reverse("live-command-map", args=[self.district.pk])
        data = self.client.get(url, {"model": "unet_sar", "view": "operations"}).json()
        self.assertIn("clusters", data)
        self.assertIn("event_assessment", data)
        self.assertNotIn("model_comparison", data)
        self.assertEqual(self.client.get(url).json()["assessment_mode"], "reference")
        self.assertIn("model_comparison", self.client.get(url, {"view": "research"}).json())
