import sys
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import torch
import yaml
import json

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

from models.unet.unet_model import build_unet


def main():
    chip_id = "India_900498"
    config = yaml.safe_load((ROOT / "code" / "configs" / "unet_sen1_flood.yaml").read_text())
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    with rasterio.open(ROOT / "data" / "sen1" / f"{chip_id}_S1Hand.tif") as src:
        image = src.read().astype(np.float32)
    with rasterio.open(ROOT / "data" / "labels" / f"{chip_id}_LabelHand.tif") as src:
        label = src.read(1).astype(np.int16)

    mean = np.asarray(config["normalization"]["mean"], dtype=np.float32)[:, None, None]
    std = np.asarray(config["normalization"]["std"], dtype=np.float32)[:, None, None]
    normalized = (np.clip(image, -35, 0) - mean) / std

    model = build_unet(config).to(device)
    checkpoint = torch.load(ROOT / "outputs" / "unet_logs" / "best_model.pth", map_location=device, weights_only=False)
    model.load_state_dict(checkpoint["model"] if isinstance(checkpoint, dict) else checkpoint, strict=True)
    model.eval()

    with torch.no_grad():
        prediction = torch.argmax(model(torch.from_numpy(normalized).unsqueeze(0).to(device)), dim=1).squeeze().cpu().numpy()

    valid = label != -1
    tp = int(((prediction == 1) & (label == 1) & valid).sum())
    fp = int(((prediction == 1) & (label == 0) & valid).sum())
    fn = int(((prediction == 0) & (label == 1) & valid).sum())
    iou = tp / (tp + fp + fn) if (tp + fp + fn) else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if (2 * tp + fp + fn) else 0.0

    out_dir = ROOT / "outputs" / "presentation_evidence"
    out_dir.mkdir(parents=True, exist_ok=True)
    np.save(out_dir / f"{chip_id}_unet_prediction.npy", prediction)
    (out_dir / f"{chip_id}_unet_metrics.txt").write_text(
        f"chip_id={chip_id}\nmodel=U-Net Sentinel-1 SAR\nflood_iou={iou:.4f}\nflood_f1={f1:.4f}\n"
    )

    fig, axes = plt.subplots(1, 3, figsize=(13, 4.4))
    axes[0].imshow(image[0], cmap="gray")
    axes[0].set_title("Sentinel-1 SAR input (VV)")
    axes[1].imshow(label, cmap="Blues", vmin=0, vmax=1)
    axes[1].set_title("Reference flood mask")
    axes[2].imshow(prediction, cmap="Blues", vmin=0, vmax=1)
    axes[2].set_title("U-Net flood prediction")
    for ax in axes:
        ax.axis("off")
    fig.suptitle(f"Validation chip: {chip_id} | Flood IoU: {iou:.1%} | Flood F1: {f1:.1%}", fontweight="bold")
    fig.text(0.5, 0.02, "Sen1Floods11 India validation sample - not an Amritsar/Gurdaspur 2025 event result", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    fig.savefig(out_dir / f"{chip_id}_unet_validation.png", dpi=180, bbox_inches="tight")

    data_dir = ROOT / "data"
    counts = {
        "Sentinel-1 SAR chips": len(list((data_dir / "sen1").glob("*.tif"))),
        "Sentinel-2 optical chips": len(list((data_dir / "sen2").glob("*.tif"))),
        "Reference flood masks": len(list((data_dir / "labels").glob("*.tif"))),
        "India paired chips": len(list((data_dir / "sen1").glob("India_*.tif"))),
    }
    regions = sorted({p.stem.split("_")[0] for p in (data_dir / "sen1").glob("*.tif")})
    summary = {"counts": counts, "region_groups": regions, "note": "Dataset inventory; no Amritsar/Gurdaspur 2025 rasters are present in this workspace."}
    (out_dir / "objective1_data_inventory.json").write_text(json.dumps(summary, indent=2))

    fig, ax = plt.subplots(figsize=(9, 4.5))
    labels, values = list(counts.keys()), list(counts.values())
    bars = ax.bar(labels, values, color=["#1f77b4", "#4c78a8", "#72b7b2", "#f58518"])
    ax.set_ylabel("Number of available files")
    ax.set_title("Objective 1 Evidence: Multi-source Dataset Integration")
    ax.set_ylim(0, max(values) * 1.18)
    ax.tick_params(axis="x", labelrotation=12)
    for bar, value in zip(bars, values):
        ax.text(bar.get_x() + bar.get_width() / 2, value + 8, str(value), ha="center", fontweight="bold")
    fig.text(0.5, 0.01, f"{len(regions)} region groups available: " + ", ".join(regions), ha="center", fontsize=8)
    fig.tight_layout(rect=(0, 0.07, 1, 1))
    fig.savefig(out_dir / "objective1_data_inventory.png", dpi=180, bbox_inches="tight")
    print(f"Flood IoU: {iou:.4f}")
    print(f"Flood F1: {f1:.4f}")


if __name__ == "__main__":
    main()
