"""Evaluate rerun probability rasters on a labeled chip with declared split provenance."""

import argparse
import json
from pathlib import Path

import numpy as np
import rasterio


def evaluate(probability, label, threshold):
    with rasterio.open(probability) as raster, rasterio.open(label) as truth:
        if ((raster.crs, raster.shape) != (truth.crs, truth.shape)
                or not raster.transform.almost_equals(truth.transform, precision=1e-10)):
            raise ValueError("Probability and label grids must match.")
        values = raster.read(1, masked=True)
        labels = truth.read(1, masked=True)
    valid = ~np.ma.getmaskarray(values) & ~np.ma.getmaskarray(labels) & np.isin(labels.data, [0, 1])
    positive = labels.data[valid] == 1
    predicted = values.data[valid] >= threshold
    true = int((positive & predicted).sum())
    false = int((~positive & predicted).sum())
    missed = int((positive & ~predicted).sum())
    return {"threshold": threshold, "valid_pixels": int(valid.sum()), "true_positive": true,
            "false_positive": false, "false_negative": missed,
            "flood_iou": true / (true + false + missed) if true + false + missed else None}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("label", type=Path)
    parser.add_argument("outputs", type=Path)
    parser.add_argument("--split", choices=("train", "validation", "test"), required=True)
    args = parser.parse_args()
    chip = args.label.stem.removesuffix("_LabelHand")
    result = {"chip": chip, "split": args.split, "use": "Single-scene execution and threshold diagnostic", "models": {}}
    for model in ("unet", "prithvi"):
        directory = args.outputs / model
        with (directory / f"{chip}_inference.json").open(encoding="utf-8") as source:
            meta = json.load(source)
        probability = directory / f"{chip}_flood_prob.tif"
        result["models"][model] = [evaluate(probability, args.label, threshold)
                                   for threshold in sorted({0.5, meta["threshold"]})]
    text = json.dumps(result, indent=2)
    (args.outputs / "split_diagnostic.json").write_text(text + "\n", encoding="utf-8")
    print(text)


if __name__ == "__main__":
    main()
