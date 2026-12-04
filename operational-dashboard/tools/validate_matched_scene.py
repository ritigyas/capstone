"""Align an independently observed event pair and evaluate the common footprint."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dispatch.services.geospatial import Grid, UNKNOWN, aligned, reference_metrics, require_flood_classes


def timestamp(value):
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise argparse.ArgumentTypeError("Use ISO 8601 with a UTC offset.")
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("prediction", "reference", "grid", "boundaries", "output"):
        parser.add_argument("--" + option, required=True, type=Path)
    parser.add_argument("--district", required=True)
    parser.add_argument("--prediction-time", type=timestamp)
    parser.add_argument("--reference-time", type=timestamp)
    parser.add_argument("--max-gap-hours", type=float, default=24)
    parser.add_argument("--confirmed-dry", action="store_true",
                        help="Confirm that the prediction and reference use class 0 only for observed dry pixels.")
    args = parser.parse_args()
    gap = abs((args.prediction_time - args.reference_time).total_seconds()) / 3600 if (
        args.prediction_time and args.reference_time
    ) else None
    if args.confirmed_dry and (gap is None or gap > args.max_gap_hours or args.max_gap_hours < 0):
        parser.error("A supervised score requires two known timestamps within the stated tolerance.")
    records = json.loads(args.boundaries.read_text(encoding="utf-8-sig"))["features"]
    geometry, = [row["geometry"] for row in records if row["properties"]["name"].casefold() == args.district.casefold()]
    with rasterio.open(args.grid) as source:
        grid = Grid.from_raster(source)
    inside = grid.mask(geometry)
    observations = []
    for path in (args.prediction, args.reference):
        with rasterio.open(path) as source:
            if args.confirmed_dry and source.nodata == 0:
                parser.error("A raster with NoData=0 does not define confirmed dry pixels.")
            data = aligned(source, grid, categorical=True, dst_nodata=UNKNOWN)
        require_flood_classes(data)
        data[~inside] = UNKNOWN
        observations.append(data)
    prediction, reference = observations
    result = reference_metrics(prediction, reference, grid, matched_observations=args.confirmed_dry)
    result.update(temporal_gap_hours=gap, explicitly_confirmed_dry=args.confirmed_dry)
    args.output.mkdir(parents=True, exist_ok=False)
    (args.output / "metrics.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    classes = (prediction == 1).astype(np.uint8) + 2 * (reference == 1)
    if args.confirmed_dry:
        eligible = inside & (prediction != UNKNOWN) & (reference != UNKNOWN)
        legend = "0 shared dry, 1 false positive, 2 false negative, 3 shared flood; 255 invalid"
    else:
        eligible = inside
        legend = "0 neither mapped positive, 1 prediction-only positive, 2 reference-only positive, 3 shared positive; 255 outside"
    with rasterio.open(args.output / "spatial_comparison.tif", "w", driver="GTiff",
                       width=grid.width, height=grid.height, count=1, crs=grid.crs,
                       transform=grid.transform, dtype="uint8", nodata=255, compress="deflate") as target:
        target.write(np.where(eligible, classes, 255).astype(np.uint8), 1)
        target.update_tags(codes=legend)
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
