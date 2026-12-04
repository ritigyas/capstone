"""Crop the official JRC tile to the Punjab depth grids without resampling."""

import argparse
import math
from pathlib import Path
from zipfile import ZipFile

import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import from_bounds, Window

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="Official 2025 GHS-POP Mollweide 100 m R6_C25 ZIP")
    args = parser.parse_args()
    with ZipFile(args.archive) as archive:
        member, = [name for name in archive.namelist() if name.endswith(".tif")]
    output = ROOT / "data/population/ghsl_2025_punjab_100m.tif"
    with rasterio.open(f"zip://{args.archive.resolve().as_posix()}!{member}") as source:
        limits = []
        for raster in (ROOT / "outputs/depth_estimates").glob("*_depth.tif"):
            with rasterio.open(raster) as depth:
                limits.append(transform_bounds(depth.crs, source.crs, *depth.bounds))
        left, bottom = (min(b[i] for b in limits) for i in (0, 1))
        right, top = (max(b[i] for b in limits) for i in (2, 3))
        bounds = from_bounds(left, bottom, right, top, source.transform)
        x = math.floor(bounds.col_off) - 1
        y = math.floor(bounds.row_off) - 1
        window = Window(x, y, math.ceil(bounds.col_off + bounds.width) - x + 1,
                        math.ceil(bounds.row_off + bounds.height) - y + 1)
        if x < 0 or y < 0 or x + window.width > source.width or y + window.height > source.height:
            raise ValueError("GHSL tile does not cover the Punjab depth grids")
        profile = source.profile.copy()
        profile.update(width=int(window.width), height=int(window.height),
                       transform=source.window_transform(window), compress="deflate")
        output.parent.mkdir(parents=True, exist_ok=True)
        with rasterio.open(output, "w", **profile) as target:
            target.write(source.read(1, window=window), 1)
            target.update_tags(dataset="JRC GHS-POP R2023A 2025 projection, 100 m Mollweide", tile=member)
    print(output)


if __name__ == "__main__":
    main()
