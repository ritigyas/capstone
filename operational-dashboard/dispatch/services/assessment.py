"""Quality gates and reference-only assessment storage."""

import csv
from functools import lru_cache
import gzip
import hashlib
import json
from pathlib import Path

import numpy as np
from django.conf import settings
from scipy import ndimage

MODELS = ("unet_sar", "prithvi_optical")
LABELS = {"unet_sar": "U-Net", "prithvi_optical": "Prithvi"}


def read_config(name):
    return json.loads((settings.BASE_DIR / "config" / name).read_text(encoding="utf-8-sig"))


def bulletin_rows(code, config):
    with (settings.BASE_DIR / config["bulletin_csv"]).open(encoding="utf-8-sig", newline="") as stream:
        return {row["metric"]: row for row in csv.DictReader(stream)
                if row["district_code"] == code and row["as_of"] == config["bulletin_date"]}


def reported_impact(code):
    row = bulletin_rows(code, read_config("district_reference_profiles.json")).get("People affected")
    if row is None:
        return None
    return {"people": int(row["value"]), "as_of": row["as_of"], "source": row["url"]}


def profile_for(code, config, registry):
    district = config["districts"][code]
    source = bulletin_rows(code, config)
    return {
        **district, "district_code": code, "bulletin_date": config["bulletin_date"],
        "reported_affected": int(source["People affected"]["value"]),
        "reported_affected_cropland_ha": int(source["Affected cropland"]["value"]),
        "bulletin_url": source["People affected"]["url"],
        "observation_times": sorted(row["acquired_at"] for row in registry if row["kind"] == "reference_positive_map"),
        "population": config["population"], "relief": config["relief"], "quality_thresholds": config["quality"],
    }


def quality_checks(summary, profile):
    limits = profile["quality_thresholds"]
    spatial = summary["positive_footprint_agreement"]
    union = spatial["union"]["prediction_km2"]
    agreement = spatial["intersection"]["prediction_km2"] / union if union else None
    reliability = {}
    for model in MODELS:
        extent = summary["legacy_raster_extent"][model]
        depth = summary["depth_proxies"][model]
        pop = summary["exposure_people"]
        facts = {
            "area_share": spatial[model]["prediction_km2"] / profile["area_km2"],
            "population_share": pop[model] / pop["district_total"] if pop["district_total"] else None,
            "intermodel_iou": agreement,
            "reference_overlap": spatial[model]["positive_footprint_iou"],
            "zero_depth_share": depth["zero_depth_pixels"] / depth["flooded_pixels"] if depth["flooded_pixels"] else None,
            "raster_extent_share": extent["district_raster_extent_share"],
            "observed_coverage_share": extent.get("comparable_observation_coverage"),
            "invalid_overlap_share": extent.get("invalid_overlap_share"),
        }
        checks = (
            ("area_share", "max_area_share", "Large flood footprint"),
            ("population_share", "max_population_share", "High modeled residential exposure"),
            ("invalid_overlap_share", "max_invalid_overlap", "Excess overlap with invalid observations"),
            ("intermodel_iou", "min_intermodel_iou", "Low agreement between model maps"),
            ("reference_overlap", "min_reference_overlap", "Low overlap with the published flood map"),
            ("zero_depth_share", "max_zero_depth_share", "Many modeled flood pixels have zero estimated depth"),
            ("raster_extent_share", "min_coverage", "Raster bounds cover too little of the district"),
            ("observed_coverage_share", "min_coverage", "Insufficient observed imagery coverage"),
        )
        warnings = [
            message for key, limit, message in checks
            if facts[key] is not None and (facts[key] > limits[limit] if limit.startswith("max") else facts[key] < limits[limit])
        ]
        if not extent.get("acquired_at"):
            warnings.append("Acquisition date unavailable")
        if facts["observed_coverage_share"] is None or facts["invalid_overlap_share"] is None:
            warnings.append("Valid observation coverage and invalid-pixel overlap unavailable")
        reliability[model] = {
            "name": LABELS[model], "eligible_for_operational_fusion": not warnings,
            "warnings": warnings, "measurements": facts,
            "configured_weight": profile["weights"][model],
            "effective_weight": profile["weights"][model] if not warnings else 0,
        }
    return reliability


def spatial_additions(reference, predictions, dem, weights, radius, rise_limit, minimum, sampling):
    """Restrict a weighted candidate to nearby terrain. Missing votes supply no evidence."""
    if not reference.any() or not any(weights.values()):
        return np.zeros_like(reference)
    distance, nearest = ndimage.distance_transform_edt(~reference, sampling=sampling, return_indices=True)
    source_height = dem[tuple(nearest)]
    terrain = (dem != -9999) & (source_height != -9999) & (dem <= source_height + rise_limit)
    vote = sum(predictions[key] * weights[key] for key in predictions)
    return ~reference & (distance <= radius) & terrain & (vote >= minimum)


def terrain_depth(wet, dem, scale, max_distance):
    """Approximate terrain contrast near the footprint rim, allowing missing depth."""
    valid = np.isfinite(dem) & (dem != -9999)
    shoreline = ndimage.binary_dilation(wet) & ~wet & valid
    depth = np.full(wet.shape, -9999.0, dtype=np.float32)
    if shoreline.any():
        distance, nearest = ndimage.distance_transform_edt(~shoreline, sampling=scale, return_indices=True)
        supported = wet & valid & (distance <= max_distance)
        depth[supported] = np.maximum(dem[tuple(nearest[:, supported])] - dem[supported], 0)
    return depth


def rounded_partition(weights):
    """Largest remainder rounding makes component totals agree with the whole footprint."""
    people = np.floor(weights).astype(int)
    places = round(float(weights.sum())) - people.sum()
    if places:
        people[np.argsort(-(weights - people), kind="stable")[:places]] += 1
    return people


@lru_cache(maxsize=4)
def read_assessment(path, modified_ns):
    with gzip.open(path, "rt", encoding="utf-8") as source:
        return json.load(source)


def load_reference(code):
    if code not in {"ASR2025", "GSP2025"}:
        return None
    path = Path(settings.PRECISION_RELIEF_REFERENCE_ASSESSMENT) / f"{code}.json.gz"
    try:
        assessment = read_assessment(path, path.stat().st_mtime_ns)
        config_path = settings.BASE_DIR / "config/district_reference_profiles.json"
        config = read_config("district_reference_profiles.json")
        lineage = settings.BASE_DIR / config["reference_release"] / "acquisition_registry.json"
        fingerprint = hashlib.sha256(lineage.read_bytes() + config_path.read_bytes()).hexdigest()
        return assessment if assessment.get("input_fingerprint") == fingerprint else None
    except FileNotFoundError:
        return None

def verified_quality(code):
    if code not in {"ASR2025", "GSP2025"}:
        return {}
    config = read_config("district_reference_profiles.json")
    path = settings.BASE_DIR / config["reference_release"]
    try:
        summary = json.loads((path / "summary.json").read_text(encoding="utf-8"))
        registry = json.loads((path / "acquisition_registry.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    return quality_checks(summary[code], profile_for(code, config, registry)) if code in summary else {}
