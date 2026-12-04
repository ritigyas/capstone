"""Shared projected grid, categorical alignment, and reference evaluation."""

from dataclasses import dataclass

import numpy as np
from affine import Affine
from rasterio.crs import CRS
from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.transform import array_bounds
from rasterio.warp import reproject, transform_bounds, transform_geom
import rasterio

UNKNOWN = -1


@dataclass(frozen=True)
class Grid:
    crs: CRS
    transform: Affine
    width: int
    height: int

    def __post_init__(self):
        t = self.transform
        if self.crs is None or not self.crs.is_projected or self.crs.linear_units.lower() not in {"metre", "meter"}:
            raise ValueError("The analysis grid must use a projected CRS with metre units.")
        if not np.isfinite(tuple(t)[:6]).all() or t.a <= 0 or t.e >= 0 or t.b or t.d:
            raise ValueError("The analysis grid must be north-up and unrotated.")
        if self.width < 1 or self.height < 1:
            raise ValueError("The analysis grid must contain at least one pixel.")

    @property
    def dimensions(self):
        return self.height, self.width

    @property
    def bounds(self):
        return array_bounds(self.height, self.width, self.transform)

    @property
    def cell_area_km2(self):
        return abs(self.transform.determinant) / 1_000_000

    @classmethod
    def from_raster(cls, source):
        return cls(source.crs, source.transform, source.width, source.height)

    @classmethod
    def around(cls, bounds, crs, lattice):
        """Snap outward to the given affine lattice, retaining its true origin."""
        t = lattice
        left, bottom, right, top = bounds
        col0, row0 = np.floor((~t) * (left, top)).astype(int)
        col1, row1 = np.ceil((~t) * (right, bottom)).astype(int)
        return cls(CRS.from_user_input(crs), t * Affine.translation(col0, row0), int(col1 - col0), int(row1 - row0))

    def mask(self, geometry, geometry_crs="EPSG:4326"):
        projected = transform_geom(geometry_crs, self.crs, geometry)
        return geometry_mask([projected], self.dimensions, self.transform, invert=True)

    def require(self, *arrays):
        if any(array.shape != self.dimensions for array in arrays):
            raise ValueError("All inputs must match the analysis grid dimensions.")

    def require_raster(self, source):
        if self != Grid.from_raster(source):
            raise ValueError("Raster CRS, transform or dimensions do not match the analysis grid.")


def aligned(source, grid, *, categorical=False, zero_is_dry=False, dst_nodata=-9999):
    if source.crs is None:
        raise ValueError(f"Source raster has no CRS: {source.name}")
    destination_bounds = transform_bounds(source.crs, grid.crs, *source.bounds, densify_pts=21)
    left, bottom, right, top = grid.bounds
    if (destination_bounds[0] >= right or destination_bounds[2] <= left
            or destination_bounds[1] >= top or destination_bounds[3] <= bottom):
        raise ValueError(f"Source raster does not overlap the analysis grid: {source.name}")
    if categorical and zero_is_dry and source.nodata == 0:
        # Read raw values because GDAL's band handle carries the source NoData tag.
        data = source.read(1)
        require_flood_classes(data)
        data = data.astype(np.int16)
        src_nodata = 32767
    else:
        data = rasterio.band(source, 1)
        src_nodata = source.nodata
    destination = np.full(grid.dimensions, dst_nodata, dtype=np.int16 if categorical else np.float32)
    reproject(data, destination, src_transform=source.transform, src_crs=source.crs,
              dst_transform=grid.transform, dst_crs=grid.crs,
              src_nodata=src_nodata, dst_nodata=dst_nodata,
              resampling=Resampling.nearest if categorical else Resampling.bilinear)
    return destination


def require_flood_classes(data):
    if not np.isin(data, [UNKNOWN, 0, 1]).all():
        raise ValueError("A flood raster must encode unknown=-1, dry=0, flood=1.")


def reference_metrics(prediction, reference, grid, *, matched_observations=False):
    """Summarize positive-map overlap. Score only declared common observations."""
    grid.require(prediction, reference)
    require_flood_classes(prediction)
    require_flood_classes(reference)
    pred, truth = prediction == 1, reference == 1
    area = grid.cell_area_km2
    intersection = np.count_nonzero(pred & truth)
    union = np.count_nonzero(pred | truth)
    common = (prediction != UNKNOWN) & (reference != UNKNOWN)
    div = lambda n, d: float(n / d) if d else None
    result = {
        "prediction_km2": float(pred.sum() * area),
        "reference_km2": float(truth.sum() * area),
        "intersection_km2": float(intersection * area),
        "union_km2": float(union * area),
        "reference_water_recovered": div(intersection, truth.sum()),
        "positive_footprint_iou": div(intersection, union),
        "common_valid_km2": float(common.sum() * area) if matched_observations else None,
        "confusion": None,
    }
    if matched_observations and common.any():
        tp = int(np.count_nonzero(common & pred & truth))
        fp = int(np.count_nonzero(common & pred & ~truth))
        fn = int(np.count_nonzero(common & ~pred & truth))
        tn = int(common.sum()) - tp - fp - fn
        result["confusion"] = {"tp": tp, "fp": fp, "fn": fn, "tn": tn,
                               "iou": div(tp, tp + fp + fn), "precision": div(tp, tp + fp),
                               "recall": div(tp, tp + fn), "f1": div(2 * tp, 2 * tp + fp + fn)}
    return result
