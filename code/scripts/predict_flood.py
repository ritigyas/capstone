"""Compatibility entry point for Prithvi GeoTIFF prediction."""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import torch
import yaml

from inference import CODE, CONFIGS, load_model, run_inference as predict_geotiff


def run_inference(image_path, weights_path, output_path, input_scale=None, valid_mask=None):
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    config = yaml.safe_load((CODE / "configs" / CONFIGS["prithvi"]).read_text(encoding="utf-8"))
    model = load_model("prithvi", weights_path, device, config)
    output = Path(output_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=output.parent) as temporary:
        folder = Path(temporary)
        predict_geotiff(model, image_path, folder, "prithvi", device,
                        input_scale=input_scale, valid_mask=valid_mask)
        mask, = folder.glob("*_flood_mask.tif")
        mask.replace(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--image", required=True, type=Path)
    parser.add_argument("--weights", default="outputs/prithvi_logs/best_model.pth", type=Path)
    parser.add_argument("--output", default="outputs/predicted_flood_mask.tif", type=Path)
    parser.add_argument("--input_scale", type=float)
    parser.add_argument("--valid_mask", type=Path)
    args = parser.parse_args()
    run_inference(args.image, args.weights, args.output, args.input_scale, args.valid_mask)
