"""FwDET-style flood depth estimation from a binary flood mask and a DEM.

Water surface elevation is transferred from the nearest dry pixel immediately
outside the predicted wet area, using SciPy's Euclidean distance transform.
This follows the report's stated method; it is an estimate, not a hydraulic
inundation simulation.
"""

from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import rasterio
from rasterio.warp import transform_bounds
from scipy import ndimage

from dispatch.services.geospatial import Grid, aligned, require_flood_classes

SEVERITY_BANDS = {
    "low_m_lt_0_3": [0.0, 0.3],
    "moderate_m_0_3_to_1": [0.3, 1.0],
    "high_m_1_to_2": [1.0, 2.0],
    "critical_m_gt_2": [2.0, None],
}
NODATA = -9999.0


def estimate_depth(mask_path, dem_path, output_path, *, assume_zero_is_dry=False,
                   boundary_path=None, district_name=None, valid_mask_path=None):
    """Estimate depth on the DEM grid and write depth/severity rasters + JSON.

    Signed NoData remains unknown. Legacy ambiguous zero requires an explicit
    assumption or a separate observation mask.
    """
    mask_path, dem_path, output_path = map(Path, (mask_path, dem_path, output_path))
    output_path.parent.mkdir(parents=True, exist_ok=True)
    boundary_geom = None
    if boundary_path:
        if not district_name:
            raise ValueError("district_name is required when a district boundary file is provided")
        boundary_data = json.loads(Path(boundary_path).read_text(encoding="utf-8"))
        matches = [f for f in boundary_data.get("features", [])
                   if f.get("properties", {}).get("name", "").casefold() == district_name.casefold()]
        if len(matches) != 1:
            raise ValueError(f"Expected one boundary for {district_name}, found {len(matches)}")
        boundary_geom = matches[0]["geometry"]

    with rasterio.open(mask_path) as mask_src, rasterio.open(dem_path) as dem_src:
        if mask_src.crs is None:
            raise ValueError("The prediction mask needs a CRS")
        native_dem = Grid.from_raster(dem_src)
        bounds = transform_bounds(mask_src.crs, native_dem.crs, *mask_src.bounds, densify_pts=21)
        grid = Grid.around(bounds, native_dem.crs, native_dem.transform)
        dem = aligned(dem_src, grid, dst_nodata=NODATA)
        mask = aligned(mask_src, grid, categorical=True, dst_nodata=-1,
                       zero_is_dry=assume_zero_is_dry or bool(valid_mask_path))
        require_flood_classes(mask)
        if valid_mask_path:
            with rasterio.open(valid_mask_path) as valid_src:
                observed = aligned(valid_src, grid, categorical=True, dst_nodata=-1)
                require_flood_classes(observed)
            mask[observed != 1] = -1

    height, width = grid.dimensions
    transform, dem_crs = grid.transform, grid.crs
    pixel_x, pixel_y = transform.a, -transform.e
    district_grid = grid.mask(boundary_geom) if boundary_geom else np.ones(grid.dimensions, dtype=bool)
    valid = np.isfinite(dem) & (dem != NODATA) & district_grid & (mask != -1)
    flooded = (mask == 1) & valid
    if not flooded.any():
        raise ValueError("No predicted flooded pixels overlap valid DEM terrain")
    dry = (mask == 0) & valid
    boundary_seeds = dry & ndimage.binary_dilation(flooded, structure=np.ones((3, 3), dtype=bool))
    if not boundary_seeds.any():
        raise ValueError("No observed dry shoreline: supply a validity mask or explicitly accept the legacy zero-as-dry assumption")
    seed_distance, nearest = ndimage.distance_transform_edt(
        ~boundary_seeds, sampling=(pixel_y, pixel_x), return_indices=True)
    differences = dem[nearest[0, flooded], nearest[1, flooded]] - dem[flooded]
    depth = np.full(grid.dimensions, NODATA, dtype=np.float32)
    depth[flooded] = np.maximum(differences, 0)

    # 0=non-flood, 1=Low, 2=Moderate, 3=High, 4=Critical, 255=NoData.
    severity = np.full((height, width), 255, dtype=np.uint8)
    severity[valid] = 0
    severity[flooded & (depth < 0.3)] = 1
    severity[flooded & (depth >= 0.3) & (depth < 1.0)] = 2
    severity[flooded & (depth >= 1.0) & (depth <= 2.0)] = 3
    severity[flooded & (depth > 2.0)] = 4

    profile = {
        "driver": "GTiff", "height": height, "width": width, "count": 1,
        "crs": dem_crs, "transform": transform, "compress": "deflate", "tiled": True,
    }
    with rasterio.open(output_path, "w", **profile, dtype="float32", nodata=NODATA) as dst:
        dst.write(depth, 1)
        dst.set_band_description(1, "Estimated flood depth (m)")
        dst.update_tags(method="FwDET-style nearest dry-boundary WSE", units="m")
    severity_path = output_path.with_name(output_path.stem + "_severity.tif")
    with rasterio.open(severity_path, "w", **profile, dtype="uint8", nodata=255) as dst:
        dst.write(severity, 1)
        dst.set_band_description(1, "Depth severity: 1 Low, 2 Moderate, 3 High, 4 Critical")

    support_path = output_path.with_name(output_path.stem + "_support_distance.tif")
    support = np.full(grid.dimensions, NODATA, dtype=np.float32)
    support[flooded] = seed_distance[flooded]
    with rasterio.open(support_path, "w", **profile, dtype="float32", nodata=NODATA) as dst:
        dst.write(support, 1)
        dst.update_tags(units="m", interpretation="distance to nearest dry shoreline seed; not depth error")

    depth_values = depth[flooded]
    counts = {name: int(np.count_nonzero(severity == code)) for code, name in enumerate(SEVERITY_BANDS, 1)}
    pixel_area_m2 = grid.cell_area_km2 * 1_000_000
    metadata = {
        "method": "FwDET-style local WSE by SciPy Euclidean distance transform",
        "equation": "D(p)=max(0,WSE(p)-Z(p))",
        "wse": "nearest dry pixel immediately outside predicted flood extent",
        "source_mask": str(mask_path), "source_dem": str(dem_path),
        "district": district_name,
        "source_boundary": str(boundary_path) if boundary_path else None,
        "dem_crs": str(dem_crs), "pixel_size_m": [pixel_x, pixel_y],
        "validity_assumption": (
            f"Separate valid-data mask: {valid_mask_path}" if valid_mask_path else
            "Legacy zero treated as dry inside the source raster." if assume_zero_is_dry else
            "Raster NoData stays unknown. Only explicit dry class 0 seeds depth."
        ),
        "source_valid_mask": str(valid_mask_path) if valid_mask_path else None,
        "flooded_pixels": int(flooded.sum()),
        "observed_dry_pixels": int(dry.sum()),
        "negative_depth_pixels_clipped": int(np.count_nonzero(differences < 0)),
        "zero_depth_pixels": int(np.count_nonzero(differences <= 0)),
        "shoreline_support_p95_m": float(np.percentile(seed_distance[flooded], 95)),
        "shoreline_support_raster": str(support_path),
        "independently_validated": False,
        "predicted_flood_area_km2": round(float(flooded.sum() * pixel_area_m2 / 1_000_000), 4),
        "depth_m": {
            "min": float(depth_values.min()), "mean": float(depth_values.mean()),
            "median": float(np.median(depth_values)), "max": float(depth_values.max()),
            "p90": float(np.percentile(depth_values, 90)),
            "p95": float(np.percentile(depth_values, 95)),
            "p99": float(np.percentile(depth_values, 99)),
        },
        "severity_bands_m": SEVERITY_BANDS,
        "severity_pixel_counts": counts,
        "depth_raster": str(output_path), "severity_raster": str(severity_path),
    }
    metadata_path = output_path.with_suffix(".json")
    metadata_path.write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    return metadata
