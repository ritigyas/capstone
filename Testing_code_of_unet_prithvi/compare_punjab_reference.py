"""Compare a Punjab flood prediction to an independently mapped reference.

The prediction and reference must be *georeferenced* single-band rasters.  The
script reprojects the prediction onto the reference grid with nearest-neighbour
sampling, then creates a validation panel and reports pixel-based metrics.

Example
-------
python Testing_code_of_unet_prithvi/compare_punjab_reference.py `
  --prediction data/punjab/amritsar_prediction.tif `
  --reference data/punjab/nrsc_20250831_amritsar_flood.tif `
  --district Amritsar --event-date 2025-08-31

Do not use the PNG masks in ``f/`` as inputs: they do not contain a CRS,
transform, or geographic extent, and therefore cannot be spatially validated.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject


ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT = ROOT / "outputs" / "punjab_reference_comparison"


def binary_mask(values: np.ndarray, threshold: float, nodata: float | None) -> tuple[np.ndarray, np.ndarray]:
    """Return a binary mask and a valid-data mask.

    Reference files should use 1 for flood and 0 for non-flood.  Any declared
    nodata values are excluded from the score, rather than counted as dry land.
    """
    valid = np.isfinite(values)
    if nodata is not None:
        valid &= values != nodata
    return values >= threshold, valid


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--prediction", type=Path, required=True, help="Georeferenced prediction GeoTIFF; flood is >= --prediction-threshold.")
    parser.add_argument("--reference", type=Path, required=True, help="Georeferenced independent reference GeoTIFF; flood is >= --reference-threshold.")
    parser.add_argument("--district", required=True)
    parser.add_argument("--event-date", required=True, help="ISO date of the reference observation, e.g. 2025-08-31.")
    parser.add_argument("--reference-name", default="NRSC/ISRO external inundation reference")
    parser.add_argument("--prediction-threshold", type=float, default=0.5)
    parser.add_argument("--reference-threshold", type=float, default=0.5)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    if args.prediction.suffix.lower() not in {".tif", ".tiff"} or args.reference.suffix.lower() not in {".tif", ".tiff"}:
        raise ValueError("Both inputs must be GeoTIFFs. Export/register the maps first; plain PNGs cannot be aligned reliably.")
    missing = [str(path) for path in (args.prediction, args.reference) if not path.is_file()]
    if missing:
        raise FileNotFoundError(
            "Comparison was not run because these input file(s) do not exist:\n  - "
            + "\n  - ".join(missing)
            + "\n\nThese are required inputs, not files created by this script. "
              "Create/export a georeferenced model-prediction GeoTIFF and obtain or "
              "create a georeferenced reference-label GeoTIFF before rerunning."
        )

    with rasterio.open(args.reference) as ref_src, rasterio.open(args.prediction) as pred_src:
        if ref_src.crs is None or pred_src.crs is None:
            raise ValueError("Both inputs need a CRS. A visual PNG has no reliable spatial registration.")
        reference_raw = ref_src.read(1)
        prediction_on_reference_grid = np.full((ref_src.height, ref_src.width), np.nan, dtype=np.float32)
        reproject(
            source=rasterio.band(pred_src, 1),
            destination=prediction_on_reference_grid,
            src_transform=pred_src.transform,
            src_crs=pred_src.crs,
            src_nodata=pred_src.nodata,
            dst_transform=ref_src.transform,
            dst_crs=ref_src.crs,
            dst_nodata=np.nan,
            resampling=Resampling.nearest,
        )
        reference, reference_valid = binary_mask(reference_raw, args.reference_threshold, ref_src.nodata)
        prediction, prediction_valid = binary_mask(prediction_on_reference_grid, args.prediction_threshold, np.nan)
        profile = ref_src.profile.copy()

    valid = reference_valid & prediction_valid
    if not valid.any():
        raise ValueError("The two rasters do not overlap on a valid geographic grid.")

    truth, pred = reference[valid], prediction[valid]
    tp = int(np.count_nonzero(pred & truth))
    fp = int(np.count_nonzero(pred & ~truth))
    fn = int(np.count_nonzero(~pred & truth))
    tn = int(np.count_nonzero(~pred & ~truth))
    iou = tp / (tp + fp + fn) if tp + fp + fn else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0

    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = f"{args.district.lower().replace(' ', '_')}_{args.event_date.replace('-', '')}"
    metrics = {
        "district": args.district,
        "event_date": args.event_date,
        "reference": args.reference_name,
        "prediction_file": str(args.prediction),
        "reference_file": str(args.reference),
        "comparison_crs": str(profile["crs"]),
        "valid_pixels": int(valid.sum()), "TP": tp, "FP": fp, "FN": fn, "TN": tn,
        "flood_iou": round(iou, 4), "flood_f1": round(f1, 4),
        "flood_precision": round(precision, 4), "flood_recall": round(recall, 4),
        "note": "External-reference comparison. It is not field-survey ground truth unless the reference dataset is field validated.",
    }
    (args.output_dir / f"{stem}_metrics.json").write_text(json.dumps(metrics, indent=2))

    # Four mutually exclusive agreement classes make omissions and commission
    # errors visible: TN black, TP cyan, FP magenta, FN yellow.
    agreement = np.zeros((*reference.shape, 3), dtype=np.uint8)
    agreement[(prediction & reference) & valid] = (0, 220, 220)
    agreement[(prediction & ~reference) & valid] = (220, 30, 140)
    agreement[(~prediction & reference) & valid] = (255, 220, 0)
    profile.update(dtype="uint8", count=3, nodata=None)
    with rasterio.open(args.output_dir / f"{stem}_agreement.tif", "w", **profile) as dst:
        dst.write(np.moveaxis(agreement, -1, 0))

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    axes[0].imshow(reference, cmap="Blues", vmin=0, vmax=1)
    axes[0].set_title(f"{args.reference_name}\n{args.event_date}")
    axes[1].imshow(prediction, cmap="Blues", vmin=0, vmax=1)
    axes[1].set_title("Model prediction\n(reprojected to reference grid)")
    axes[2].imshow(agreement)
    axes[2].set_title("Agreement: cyan=TP, magenta=FP, yellow=FN")
    for axis in axes:
        axis.axis("off")
    fig.suptitle(f"{args.district}: external flood-reference comparison | IoU {iou:.1%} | F1 {f1:.1%}", fontweight="bold")
    fig.text(0.5, 0.02, "Score applies only to the overlapping valid pixels and date. The NRSC rapid map is an external satellite reference, not field-verified ground truth.", ha="center", fontsize=8.5)
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    fig.savefig(args.output_dir / f"{stem}_comparison.png", dpi=190, bbox_inches="tight")
    print(json.dumps(metrics, indent=2))


if __name__ == "__main__":
    main()
