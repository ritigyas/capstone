import tempfile
from pathlib import Path

import numpy as np
import rasterio
from django.test import SimpleTestCase
from rasterio.transform import from_origin

from dispatch.services.population import estimate_exposure


class PopulationExposureTests(SimpleTestCase):
    def test_partial_cell_exposure_excludes_dry_and_counts_only_deep_subset(self):
        crs = "ESRI:54009"
        depth = np.full((10, 10), -1, dtype=np.float32)
        depth[:, :5] = 0.1
        depth[:, :2] = 0.5
        wet = depth >= 0
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "population.tif"
            with rasterio.open(
                path, "w", driver="GTiff", dtype="float32", width=1, height=1, count=1,
                crs=crs, transform=from_origin(0, 100, 100, 100),
            ) as raster:
                raster.write(np.array([[40]], dtype=np.float32), 1)
            all_exposed, deep_exposed = estimate_exposure(
                path, wet.astype(np.int32), wet, depth, from_origin(0, 100, 10, 10), crs, 1,
            )
        np.testing.assert_allclose(all_exposed, [0, 20])
        np.testing.assert_allclose(deep_exposed, [0, 8])
