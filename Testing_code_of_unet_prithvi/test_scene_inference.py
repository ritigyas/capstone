"""Synthetic tests for SAR units, optical quality masks, and tiled inference."""

from pathlib import Path
import sys
import tempfile
import unittest

import numpy as np
import rasterio
from rasterio.transform import from_origin
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "code"))
from scripts.inference import read_inputs, sliding_window_inference


def write_raster(path, data, descriptions=None, x=400000):
    with rasterio.open(path, "w", driver="GTiff", crs="EPSG:32643", width=data.shape[2],
                       height=data.shape[1], count=data.shape[0], dtype=data.dtype,
                       transform=from_origin(x, 3500000, 30, 30)) as target:
        target.write(data)
        if descriptions:
            target.descriptions = descriptions


class InputQualityTests(unittest.TestCase):
    def test_linear_sar_and_polarization_order(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "sar.tif"
            write_raster(path, np.array([[[0.001, 0]], [[0.01, 0.01]]], np.float32), ("VH", "VV"))
            config = {"normalization": {"mean": [0, 0], "std": [1, 1]}}
            values, valid, _ = read_inputs(path, "unet", config, sar_units="linear")
            np.testing.assert_allclose(values[:, 0, 0], [-20, -30], rtol=1e-6)
            self.assertEqual(valid.tolist(), [[True, False]])
            np.testing.assert_array_equal(values[:, 0, 1], 0)

    def test_optical_cloud_and_shadow_stay_unknown(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            source = root / "s2.tif"
            qa = root / "scl.tif"
            write_raster(source, np.full((6, 1, 4), 2000, np.int16), ("B2", "B3", "B4", "B8A", "B11", "B12"))
            write_raster(qa, np.array([[[4, 3, 9, 10]]], np.uint8))
            config = {"normalization": {"mean": [0] * 6, "std": [1] * 6}}
            stats = {}
            values, valid, _ = read_inputs(source, "prithvi", config, scale=10000,
                                           optical_profile="reflectance", scl_path=qa, diagnostics=stats)
            np.testing.assert_allclose(values[:, 0, 0], 0.2)
            self.assertEqual(valid.tolist(), [[True, False, False, False]])
            self.assertEqual(stats["scl_cloud_or_shadow_fraction_of_classified_pixels"], 0.75)
            write_raster(qa, np.array([[[4, 3, 9, 10]]], np.uint8), x=400001)
            with self.assertRaisesRegex(ValueError, "must match"):
                read_inputs(source, "prithvi", config, scale=10000,
                            optical_profile="reflectance", scl_path=qa)

    def test_probabilities_cover_edges_without_seams(self):
        class ConstantFlood(torch.nn.Module):
            def forward(self, image):
                logits = torch.ones_like(image[:, :1]) * 2
                return torch.cat((torch.zeros_like(logits), logits), dim=1)

        result = sliding_window_inference(ConstantFlood(), torch.ones(2, 11, 7), tile_size=4, stride=3)
        self.assertEqual(result.shape, (2, 11, 7))
        np.testing.assert_allclose(result[1], 1 / (1 + np.exp(-2)), rtol=1e-6)
        np.testing.assert_allclose(result.sum(axis=0), 1, rtol=1e-6)


if __name__ == "__main__":
    unittest.main()
