from django.test import SimpleTestCase

from dispatch.services.evaluation import benchmark_gap, district_evaluation


class EvaluationTests(SimpleTestCase):
    def test_signed_gap_and_missing_values(self):
        self.assertEqual(benchmark_gap(125, 100), {"people": 25, "percent": 25})
        self.assertEqual(benchmark_gap(75, 100), {"people": -25, "percent": -25})
        self.assertEqual(benchmark_gap(0, 0), {"people": 0, "percent": None})
        self.assertIsNone(benchmark_gap(None, 100))

    def test_benchmarks_use_only_district_population_and_recompute_by_date(self):
        current = {
            "district_code": "ASR2025", "metric": "People affected", "role": "benchmark",
            "value": "200", "as_of": "2025-09-19", "source": "State bulletin", "url": "https://example.org",
        }
        earlier = {**current, "value": "100", "as_of": "2025-09-03"}
        other = [dict(current, district_code="PUNJAB"), dict(current, metric="People evacuated")]
        models = [{"model": "unet_sar", "population": {"people": 150, "screened_people": 75}}]
        dates = district_evaluation("ASR2025", [earlier, *other, current], models)["benchmarks"]
        self.assertEqual([item["reported"] for item in dates], [200, 100])
        self.assertEqual(dates[0]["models"]["unet_sar"]["full"]["percent"], -25)
        self.assertEqual(dates[1]["models"]["unet_sar"]["full"]["percent"], 50)
        self.assertEqual(dates[1]["models"]["unet_sar"]["screened"]["percent"], -25)
