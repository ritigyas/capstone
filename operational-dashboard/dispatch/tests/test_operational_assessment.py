from datetime import datetime
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import numpy as np
import rasterio
from affine import Affine
from django.test import SimpleTestCase
from rasterio.crs import CRS
from shapely.geometry import box, mapping

from dispatch.services.dated_fusion import dated_fusion
from dispatch.operations_views import planning_options
from dispatch.services.geospatial import Grid
from dispatch.services.operational_impact import cluster_components, robust_depth
from dispatch.services.relief_planning import demand_plan, reference_dispatch_inputs, reference_relief_summary


class OperationalAssessmentTests(SimpleTestCase):
    def test_robust_depth_rejects_isolated_dem_spike_and_keeps_unobserved_unknown(self):
        labels = np.zeros((9, 9), dtype=int)
        labels[2:7, 2:7] = 1
        dem = np.full(labels.shape, 200.0)
        dem[labels == 1] = 199.0
        dem[4, 4] = 180
        depths, diagnostic = robust_depth(labels, dem, np.ones_like(labels, dtype=bool), (30, 30),
                                          {"rim_support_m": 250, "window_m": 180, "min_rim_cells": 4,
                                           "rim_percentile": 25, "terrain_outlier_sigma": 6,
                                           "terrain_min_residual_m": 2})
        self.assertEqual(depths[4, 4], -9999)
        self.assertEqual(depths[5, 4], 1)
        self.assertEqual(depths[0, 0], -9999)
        self.assertEqual(diagnostic["flood_pixels_flagged_as_local_dem_outliers"], 1)

    def test_clusters_do_not_merge_known_disconnected_road_groups(self):
        geometry = {index: mapping(box(index * 10, 0, index * 10 + 4, 4)) for index in (1, 2, 3)}
        people = np.array([[0, 2, 3, 4]])
        groups = cluster_components(geometry, people, 30, road_groups={1: 4, 3: 8})
        self.assertEqual(sorted(map(len, groups)), [1, 2])
        self.assertFalse(any(1 in group and 3 in group for group in groups))

    def test_official_demand_keeps_totals_after_allocating_integer_kits(self):
        product = {"simulated": False,
                   "population_impact": {"official": {"people": 1001}, "direct": 21,
                                         "bands": [{"radius_m": 250, "cumulative": 100}]},
                   "clusters": [{"id": key, "population_affected": direct,
                                 "population_bands": [{"radius_m": 250, "cumulative": near}]}
                                for key, direct, near in [(1, 12, 35), (2, 9, 65)]]}
        plan = demand_plan(product, "official", "low", 3)
        self.assertEqual(plan["beneficiaries"], 250)
        self.assertEqual(plan["commodities"]["drinking_water_l"], 2250)
        for item, count in plan["commodities"].items():
            self.assertEqual(sum(zone[item] for zone in plan["cluster_commodities"].values()), count)
        self.assertEqual(planning_options({}), ("official", "low", 1))
        self.assertEqual(planning_options({"basis": "direct"}), ("direct", "low", 1))
        summary, zone_water = reference_relief_summary(product)
        self.assertEqual(summary["basis_population"], 1001)
        self.assertEqual(summary["water_litres"], 3750)
        self.assertEqual(sum(zone_water.values()), 3750)
        inputs = reference_dispatch_inputs({"candidate_stops": [{"zone_id": 2}]}, zone_water)
        self.assertEqual(inputs["candidate_stops"][0]["water_litres"], zone_water[2])

    def test_dated_radar_can_add_local_water_and_nodata_cannot_vote(self):
        crs = CRS.from_epsg(32643)
        grid = Grid(crs, Affine.translation(500000, 3500000) * Affine.scale(30, -30), 5, 5)
        date = datetime.fromisoformat("2025-09-04T06:00:00+05:30").isoformat()
        with TemporaryDirectory() as tmp:
            directory = Path(tmp)
            reference = np.zeros(grid.dimensions, dtype=bool)
            reference[2, 2] = True
            probability = np.zeros(grid.dimensions, dtype=np.float32)
            probability[2, 2:4] = 0.97
            probability[2, 4] = -1
            profile = {"driver": "GTiff", "height": 5, "width": 5, "count": 1, "crs": crs,
                       "transform": grid.transform, "dtype": "float32", "nodata": -1}
            for name, values in (("reference.tif", reference), ("probability.tif", probability)):
                with rasterio.open(directory / name, "w", **profile) as output:
                    output.write(values.astype(np.float32), 1)
            metadata = {"observation": {"acquired_at": date, "sensor": "Sentinel-1", "district": "ASR2025",
                                        "phase": "event", "product_id": "test-scene"},
                        "checkpoint_sha256": "a" * 64, "threshold": 0.5}
            (directory / "metadata.json").write_text(json.dumps(metadata))
            (directory / "manifest.json").write_text(json.dumps(
                {"unet_sar": {"probability": "probability.tif", "metadata": "metadata.json"}}))
            profile = {"district_code": "ASR2025", "weights": {"unet_sar": 0.75},
                       "quality_thresholds": {"min_coverage": 0.8, "max_area_share": 0.5, "min_reference_overlap": 0.1},
                       "terrain_rise_limit_m": 2, "experimental_radius_m": 90}
            settings = {"max_reference_hours": 48, "wet_probability": 0.85, "independent_support": 1}
            added, evidence = dated_fusion(directory, grid, np.ones_like(reference), reference,
                                           np.zeros_like(probability), settings, profile, {date: directory / "reference.tif"})
        self.assertTrue(added[2, 3])
        self.assertFalse(added[2, 4])
        self.assertEqual(evidence["added_pixels"], 1)
