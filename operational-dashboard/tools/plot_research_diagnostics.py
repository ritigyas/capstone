"""Render reproducible flood overlays and threshold plots for a research release."""

import argparse
import csv
import json
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.colors import BoundaryNorm, ListedColormap
from matplotlib.patches import Patch
import numpy as np
import rasterio
from rasterio.plot import plotting_extent


METHODS = {
    "unet_sar": "U-Net",
    "prithvi_optical": "Prithvi",
    "union": "Union of model masks",
    "intersection": "Intersection of model masks",
    "earlier_nrsc": "Earlier NRSC observations",
    "earlier_nrsc_assisted": "Earlier NRSC + nearby model predictions",
}


def plot_spatial(directory, check_date, image_context=None):
    palette = ListedColormap(["#00000000", "#e68735", "#2475a6", "#259467"])
    palette.set_bad("#ffffff")
    norm = BoundaryNorm([-0.5, 0.5, 1.5, 2.5, 3.5], 4)
    figure, axes = plt.subplots(2, 3, figsize=(15, 10), constrained_layout=True)
    with rasterio.open(directory / "dem_aligned.tif") as dem:
        background = dem.read(1, masked=True)
        extent = plotting_extent(dem)
        grid = dem.crs, dem.transform, dem.shape
    background_name = "Copernicus DSM context"
    if image_context:
        with rasterio.open(image_context) as image:
            if (image.crs, image.transform, image.shape) != grid:
                raise ValueError("Sentinel context must be aligned to the study grid.")
            background = image.read(1, masked=True)
        background_name = "Provided Sentinel image context"
    for axis, (method, title) in zip(axes.ravel(), METHODS.items()):
        with rasterio.open(directory / f"{method}_vs_nrsc.tif") as src:
            classes = src.read(1, masked=True)
            if (src.crs, src.transform, src.shape) != grid:
                raise ValueError(f"Overlay grid mismatch for {src.name}")
        axis.imshow(background, cmap="Greys", extent=extent, interpolation="nearest", alpha=0.46)
        axis.contour((~np.ma.getmaskarray(classes)).astype(int), levels=[0.5], colors="#51616b",
                     linewidths=0.4, extent=extent)
        axis.imshow(classes, cmap=palette, norm=norm, extent=extent, interpolation="nearest")
        axis.set_title(title)
        axis.set_axis_off()
    figure.suptitle(f"{directory.name} | Published NRSC footprint, {check_date}")
    figure.legend(handles=[
        Patch(color="#e68735", label="Candidate only, dry status unknown"),
        Patch(color="#2475a6", label="Reference only"),
        Patch(color="#259467", label="Shared positive water"),
        Patch(color="#9b9b9b", label=background_name),
    ], loc="outside lower center", ncol=2)
    figure.savefig(directory / "nrsc_comparison.png", dpi=165)
    plt.close(figure)


def plot_thresholds(directory):
    figure, (curve, pr) = plt.subplots(1, 2, figsize=(10, 4.5), constrained_layout=True)
    for model, filename in [("U-Net", "unet"), ("Prithvi", "prithvi")]:
        with (directory / f"{filename}_validation_curve.csv").open(newline="", encoding="utf-8") as source:
            rows = list(csv.DictReader(source))
        field = lambda name: [float(row[name]) for row in rows]
        line, = curve.plot(field("threshold"), field("iou"), marker="o", markersize=3, label=model)
        pr.plot(field("recall"), field("precision"), marker="o", markersize=3, label=model, color=line.get_color())
    curve.set(xlabel="Flood probability threshold", ylabel="Flood IoU", title="Threshold sensitivity")
    pr.set(xlabel="Flood recall", ylabel="Flood precision", title="Precision–recall by threshold")
    for axis in (curve, pr):
        axis.grid(alpha=0.2)
        axis.legend()
    figure.suptitle("Sen1Floods11 validation split, 89 chips")
    figure.savefig(directory / "validation_thresholds.png", dpi=180)
    plt.close(figure)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--release", type=Path, required=True)
    parser.add_argument("--benchmark", type=Path)
    parser.add_argument("--context", action="append", default=[], metavar="DISTRICT_CODE=GEOTIFF")
    args = parser.parse_args()
    summary = json.loads((args.release / "summary.json").read_text(encoding="utf-8"))
    contexts = dict(value.split("=", 1) for value in args.context)
    for name, district in summary.items():
        plot_spatial(args.release / name, district["reference_check_date"], contexts.get(name))
    if args.benchmark:
        plot_thresholds(args.benchmark)


if __name__ == "__main__":
    main()
