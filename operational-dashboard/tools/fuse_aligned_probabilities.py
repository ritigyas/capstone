"""Combine same-grid, time-matched flood probabilities with coverage-aware fallback."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import sys

import numpy as np
import rasterio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from dispatch.services.geospatial import Grid


def combine(sar, optical, sar_weight, threshold):
    if sar.shape != optical.shape:
        raise ValueError("Probability grids must share the same shape.")
    if not 0 < sar_weight < 1 or not 0 < threshold < 1:
        raise ValueError("Weight and threshold must be strictly between zero and one.")
    sar_valid, opt_valid = (np.isfinite(data) & (data >= 0) for data in (sar, optical))
    if (sar[sar_valid] > 1).any() or (optical[opt_valid] > 1).any():
        raise ValueError("Flood probabilities must be in [0, 1] with negative or missing NoData.")
    both = sar_valid & opt_valid
    observed = sar_valid | opt_valid
    probability = np.where(sar_valid, sar, np.where(opt_valid, optical, -1)).astype(np.float32)
    probability[both] = sar_weight * sar[both] + (1 - sar_weight) * optical[both]
    flood = probability >= threshold
    agreement = both & (sar >= threshold) & (optical >= threshold)
    evidence = np.select([agreement, flood, observed], [3, 2, 1], default=-1).astype(np.int16)
    return probability, evidence


def scene_time(path):
    value = json.loads(path.read_text(encoding="utf-8"))["observation"]["acquired_at"]
    stamp = datetime.fromisoformat(value)
    if stamp.tzinfo is None:
        raise ValueError("Observation timestamps must include a UTC offset.")
    return stamp


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for item in ("sar", "optical", "sar-metadata", "optical-metadata", "output"):
        parser.add_argument("--" + item, type=Path, required=True)
    parser.add_argument("--sar-weight", type=float, default=0.5)
    parser.add_argument("--threshold", type=float, default=0.5)
    parser.add_argument("--max-gap-hours", type=float, default=24)
    config = parser.parse_args()
    gap = abs((scene_time(config.sar_metadata) - scene_time(config.optical_metadata)).total_seconds()) / 3600
    if gap > config.max_gap_hours or config.max_gap_hours < 0:
        parser.error("Model observations exceed the configured temporal separation.")
    with rasterio.open(config.sar) as radar, rasterio.open(config.optical) as optics:
        grid = Grid.from_raster(radar)
        grid.require_raster(optics)
        sar, optical = [dataset.read(1, masked=True).astype(np.float32).filled(-1) for dataset in (radar, optics)]
    probabilities, evidence = combine(sar, optical, config.sar_weight, config.threshold)
    config.output.mkdir(parents=True, exist_ok=False)
    for name, values in (("fused_probability", probabilities), ("sensor_evidence", evidence)):
        with rasterio.open(config.output / (name + ".tif"), "w", driver="GTiff", width=grid.width,
                           height=grid.height, count=1, crs=grid.crs, transform=grid.transform,
                           dtype=values.dtype, nodata=-1, compress="deflate") as target:
            target.write(values, 1)
            target.update_tags(acquisition_gap_hours=str(gap), sar_weight=str(config.sar_weight),
                               threshold=str(config.threshold),
                               evidence_codes="3 both sensors positive; 2 fused positive; 1 observed below threshold; -1 unknown")


if __name__ == "__main__":
    main()
