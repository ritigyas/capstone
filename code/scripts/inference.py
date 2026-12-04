"""Generate georeferenced flood predictions with explicit imagery validity."""

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import sys

import numpy as np
import rasterio
import torch
import torch.nn.functional as F
import yaml
from scipy import ndimage

CODE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(CODE))

CONFIGS = {"unet": "unet_sen1_flood.yaml", "prithvi": "prithvi_sen2_flood.yaml"}
OPTICAL_BANDS = {
    "legacy": ("B02", "B03", "B04", "B8A", "B10", "B11"),
    "reflectance": ("B02", "B03", "B04", "B8A", "B11", "B12"),
}


def band_name(description):
    name = (description or "").strip().upper()
    if name.startswith("B") and name[1:].isdigit():
        return f"B{int(name[1:]):02d}"
    return name


def aligned_classes(path, profile, dimensions):
    with rasterio.open(path) as source:
        if (source.crs, source.transform, source.shape) != (profile["crs"], profile["transform"], dimensions):
            raise ValueError(f"{path} must match imagery CRS, affine and dimensions.")
        return source.read(1, masked=True).astype(np.int16).filled(-1)


def band_stats(data, valid, names):
    if not valid.any():
        return []
    return [
        {"band": name, "min": float(values.min()), "max": float(values.max()),
         "mean": float(values.mean()), "std": float(values.std())}
        for name, values in zip(names, data[:, valid])
    ]


def read_inputs(path, model_type, config, scale=None, valid_path=None, optical_profile="legacy",
                sar_units="db", scl_path=None, diagnostics=None):
    with rasterio.open(path) as source:
        descriptions = [band_name(name) for name in source.descriptions]
        if model_type == "prithvi":
            expected = OPTICAL_BANDS[optical_profile]
            if all(name in descriptions for name in expected):
                bands = [descriptions.index(name) + 1 for name in expected]
            elif source.count == 6 and not any(descriptions):
                bands = [1, 2, 3, 4, 5, 6]
            elif source.count == 13 and not any(descriptions) and optical_profile == "legacy":
                bands = [index + 1 for index in config["dataset"]["sen2_bands"]]
            else:
                raise ValueError(f"The {optical_profile} checkpoint requires these Sentinel-2 bands: {', '.join(expected)}.")
        elif all(name in descriptions for name in ("VV", "VH")):
            bands = [descriptions.index(name) + 1 for name in ("VV", "VH")]
        elif source.count == 2 and not any(descriptions):
            bands = [1, 2]
        else:
            raise ValueError("The radar input must have named VV and VH bands or exactly two unnamed bands in VV/VH order.")
        data = source.read(bands).astype(np.float32)
        valid = np.all(source.read_masks(bands) > 0, axis=0) & np.isfinite(data).all(axis=0)
        profile = source.profile.copy()
        names = [descriptions[index - 1] for index in bands]
        names = [name or f"band_{index}" for name, index in zip(names, bands)]
        if source.crs is None:
            raise ValueError("The input imagery must have a CRS.")
        if diagnostics is not None:
            diagnostics["stored_input_bands"] = band_stats(data, valid, names)
        if model_type == "prithvi" and optical_profile == "reflectance":
            gains = np.asarray([source.scales[index - 1] for index in bands], dtype=np.float32)
            offsets = np.asarray([source.offsets[index - 1] for index in bands], dtype=np.float32)
            if scale is not None:
                data /= scale
            elif np.any(gains != 1) or np.any(offsets != 0):
                data = data * gains[:, None, None] + offsets[:, None, None]
            elif valid.any() and np.nanpercentile(np.abs(data[:, valid]), 95) > 2:
                raise ValueError("Optical imagery appears unscaled. Supply --input_scale 10000 for harmonized Sentinel-2 DN.")
        elif model_type == "unet":
            if sar_units == "linear":
                valid &= np.all(data > 0, axis=0)
                data = 10 * np.log10(np.where(data > 0, data, 1))
            np.clip(data, -35, 0, out=data)

    if valid_path:
        valid &= aligned_classes(valid_path, profile, valid.shape) == 1
    if scl_path:
        if model_type != "prithvi":
            raise ValueError("SCL screening applies only to optical imagery.")
        scl = aligned_classes(scl_path, profile, valid.shape)
        cloud_or_shadow = np.isin(scl, [3, 8, 9, 10])
        if diagnostics is not None:
            diagnostics["scl_cloud_or_shadow_fraction_of_classified_pixels"] = (
                float(cloud_or_shadow.sum() / (scl > 0).sum()) if (scl > 0).any() else None)
        valid &= np.isin(scl, [4, 5, 6])
    if diagnostics is not None:
        diagnostics["physical_input_bands"] = band_stats(data, valid, names)
        diagnostics["valid_fraction"] = float(valid.mean())
    mean = np.asarray(config["normalization"]["mean"], dtype=np.float32)[:, None, None]
    std = np.asarray(config["normalization"]["std"], dtype=np.float32)[:, None, None]
    data = (data - mean) / std
    data[:, ~valid] = 0
    return data, valid, profile


