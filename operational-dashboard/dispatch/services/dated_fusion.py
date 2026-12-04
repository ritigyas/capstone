"""Load attributable probability products and fuse quality-screened valid pixels."""

from datetime import datetime
import json

import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.warp import reproject
from scipy import ndimage

from dispatch.services.geospatial import aligned


def probability_on_grid(path, grid):
    with rasterio.open(path) as source:
        if source.nodata != -1:
            raise ValueError("Probability rasters require explicit NoData=-1.")
        values = aligned(source, grid, dst_nodata=-1)
        valid = np.zeros(grid.dimensions, dtype=np.uint8)
        reproject(source.read_masks(1), valid, src_transform=source.transform, src_crs=source.crs,
                  dst_transform=grid.transform, dst_crs=grid.crs, resampling=Resampling.nearest)
        values[valid == 0] = -1
    if (values > 1).any() or np.any((values < 0) & (values != -1)) or not np.isfinite(values).all():
        raise ValueError("Probability values must be 0–1 or NoData=-1.")
    return values


def dated_fusion(directory, grid, district, reference, dem, config, profile, reference_maps):
    """Evaluate only attributable predictions near a dated reference survey."""
    manifest = directory / "manifest.json"
    if not manifest.exists():
        return np.zeros_like(reference), {"status": "No dated district probability products", "scenes": []}
    entries = json.loads(manifest.read_text(encoding="utf-8-sig"))
    votes = np.zeros(grid.dimensions, dtype=np.float32)
    support = np.zeros_like(votes)
    accepted = []
    accepted_dates = []
    dates = {datetime.fromisoformat(date): path for date, path in reference_maps.items()}
    for model, entry in entries.items():
        path = directory / entry["probability"]
        with (directory / entry["metadata"]).open(encoding="utf-8-sig") as source:
            metadata = json.load(source)
        observation = metadata["observation"]
        date = datetime.fromisoformat(observation["acquired_at"])
        if date.tzinfo is None or model not in profile["weights"] or observation["district"] != profile["district_code"]:
            raise ValueError("Incompatible district, date or sensor in probability manifest.")
        expected_sensor = {"unet_sar": "sentinel-1", "prithvi_optical": "sentinel-2"}[model]
        if observation["sensor"].lower() != expected_sensor:
            raise ValueError("Observation sensor does not match the declared model.")
        checkpoint = metadata.get("checkpoint_sha256") or ""
        warning = []
        if len(checkpoint) != 64 or any(c not in "0123456789abcdef" for c in checkpoint.lower()):
            warning.append("Checkpoint hash unavailable.")
        if model == "prithvi_optical" and metadata.get("scl_cloud_or_shadow_fraction_of_classified_pixels") is None:
            warning.append("Aligned optical cloud and shadow screening unavailable.")
        matched = min(dates, key=lambda stamp: abs((stamp - date).total_seconds()))
        if abs((matched - date).total_seconds()) > config["max_reference_hours"] * 3600 or observation["phase"] != "event":
            warning.append("No temporally comparable event reference.")

        values = probability_on_grid(path, grid)
        valid = (values >= 0) & district
        threshold = float(metadata["threshold"])
        if not 0 < threshold < 1:
            raise ValueError("Invalid checkpoint threshold.")
        predicted = valid & (values >= threshold)
        valid_share = float(valid.sum() / district.sum())
        area_share = float(predicted.sum() / district.sum())
        limits = profile["quality_thresholds"]
        if valid_share < limits["min_coverage"]:
            warning.append("Insufficient district observation coverage.")
        if area_share > limits["max_area_share"]:
            warning.append("Excessive predicted flood area.")
        with rasterio.open(dates[matched]) as source:
            grid.require_raster(source)
            nearby = source.read(1) == 1
        sample = nearby & valid
        overlap = float((predicted & sample).sum() / max(1, (predicted | sample).sum()))
        if overlap < limits["min_reference_overlap"]:
            warning.append("Low overlap with temporally comparable published flood extent.")
        weight = profile["weights"][model] if not warning else 0
        if weight:
            accepted_dates.append(date)
        accepted.append({"model": model, "acquired_at": date.isoformat(), "product_id": observation["product_id"],
                         "coverage": valid_share, "area_share": area_share, "positive_map_overlap": overlap,
                         "checkpoint": checkpoint, "effective_weight": weight, "warnings": warning})
        votes[valid] += values[valid] * weight
        support[valid] += weight
    if not reference.any() or not support.any():
        return np.zeros_like(reference), {"status": "No quality-screened district model additions", "scenes": accepted}
    distance, nearest = ndimage.distance_transform_edt(~reference, sampling=(-grid.transform.e, grid.transform.a),
                                                       return_indices=True)
    max_height = dem[tuple(nearest)] + profile["terrain_rise_limit_m"]
    local = (distance <= profile["experimental_radius_m"]) & (dem <= max_height) & (dem != -9999)
    probability = np.divide(votes, support, out=np.zeros_like(votes), where=support > 0)
    # Away from mapped flood, require combined observations from both sensors.
    simultaneous = (len(accepted_dates) > 1
                    and (max(accepted_dates) - min(accepted_dates)).total_seconds() <= config["max_reference_hours"] * 3600)
    corroboration = local | (simultaneous & (support >= config["independent_support"]))
    addition = district & ~reference & corroboration & (support > 0) & (probability >= config["wet_probability"])
    return addition, {"status": "Dated probabilities screened", "scenes": accepted, "added_pixels": int(addition.sum())}
