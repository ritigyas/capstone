import tempfile
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
from django.test import SimpleTestCase
from pyproj import Transformer
from rasterio.transform import from_origin
from shapely.geometry import Point, box, mapping

from dispatch.services.case_study_routing import build_access, district_network


class FloodRoutingTests(SimpleTestCase):
    def test_flooded_shortest_path_is_replaced_by_dry_one_way_path(self):
        convert = Transformer.from_crs(32643, 4326, always_xy=True)
        x, y = 500_000, 3_500_000
        a, b, c, d = [convert.transform(x + dx, y + dy) for dx, dy in [(0, 50), (300, 50), (0, 200), (300, 200)]]
        segments = [
            (1, 2, a, b, "residential", 1, "Direct road"),
            (1, 3, a, c, "residential", 1, "Detour"),
            (3, 4, c, d, "residential", 1, "Detour"),
            (4, 2, d, b, "residential", 1, "Detour"),
        ]
        network = district_network(segments, mapping(box(a[0] - .01, a[1] - .01, b[0] + .01, c[1] + .01)))
        self.assertFalse(network[0].has_edge(2, 1))
        zone = SimpleNamespace(pk=7, geometry_geojson=mapping(Point(b).buffer(0.00001)))
        office = SimpleNamespace(longitude=a[0], latitude=a[1])
        with tempfile.TemporaryDirectory() as directory:
            raster_path = Path(directory) / "depth.tif"
            with rasterio.open(
                raster_path, "w", driver="GTiff", dtype="float32", width=40, height=40,
                count=1, crs="EPSG:32643", transform=from_origin(x, y + 300, 10, 10), nodata=-9999,
            ) as target:
                depth = np.full((40, 40), -9999, dtype=np.float32)
                depth[24:26, 15] = 0.4
                target.write(depth, 1)
            result = build_access(SimpleNamespace(depth_raster_path=raster_path), [zone], office, network, "")

        self.assertEqual(result["blocked_count"], 1)
        access = result["routes"]["7"]
        self.assertEqual(access["baseline"]["geometry"]["coordinates"], [a, b])
        self.assertEqual(access["route"]["geometry"]["coordinates"], [a, c, d, b])
        self.assertGreater(access["route"]["distance_km"], access["baseline"]["distance_km"])