def sliding_window_inference(model, image, tile_size=512, stride=256, num_classes=2, device="cpu", valid=None):
    if not 0 < stride <= tile_size:
        raise ValueError("Stride must be positive and no larger than the tile size.")
    height, width = image.shape[-2:]
    probabilities = torch.zeros(num_classes, height, width)
    weights = torch.zeros(height, width)
    taper = torch.hann_window(tile_size, periodic=False).clamp_min(0.15)
    window = taper[:, None] * taper[None, :]

    def starts(length):
        end = max(0, length - tile_size)
        return sorted(set(range(0, end + 1, stride)) | {end})

    model.eval()
    with torch.inference_mode():
        for y in starts(height):
            for x in starts(width):
                bounds = np.s_[y:y + tile_size, x:x + tile_size]
                if valid is not None and not valid[bounds].any():
                    continue
                tile = image[:, bounds[0], bounds[1]]
                h, w = tile.shape[-2:]
                tile = F.pad(tile.unsqueeze(0), (0, tile_size - w, 0, tile_size - h))
                prediction = model(tile.to(device)).softmax(dim=1)[0, :, :h, :w].cpu()
                probabilities[:, bounds[0], bounds[1]] += prediction * window[:h, :w]
                weights[bounds] += window[:h, :w]
    return (probabilities / weights.clamp_min(1e-8)).numpy()


