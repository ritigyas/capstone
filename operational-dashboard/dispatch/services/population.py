"""Estimate flood exposure using the native equal-area GHSL population grid."""

import numpy as np
import rasterio
from pyproj import Transformer
from rasterio.warp import transform_bounds
from rasterio.windows import Window, from_bounds

GHSL_SOURCE = "https://human-settlement.emergency.copernicus.eu/ghs_pop2023.php"
SCREEN_DEPTH_M = 0.30
SAMPLES_PER_SIDE = 10


def estimate_exposure(path, labels, wet, depth, transform, crs, nlabels):
    """Allocate residents by flooded fraction of each 100 m cell, sampled at 10 m."""
    totals = np.zeros(nlabels + 1)
    screened = np.zeros(nlabels + 1)
    height, width = depth.shape
    wet_rows, wet_cols = np.nonzero(wet)
    if not wet_rows.size:
        return totals, screened

    with rasterio.open(path) as grid:
        if grid.crs is None or grid.crs.to_string() != "ESRI:54009" or not np.allclose(grid.res, (100, 100)):
            raise ValueError("Use the native 100 m Mollweide GHS-POP GeoTIFF")
        flood_window = Window(
            wet_cols.min(), wet_rows.min(), np.ptp(wet_cols) + 1, np.ptp(wet_rows) + 1,
        )
        bounds = transform_bounds(crs, grid.crs, *rasterio.windows.bounds(flood_window, transform))
        pixels = from_bounds(*bounds, transform=grid.transform)
        col0, row0 = int(np.floor(pixels.col_off)), int(np.floor(pixels.row_off))
        col1 = int(np.ceil(pixels.col_off + pixels.width))
        row1 = int(np.ceil(pixels.row_off + pixels.height))
        if col0 < 0 or row0 < 0 or col1 > grid.width or row1 > grid.height:
            raise ValueError("The supplied GHS-POP raster does not cover the flood footprint")

        to_flood = Transformer.from_crs(grid.crs, crs, always_xy=True)
        inverse = ~transform
        offset = (np.arange(SAMPLES_PER_SIDE) + 0.5) / SAMPLES_PER_SIDE
        dx, dy = [axis.ravel() for axis in np.meshgrid(offset, offset)]
        for row in range(row0, row1, 24):
            window = Window(col0, row, col1 - col0, min(24, row1 - row))
            population = grid.read(1, window=window, masked=True).astype(float).filled(np.nan)
            yy, xx = np.nonzero(population)
            values = population[yy, xx]
            xs, ys = grid.transform * ((col0 + xx[:, None] + dx).ravel(), (row + yy[:, None] + dy).ravel())
            x, y = to_flood.transform(xs, ys)
            cols, rows = (np.floor(axis).astype(np.int32) for axis in inverse * (x, y))
            inside = (cols >= 0) & (cols < width) & (rows >= 0) & (rows < height)
            indices = np.flatnonzero(inside)
            indices = indices[wet[rows[indices], cols[indices]]]
            sampled_rows, sampled_cols = rows[indices], cols[indices]
            cell_people = values[indices // dx.size]
            if np.any(~np.isfinite(cell_people) | (cell_people < 0)):
                raise ValueError("The supplied GHS-POP raster has missing cells on the flood footprint")
            label = labels[sampled_rows, sampled_cols]
            weights = cell_people / dx.size
            totals += np.bincount(label, weights=weights, minlength=nlabels + 1)
            deep = depth[sampled_rows, sampled_cols] >= SCREEN_DEPTH_M
            screened += np.bincount(label[deep], weights=weights[deep], minlength=nlabels + 1)

    return totals, screened
