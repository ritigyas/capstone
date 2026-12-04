"""Mosaic public Copernicus GLO-30 tiles and project to UTM zone 44N."""
from pathlib import Path

import numpy as np
import rasterio
from rasterio.merge import merge
from rasterio.transform import from_origin
from rasterio.warp import reproject, transform_bounds
from rasterio.enums import Resampling


ROOT = Path(__file__).resolve().parents[1]
tiles_dir = ROOT / "data" / "dem" / "copernicus_glo30"
tiles = sorted(tiles_dir.glob("Copernicus_DSM_COG_10_N*_E*_DEM.tif"))
if len(tiles) != 4:
    raise SystemExit(f"Expected four DEM tiles, found {len(tiles)}: {tiles}")

with rasterio.open(tiles[0]) as first:
    dst_crs = rasterio.crs.CRS.from_epsg(32644)
    bounds = transform_bounds(first.crs, dst_crs, 74, 31, 76, 33, densify_pts=41)
    # Align a 30 m grid to round projected coordinates.
    left = np.floor(bounds[0] / 30) * 30
    bottom = np.floor(bounds[1] / 30) * 30
    right = np.ceil(bounds[2] / 30) * 30
    top = np.ceil(bounds[3] / 30) * 30
    width, height = int((right - left) / 30), int((top - bottom) / 30)
    transform = from_origin(left, top, 30, 30)

with rasterio.open(tiles[0]) as src0:
    profile = src0.profile.copy()
    profile.update(driver="GTiff", crs=dst_crs, transform=transform,
                   width=width, height=height, count=1, dtype="float32",
                   nodata=-9999.0, compress="deflate", tiled=True)
    out = ROOT / "data" / "dem" / "copernicus_glo30_utm44n_30m.tif"
    out.parent.mkdir(parents=True, exist_ok=True)
    # Merge by tiles in memory (the four 1-arcsecond sources cover 2x2 degrees).
    with rasterio.open(tiles[0]) as first:
        mosaic, mosaic_transform = merge([rasterio.open(p) for p in tiles], nodata=-32767)
        source = mosaic[0]
        if first.nodata is not None:
            source[source == first.nodata] = -9999
        destination = np.full((height, width), -9999, dtype=np.float32)
        reproject(source, destination,
                  src_transform=mosaic_transform, src_crs=first.crs, src_nodata=-9999,
                  dst_transform=transform, dst_crs=dst_crs, dst_nodata=-9999,
                  resampling=Resampling.bilinear)
        with rasterio.open(out, "w", **profile) as dst:
            dst.write(destination, 1)
            dst.set_band_description(1, "Copernicus DEM GLO-30 elevation (m)")
            dst.update_tags(source="Copernicus DEM GLO-30", product="DSM", target_resolution_m=30)
print(out)
print(f"grid={width}x{height} crs={dst_crs} bounds={bounds}")
