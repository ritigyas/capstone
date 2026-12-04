import tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import networkx as nx
import numpy as np
import rasterio
from affine import Affine
from django.conf import settings
from django.test import SimpleTestCase, override_settings
from rasterio.crs import CRS
from shapely.geometry import box, mapping

from dispatch.services.depth import estimate_depth
from dispatch.services.distance_matrix import BIG_M_SECONDS, build_time_distance_matrix
from dispatch.services.geospatial import Grid, aligned, reference_metrics
from dispatch.services.vrp_solver import solve_priority_weighted_vrp
from dispatch.management.commands.build_punjab_research_release import population_partitions


def write_test_raster(path, data, crs, transform, nodata):
    with rasterio.open(path, "w", driver="GTiff", width=data.shape[1], height=data.shape[0],
                       count=1, crs=crs, transform=transform, dtype=data.dtype, nodata=nodata) as result:
        result.write(data, 1)


class GridAndDepthTests(SimpleTestCase):
    def test_grid_snaps_to_actual_dem_origin(self):
        transform = Affine(30, 0, 350015, 0, -30, 3500015)
        grid = Grid.around((350025, 3499950, 350065, 3500008), "EPSG:32643", transform)
        self.assertEqual(grid.transform, transform)
        self.assertEqual(grid.dimensions, (3, 2))
        self.assertEqual(grid.cell_area_km2, 0.0009)
        self.assertEqual(grid.mask(mapping(box(350015, 3499985, 350045, 3500015)), grid.crs).sum(), 1)
        with self.assertRaisesRegex(ValueError, "metre"):
            Grid(CRS.from_epsg(4326), transform, 3, 2)

    def test_legacy_zero_relaxation_does_not_turn_missing_coverage_into_dry(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "mask.tif"
            source_grid = Grid(CRS.from_epsg(32643), Affine(30, 0, 350000, 0, -30, 3500000), 2, 1)
            write_test_raster(path, np.array([[0, 1]], np.uint8), source_grid.crs, source_grid.transform, 0)
            destination = Grid(source_grid.crs, source_grid.transform * Affine.translation(-1, 0), 4, 1)
            with rasterio.open(path) as source:
                with self.assertRaisesRegex(ValueError, "CRS, transform"):
                    destination.require_raster(source)
                result = aligned(source, destination, categorical=True, dst_nodata=-1)
                np.testing.assert_array_equal(result, [[-1, -1, 1, -1]])
                assumed = aligned(source, destination, categorical=True, dst_nodata=-1, zero_is_dry=True)
                np.testing.assert_array_equal(assumed, [[-1, 0, 1, -1]])

    def test_missing_radar_pixels_do_not_seed_flood_depth(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            crs = "EPSG:32643"
            transform = Affine(30, 0, 350015, 0, -30, 3500015)
            write_test_raster(root / "dem.tif", np.array([[8, 8, 0], [6, 3, 0], [8, 8, 0]], np.float32),
                              crs, transform, -9999)
            write_test_raster(root / "flood.tif", np.array([[0, -1, -1], [0, 1, -1], [0, -1, -1]], np.int16),
                              crs, transform, -1)
            output = root / "depth.tif"
            report = estimate_depth(root / "flood.tif", root / "dem.tif", output)
            with rasterio.open(output) as depth:
                self.assertEqual(depth.transform, transform)
                self.assertEqual(depth.read(1)[1, 1], 3)
            self.assertEqual(report["shoreline_support_p95_m"], 30)
            self.assertFalse(report["independently_validated"])

    def test_supervised_confusion_requires_declared_common_observations(self):
        grid = Grid(CRS.from_epsg(32643), Affine(30, 0, 0, 0, -30, 0), 6, 1)
        predicted = np.array([[1, 1, 0, 0, 1, -1]])
        reference = np.array([[1, 0, 1, 0, -1, 1]])
        self.assertIsNone(reference_metrics(predicted, reference, grid)["confusion"])
        result = reference_metrics(predicted, reference, grid, matched_observations=True)
        self.assertEqual(result["confusion"]["tp"], 1)
        self.assertEqual(result["confusion"]["fp"], 1)
        self.assertEqual(result["confusion"]["fn"], 1)
        self.assertEqual(result["confusion"]["tn"], 1)
        self.assertAlmostEqual(result["common_valid_km2"], 0.0036)

    def test_scenario_overlap_conserves_population(self):
        grid = Grid(CRS.from_user_input("ESRI:54009"), Affine(10, 0, 0, 0, -10, 100), 10, 10)
        masks = {"district_total": np.ones(grid.dimensions, bool), "first": np.indices(grid.dimensions)[1] < 6,
                 "second": np.indices(grid.dimensions)[1] >= 4}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "population.tif"
            write_test_raster(path, np.array([[100]], np.float32), grid.crs,
                              Affine(100, 0, 0, 0, -100, 100), -200)
            self.assertEqual(population_partitions(masks, grid, path),
                             {"district_total": 100, "first": 60, "second": 60})


class RoutingReliabilityTests(SimpleTestCase):
    def test_reported_distance_is_for_the_fastest_path(self):
        graph = nx.DiGraph()
        graph.add_edge(1, 2, length_m=100, base_speed_kmph=5)
        graph.add_edge(1, 3, length_m=90, base_speed_kmph=50)
        graph.add_edge(3, 2, length_m=90, base_speed_kmph=50)
        with patch("dispatch.services.distance_matrix.load_networkx_graph_from_db", return_value=graph):
            data = build_time_distance_matrix(SimpleNamespace(), [1], [2], [
                {"id": 1, "vehicle_type": "truck", "speed_kmph": 40, "sab_osm_id": 1},
            ])
        self.assertEqual(data["distance_matrix"][0][1], 100)
        self.assertEqual(data["vehicle_distance_matrices"][0][0][1], 180)
        self.assertEqual(data["vehicle_time_matrices"][0][1][0], BIG_M_SECONDS)

    def test_fractional_overload_is_rejected(self):
        with override_settings(PRECISION_RELIEF={**settings.PRECISION_RELIEF, "VRP_TIME_LIMIT_SECONDS": 1}):
            data = {"nodes": [1, 2], "num_depots": 1, "vehicle_start_indices": [0],
                    "vehicle_time_matrices": [[[0, 20], [20, 0]]], "distance_matrix": [[0, 100], [100, 0]]}
            result = solve_priority_weighted_vrp(data, [{"id": 1, "capacity_kg": 100.2}], [100.4], [1], 300)
        self.assertEqual(result["routes"], [])
        self.assertEqual(result["unassigned_reasons"]["1"]["demand_kg"], 100.4)

    def test_depot_stock_is_shared_across_vehicles(self):
        matrix = [[0, 20, 20], [20, 0, 20], [20, 20, 0]]
        data = {"nodes": [1, 2, 3], "num_depots": 1, "vehicle_start_indices": [0, 0],
                "vehicle_time_matrices": [matrix, matrix], "distance_matrix": matrix}
        vehicles = [{"id": 1, "depot_id": 1, "capacity_kg": 10}, {"id": 2, "depot_id": 1, "capacity_kg": 10}]
        with override_settings(PRECISION_RELIEF={**settings.PRECISION_RELIEF, "VRP_TIME_LIMIT_SECONDS": 1}):
            result = solve_priority_weighted_vrp(data, vehicles, [6, 6], [1, 1], 300,
                                                 commodities=[{"water_liters": 6}, {"water_liters": 6}],
                                                 depot_inventory={1: {"water_liters": 10}})
        self.assertEqual(len(result["unassigned_node_indices"]), 1)
        self.assertEqual(sum(route["load_kg"] for route in result["routes"]), 6)
