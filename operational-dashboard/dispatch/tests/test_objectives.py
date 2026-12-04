import tempfile
from pathlib import Path

import rasterio
import numpy as np
from django.test import TestCase, SimpleTestCase, Client
from rasterio.transform import from_origin

from dispatch.management.commands.ingest_flood_mask import Command as IngestFloodMaskCommand
from dispatch.models import District, FloodEvent, RoadNode, RoadEdge, SeniorAuthorityBuilding
from dispatch.services.pruning import prune_district_graph
from dispatch.services.road_graph import load_networkx_graph_from_db
from dispatch.services.vrp_solver import solve_priority_weighted_vrp


class GeospatialIngestionTests(SimpleTestCase):
    def test_raster_mask_is_reprojected_and_area_uses_metric_geometry(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            raster_path = Path(temp_dir) / "mask.tif"
            with rasterio.open(
                raster_path,
                "w",
                driver="GTiff",
                height=2,
                width=2,
                count=1,
                dtype="uint8",
                crs="EPSG:32643",
                transform=from_origin(690000, 3520000, 10, 10),
                nodata=0,
            ) as destination:
                destination.write(np.array([[1, 0], [0, 0]], dtype="uint8"), 1)

            geojson, extent_km2 = IngestFloodMaskCommand()._vectorize_raster(str(raster_path))

        self.assertEqual(geojson["source_crs_epsg"], "EPSG:4326")
        self.assertAlmostEqual(extent_km2, 0.0001, delta=0.00001)
        coords = geojson["features"][0]["geometry"]["coordinates"][0]
        self.assertTrue(all(70 <= point[0] <= 80 and 25 <= point[1] <= 40 for point in coords))


class RoadPruningTests(TestCase):
    def setUp(self):
        self.district = District.objects.create(
            name="Metric Test District",
            state="Test",
            code="METRIC01",
            boundary_geojson={"type": "Polygon", "coordinates": [[[74.9, 31.9], [75.1, 31.9], [75.1, 32.1], [74.9, 32.1], [74.9, 31.9]]]},
        )
        self.from_node = RoadNode.objects.create(district=self.district, osm_id=101, latitude=32.0, longitude=75.0)
        self.to_node = RoadNode.objects.create(district=self.district, osm_id=102, latitude=32.0, longitude=75.002)
        self.edge = RoadEdge.objects.create(
            district=self.district,
            osm_id=101,
            u_node=self.from_node,
            v_node=self.to_node,
            geometry_geojson={"type": "LineString", "coordinates": [[75.0, 32.0], [75.002, 32.0]]},
            length_m=190,
            highway_class="tertiary",
            default_speed_kmph=30,
            is_oneway=True,
        )
        coords = [[75.0002, 32.0], [75.0018, 32.0]]
        self.event = FloodEvent.objects.create(
            district=self.district,
            source_model="fused",
            captured_at="2026-08-01T00:00:00Z",
            mask_geojson={
                "type": "Polygon",
                "coordinates": [[[coords[0][0], coords[0][1]], [coords[1][0], coords[1][1]], [coords[1][0], coords[1][1] + 0.0002], [coords[0][0], coords[0][1] + 0.0002], [coords[0][0], coords[0][1]]]],
            },
        )

    def test_pruning_uses_metric_buffer_and_reports_current_pruned_edges_on_repeat(self):
        first = prune_district_graph(self.district, self.event)
        self.edge.refresh_from_db()
        self.assertTrue(self.edge.is_submerged)
        self.assertEqual(first["pruned_edge_count"], 1)

        second = prune_district_graph(self.district, self.event)
        self.edge.refresh_from_db()
        self.assertEqual(second["pruned_edge_count"], 1)
        self.assertEqual(second["newly_pruned_edge_count"], 0)
        self.assertEqual(self.edge.last_flood_event_id, self.event.id)

    def test_oneway_graph_does_not_invent_reverse_traversal(self):
        graph = load_networkx_graph_from_db(self.district, only_non_submerged=False)
        self.assertTrue(graph.has_edge(101, 102))
        self.assertFalse(graph.has_edge(102, 101))


class MultiDepotRoutingTests(SimpleTestCase):
    def test_vehicle_routes_start_and_return_to_their_assigned_depot(self):
        inf = 10**7
        vehicle_time_matrices = [
            [[0, inf, 100], [inf, 0, 100], [100, 100, 0]],
            [[0, inf, 30], [inf, 0, 30], [30, 30, 0]],
        ]
        distance_data = {
            "nodes": ["SAB-A", "SAB-B", "CLUSTER"],
            "num_depots": 2,
            "vehicle_start_indices": [0, 1],
            "vehicle_time_matrices": vehicle_time_matrices,
            "time_matrix": vehicle_time_matrices[0],
            "distance_matrix": [[0, inf, 1000], [inf, 0, 300], [1000, 300, 0]],
            "reachability": [[True, False, True], [False, True, True], [True, True, True]],
        }
        vehicles = [
            {"id": 1, "capacity_kg": 800, "vehicle_type": "truck"},
            {"id": 2, "capacity_kg": 800, "vehicle_type": "truck"},
        ]
        solution = solve_priority_weighted_vrp(distance_data, vehicles, [500], [0.8], 3600)

        self.assertEqual(solution["status"], "routed")
        self.assertEqual(len(solution["routes"]), 1)
        route = solution["routes"][0]
        self.assertEqual(route["vehicle"]["id"], 2)
        self.assertEqual(route["total_time_s"], 60)
        self.assertEqual(route["total_distance_m"], 600)


class DashboardTests(TestCase):
    def test_dashboard_and_command_map_api_are_served(self):
        district = District.objects.create(
            name="Dashboard Test District",
            state="Test",
            code="DASH01",
            boundary_geojson={"type": "Polygon", "coordinates": [[[74, 31], [75, 31], [75, 32], [74, 32], [74, 31]]]},
        )
        client = Client()
        page = client.get(f"/command/{district.id}/")
        payload = client.get(f"/api/command-map/{district.id}/")

        self.assertContains(page, "No Punjab districts are configured", status_code=503)
        self.assertEqual(payload.status_code, 200)
        self.assertIn("flood_event", payload.json())