def run_inference(model, tif_path, output_dir, model_type, device, tile_size=None, stride=None,
                  threshold=None, save_prob=False, input_scale=None, valid_mask=None, *,
                  sar_units="db", scl_path=None, metadata=None, permanent_water=None):
    config = yaml.safe_load((CODE / "configs" / CONFIGS[model_type]).read_text(encoding="utf-8"))
    tile_size = tile_size or config["augmentation"]["val"]["center_crop"]
    threshold = threshold if threshold is not None else getattr(model, "flood_threshold", 0.5)
    stride = stride if stride is not None else tile_size // 2
    if input_scale is not None and (input_scale <= 0 or model_type != "prithvi"):
        raise ValueError("Input scale must be positive and applies only to Prithvi optical imagery.")
    optical_profile = getattr(model, "optical_profile", "legacy")
    if input_scale is not None and optical_profile != "reflectance":
        raise ValueError("This checkpoint was trained on legacy raw DN. Scaling requires a reflectance-trained checkpoint.")
    diagnostics = {"observation": metadata, "sar_input_units": sar_units if model_type == "unet" else None,
                   "optical_profile": optical_profile if model_type == "prithvi" else None,
                   "threshold": threshold, "tile_size": tile_size, "stride": stride,
                   "checkpoint_sha256": getattr(model, "checkpoint_sha256", None),
                   "scl_cloud_or_shadow_fraction_of_classified_pixels": None}
    data, valid, profile = read_inputs(tif_path, model_type, config, input_scale, valid_mask, optical_profile,
                                       sar_units, scl_path, diagnostics)
    flood_prob = sliding_window_inference(
        model, torch.from_numpy(data), tile_size, stride, device=device, valid=valid,
    )[1]
    mask = np.where(valid, flood_prob >= threshold, -1).astype(np.int16)
    stem = Path(tif_path).stem.replace("_S2Hand", "").replace("_S1Hand", "")
    output_dir.mkdir(parents=True, exist_ok=True)
    profile.update(count=1, dtype="int16", nodata=-1, compress="deflate", photometric="minisblack")
    with rasterio.open(output_dir / f"{stem}_flood_mask.tif", "w", **profile) as destination:
        destination.write(mask, 1)
        destination.update_tags(model=model_type, flood_threshold=threshold, tile_size=tile_size)
    if save_prob:
        profile.update(dtype="float32")
        with rasterio.open(output_dir / f"{stem}_flood_prob.tif", "w", **profile) as destination:
            destination.write(np.where(valid, flood_prob, -1).astype(np.float32), 1)
    wet = mask == 1
    labels, count = ndimage.label(wet, structure=np.ones((3, 3)))
    sizes = np.bincount(labels.ravel(), minlength=count + 1)[1:]
    bins = np.linspace(0.0, 1.0, 11)
    diagnostics.update(
        probability_histogram={"edges": bins.tolist(), "pixels": np.histogram(flood_prob[valid], bins=bins)[0].tolist()},
        predicted_flood_pixels=int(wet.sum()), predicted_fraction_of_valid=float(wet.sum() / valid.sum()) if valid.any() else None,
        largest_connected_flood_pixels=int(sizes.max(initial=0)), flood_pixels_in_nodata=int(np.count_nonzero(wet & ~valid)),
        predicted_area_km2=(float(wet.sum() * abs(profile["transform"].determinant) / 1_000_000)
                             if profile["crs"].is_projected and profile["crs"].linear_units.lower() in {"metre", "meter"} else None),
        crs=str(profile["crs"]), transform=list(profile["transform"])[:6], dimensions=list(valid.shape),
    )
    if permanent_water:
        water = aligned_classes(permanent_water, profile, valid.shape)
        diagnostics["flood_pixels_over_permanent_water"] = int(np.count_nonzero((water == 1) & wet))
        diagnostics["flood_pixels_without_permanent_water_observations"] = int(np.count_nonzero((water == -1) & wet))
    (output_dir / f"{stem}_inference.json").write_text(json.dumps(diagnostics, indent=2) + "\n", encoding="utf-8")
    print(f"{stem}: {np.count_nonzero(mask == 1):,} predicted flood pixels across {valid.sum():,} valid pixels")


def checkpoint_digest(checkpoint):
    with Path(checkpoint).open("rb") as source:
        return hashlib.file_digest(source, "sha256").hexdigest()


def calibrated_threshold(model_type, checkpoint, digest=None):
    root = CODE.parent
    report = root / "outputs" / "threshold_calibration" / f"{model_type}.json"
    if not report.is_file():
        return 0.5
    data = json.loads(report.read_text(encoding="utf-8"))
    candidate = data["selected_threshold"]
    if candidate == 0.5 or (root / data["checkpoint"]).resolve() != Path(checkpoint).resolve():
        return 0.5
    if data.get("checkpoint_sha256") != (digest or checkpoint_digest(checkpoint)):
        return 0.5
    return candidate


