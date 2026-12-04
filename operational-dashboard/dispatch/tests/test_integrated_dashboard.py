from unittest.mock import patch

from django.test import TestCase
from django.urls import reverse

from dispatch.models import District
from dispatch.services.integrated_assessment import assessment_for, stored_approach
from dispatch.services.relief_planning import demand_plan


class IntegratedDashboardTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.amritsar, cls.gurdaspur = [
            District.objects.create(code=code, name=name, state="Punjab", boundary_geojson={})
            for code, name in (("ASR2025", "Amritsar"), ("GSP2025", "Gurdaspur"))
        ]

    def test_all_pages_preserve_the_selected_district_and_release(self):
        names = ("command-dashboard-home", "population-impact", "relief-demand",
                 "route-optimization", "integrated-validation")
        for district in (self.amritsar, self.gurdaspur):
            revisions = set()
            for name in names:
                with self.subTest(district=district.code, page=name):
                    # Zero trucks exercises the deliberate no-availability case cheaply.
                    query = {"district": district.pk, "vehicles": 0}
                    response = self.client.get(reverse(name), query)
                    self.assertContains(response, f"2025 Punjab Floods · {district.name}")
                    for link in names:
                        self.assertContains(response, f"{reverse(link)}?district={district.pk}")
                    self.assertEqual(len(response.context["nav"]), 5)
                    revisions.add(response.context["assessment_version"])
            self.assertEqual(len(revisions), 1)
            data = self.client.get(reverse("operations-api", args=[district.pk, "population"])).json()
            self.assertEqual(revisions, {data["assessment_version"]})
            maps = self.client.get(reverse("integrated-map", args=[district.pk])).json()
            self.assertEqual(revisions, {maps["assessment_version"]})
            self.assertIn("severity", maps)
            self.assertNotIn("model_comparison", maps)

    def test_amritsar_regression_and_exclusive_bands(self):
        home = self.client.get(reverse("command-dashboard", args=[self.amritsar.pk]))
        self.assertAlmostEqual(home.context["area"], 99.8, places=1)
        self.assertEqual(home.context["exposure"], 113379)
        self.assertEqual(home.context["official"]["people"], 136105)
        self.assertEqual(len(home.context["zones"]), 121)
        self.assertEqual(home.context["isolated"], 64)
        self.assertNotContains(home, "assessment-select")

        for district in (self.amritsar, self.gurdaspur):
            product = assessment_for(district.code)
            for index, band in enumerate(product["population_impact"]["bands"]):
                self.assertEqual(band["exclusive"], sum(
                    zone["population_bands"][index]["exclusive"] for zone in product["clusters"]
                ))
        response = self.client.get(reverse("population-impact"), {"district": self.amritsar.pk, "radius": 250})
        self.assertEqual(response.context["radius"], 250)
        self.assertEqual(response.context["exposure"], response.context["bands"][1]["cumulative"])
        self.assertEqual(self.client.get(reverse("population-impact"), {"radius": 400}).status_code, 400)

    def test_default_water_and_custom_plan(self):
        url = reverse("relief-demand")
        response = self.client.get(url, {"district": self.amritsar.pk, "vehicles": 0})
        self.assertEqual(response.context["plan"]["beneficiaries"], 34026)
        self.assertEqual(response.context["daily_water"], 510390)
        self.assertEqual(response.context["fleet"]["vehicle_count"], 0)
        response = self.client.get(url, {"district": self.amritsar.pk, "vehicles": 0, "days": 3, "drinking": 4})
        self.assertEqual(response.context["water"], 34026 * 16 * 3)
        self.assertEqual(self.client.get(url, {"capacity": 0}).status_code, 400)

        product = assessment_for(self.amritsar.code)
        plan = demand_plan(product, "official", "low", 1)
        self.assertEqual(sum(plan["cluster_beneficiaries"].values()), plan["beneficiaries"])

    def test_validation_reports_reference_tradeoffs_and_keeps_legacy_reports_secondary(self):
        response = self.client.get(reverse("integrated-validation"), {"district": self.amritsar.pk})
        self.assertContains(response, "The installed operational footprint contains no supplementary model pixels")
        self.assertContains(response, "15.82 pp")
        self.assertContains(response, "1.15 pp")
        self.assertLess(response.context["differences"]["precision"], 0)
        self.assertContains(response, "Technical appendix")
        self.assertContains(response, "Forward-temporal NRSC checks")

    def test_missing_map_returns_unavailable_and_inaccessible_route_has_no_geometry(self):
        with patch("dispatch.integrated_views.assessment_for", return_value=None):
            self.assertEqual(self.client.get(reverse("integrated-map", args=[self.amritsar.pk])).status_code, 503)
        product = assessment_for(self.amritsar.code)
        isolated = next(zone for zone in product["clusters"] if zone["access"] == "potentially_isolated")
        response = self.client.get(reverse("route-optimization"), {"district": self.amritsar.pk, "zone": isolated["id"]})
        self.assertContains(response, "No modeled road access found")
        self.assertIsNone(response.context["route"])
        zone_id = int(next(iter(product["road_access"]["routes"])))
        result = stored_approach(product, product["planning_roads"]["depots"][0], {"id": zone_id,
                                 **{key: next(zone[key] for zone in product["clusters"] if zone["id"] == zone_id)
                                    for key in ("centroid_longitude", "centroid_latitude")}}, "time")
        for index in (0, -1):
            self.assertEqual(result["baseline"]["geometry"]["coordinates"][index],
                             result["recommended"]["geometry"]["coordinates"][index])

