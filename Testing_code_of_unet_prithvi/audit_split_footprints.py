"""Check official splits for duplicate IDs and overlapping 224 px crop footprints."""

import argparse
import csv
import itertools
import json
from pathlib import Path

import rasterio
from rasterio.warp import transform_bounds
from rasterio.windows import Window, bounds

ROOT = Path(__file__).resolve().parents[1]


def read_split(name):
    path = ROOT / "data/splits" / f"flood_{name}_data.csv"
    with path.open(newline="", encoding="utf-8-sig") as stream:
        rows = csv.DictReader(stream)
        id_column = "id" if "id" in rows.fieldnames else rows.fieldnames[0]
        identifiers = [row[id_column] for row in rows]
    footprints = {}
    for chip in identifiers:
        with rasterio.open(ROOT / "data/labels" / f"{chip}_LabelHand.tif") as source:
            window = Window((source.width - 224) // 2, (source.height - 224) // 2, 224, 224)
            footprints[chip] = transform_bounds(source.crs, "EPSG:4326", *bounds(window, source.transform))
    return footprints, len(identifiers)


def positive_overlap(first, second):
    return min(first[2], second[2]) > max(first[0], second[0]) and min(
        first[3], second[3]
    ) > max(first[1], second[1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    options = parser.parse_args()
    splits = {name: read_split(name) for name in ("train", "valid", "test")}
    results = {}
    for first, second in itertools.combinations(splits, 2):
        left, _ = splits[first]
        right, _ = splits[second]
        pairs = [[a, b] for a, coverage in left.items() for b, other in right.items()
                 if positive_overlap(coverage, other)]
        results[f"{first}_{second}"] = {"duplicate_ids": sorted(left.keys() & right.keys()),
                                       "overlapping_crop_box_pairs": pairs}
    options.output.parent.mkdir(parents=True, exist_ok=True)
    options.output.write_text(json.dumps({
        "crop_px": 224, "spatial_support": "transformed crop bounding boxes; event or source-scene independence not established",
        "split_sizes": {name: count for name, (_, count) in splits.items()}, "comparisons": results,
    }, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