def load_model(model_type, checkpoint, device, configuration):
    if model_type == "prithvi":
        from models.prithvi.prithvi_model import PrithviFloodModel
        model = PrithviFloodModel()
    else:
        from models.unet.unet_model import build_unet
        model = build_unet(configuration)
    # The project training checkpoints store NumPy metrics beside the tensor weights.
    scalar = (getattr(np, "_core", None) or np.core).multiarray.scalar
    numpy_types = [np.dtype, *(type(np.dtype(kind)) for kind in ("float32", "float64", "int32", "int64", "bool"))]
    with torch.serialization.safe_globals([*numpy_types, (scalar, "numpy._core.multiarray.scalar"),
                                           (scalar, "numpy.core.multiarray.scalar")]):
        state = torch.load(checkpoint, map_location="cpu", weights_only=True)
    model.load_state_dict(state.get("model", state), strict=True)
    if model_type == "prithvi":
        model.optical_profile = state.get("optical_profile", "legacy")
    model.checkpoint_sha256 = checkpoint_digest(checkpoint)
    model.flood_threshold = calibrated_threshold(model_type, checkpoint, model.checkpoint_sha256)
    return model.to(device).eval()


def read_observation(path):
    if path is None:
        return None
    data = json.loads(path.read_text(encoding="utf-8-sig"))
    required = {"acquired_at", "sensor", "district", "product_id", "processing_version", "phase"}
    if not required <= data.keys() or any(not data[key] for key in required):
        raise ValueError(f"Observation metadata needs {', '.join(sorted(required))}.")
    stamp = datetime.fromisoformat(data["acquired_at"])
    if stamp.tzinfo is None or data["phase"] not in {"pre_event", "event", "post_event"}:
        raise ValueError("Observation date needs a UTC offset and phase must be pre_event, event or post_event.")
    return data


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", required=True, choices=CONFIGS)
    parser.add_argument("--checkpoint", required=True, type=Path)
    parser.add_argument("--input", required=True, type=Path)
    parser.add_argument("--output", default=Path("outputs/predictions"), type=Path)
    parser.add_argument("--batch_folder", action="store_true")
    parser.add_argument("--tile_size", type=int)
    parser.add_argument("--stride", type=int)
    parser.add_argument("--threshold", type=float, help="Override the verified checkpoint threshold.")
    parser.add_argument("--input_scale", type=float, help="Divisor for optical DN, e.g. 10000 for harmonized Sentinel-2.")
    parser.add_argument("--valid_mask", type=Path, help="Aligned mask with 1 for observed, cloud-free pixels.")
    parser.add_argument("--save_prob", action=argparse.BooleanOptionalAction, default=True)
    parser.add_argument("--sar-units", choices=("db", "linear"), default="db")
    parser.add_argument("--scl", type=Path, help="Aligned Sentinel-2 scene classification raster.")
    parser.add_argument("--metadata", type=Path, help="JSON observation provenance for a single scene.")
    parser.add_argument("--permanent-water", type=Path, help="Aligned binary permanent-water mask for diagnostics.")
    parser.add_argument("--device")
    args = parser.parse_args()
    if args.threshold is not None and not 0 <= args.threshold <= 1:
        parser.error("--threshold must be within [0, 1]")
    if args.batch_folder and any((args.valid_mask, args.scl, args.metadata, args.permanent_water)):
        parser.error("Observation metadata and scene-specific masks apply to a single input raster.")
    if args.tile_size is not None and args.tile_size < 16:
        parser.error("--tile_size must be at least 16")
    inputs = sorted(args.input.glob("*.tif")) if args.batch_folder else [args.input]
    if not inputs or not all(path.is_file() for path in inputs):
        parser.error("No input GeoTIFFs found")
    device = torch.device(args.device or ("cuda" if torch.cuda.is_available() else "cpu"))
    config = yaml.safe_load((CODE / "configs" / CONFIGS[args.model]).read_text(encoding="utf-8"))
    model = load_model(args.model, args.checkpoint, device, config)
    for path in inputs:
        run_inference(model, path, args.output, args.model, device, args.tile_size, args.stride,
                      args.threshold, args.save_prob, args.input_scale, args.valid_mask,
                      sar_units=args.sar_units, scl_path=args.scl, metadata=read_observation(args.metadata),
                      permanent_water=args.permanent_water)


if __name__ == "__main__":
    main()
