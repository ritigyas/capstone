from pathlib import Path
import csv
import json
import sys
import types

import matplotlib.pyplot as plt
import numpy as np
import rasterio
import torch
import yaml
from scipy import ndimage


ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "code"))

# The checked-in Prithvi architecture imports einops.rearrange but does not
# call it in this model path. Provide the minimal symbol so local inference
# can use the saved checkpoint without changing the project model source.
if "einops" not in sys.modules:
    einops_stub = types.ModuleType("einops")
    einops_stub.rearrange = lambda tensor, *args, **kwargs: tensor
    sys.modules["einops"] = einops_stub

from models.prithvi.prithvi_model import PrithviFloodModel


def load_prediction(chip_id, config):
    bands = config["dataset"]["sen2_bands"]
    with rasterio.open(ROOT / "data" / "sen2" / f"{chip_id}_S2Hand.tif") as src:
        image = src.read([band + 1 for band in bands]).astype(np.float32)
    with rasterio.open(ROOT / "data" / "labels" / f"{chip_id}_LabelHand.tif") as src:
        label = src.read(1).astype(np.int16)

    mean = np.asarray(config["normalization"]["mean"], dtype=np.float32)[:, None, None]
    std = np.asarray(config["normalization"]["std"], dtype=np.float32)[:, None, None]
    normalized = (np.nan_to_num(image, nan=0.0, posinf=1.0, neginf=0.0) - mean) / (std + 1e-8)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    model = PrithviFloodModel(img_size=224, in_channels=6, num_classes=2).to(device)
    checkpoint = torch.load(ROOT / "outputs" / "prithvi_logs" / "best_model.pth", map_location=device, weights_only=False)
    model.load_state_dict(checkpoint["model"], strict=True)
    model.eval()
    with torch.no_grad():
        prediction = torch.argmax(model(torch.from_numpy(normalized).unsqueeze(0).to(device)), dim=1).squeeze().cpu().numpy()
    return image, label, prediction


def compute_metrics(prediction, label):
    valid = label != -1
    tp = int(((prediction == 1) & (label == 1) & valid).sum())
    fp = int(((prediction == 1) & (label == 0) & valid).sum())
    fn = int(((prediction == 0) & (label == 1) & valid).sum())
    iou = tp / (tp + fp + fn) if tp + fp + fn else 0.0
    f1 = 2 * tp / (2 * tp + fp + fn) if 2 * tp + fp + fn else 0.0
    return iou, f1


def create_validation_panel(chip_id, image, label, prediction, iou, f1, out):
    # True-colour-like Sentinel-2 view using B4/B3/B2 channel indexes from selected model inputs.
    rgb = np.stack([image[2], image[1], image[0]], axis=-1)
    low, high = np.percentile(rgb, [2, 98])
    rgb = np.clip((rgb - low) / (high - low + 1e-8), 0, 1)
    fig, axes = plt.subplots(1, 3, figsize=(13, 4.4))
    axes[0].imshow(rgb)
    axes[0].set_title("Sentinel-2 optical input (RGB)")
    axes[1].imshow(label, cmap="Blues", vmin=0, vmax=1)
    axes[1].set_title("Reference flood mask")
    axes[2].imshow(prediction, cmap="Blues", vmin=0, vmax=1)
    axes[2].set_title("Prithvi flood prediction")
    for ax in axes:
        ax.axis("off")
    fig.suptitle(f"Validation chip: {chip_id} | Flood IoU: {iou:.1%} | Flood F1: {f1:.1%}", fontweight="bold")
    fig.text(0.5, 0.02, "Sen1Floods11 India validation sample - Prithvi model with Sentinel-2 optical imagery", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.06, 1, 0.92))
    fig.savefig(out / f"{chip_id}_prithvi_validation.png", dpi=180, bbox_inches="tight")


def create_cluster_panel(chip_id, prediction, out):
    labels, count = ndimage.label(prediction == 1)
    sizes = np.bincount(labels.ravel())[1:]
    records = [(component_id + 1, int(size)) for component_id, size in enumerate(sizes) if size >= 100]
    records.sort(key=lambda row: row[1], reverse=True)
    records = records[:5]
    largest = records[0][1]
    scored = []
    for index, (component_id, pixels) in enumerate(records, start=1):
        score = round(pixels / largest * 100, 1)
        level = "Critical" if score >= 75 else "High" if score >= 50 else "Moderate" if score >= 25 else "Low"
        scored.append({"cluster": f"C-{index}", "component_id": component_id, "flood_pixels": pixels, "extent_priority_score": score, "provisional_level": level})
    with (out / f"{chip_id}_prithvi_cluster_priority.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=["cluster", "component_id", "flood_pixels", "extent_priority_score", "provisional_level"])
        writer.writeheader(); writer.writerows(scored)

    fig, (ax_map, ax_table) = plt.subplots(1, 2, figsize=(13.5, 6), gridspec_kw={"width_ratios": [1.05, 1]})
    ax_map.imshow(prediction, cmap="Blues", vmin=0, vmax=1)
    colours = {"Critical": "#c62828", "High": "#ef6c00", "Moderate": "#f9a825", "Low": "#2e7d32"}
    for record in scored:
        region = labels == record["component_id"]
        ys, xs = np.where(region)
        y, x = ys.mean(), xs.mean()
        ax_map.contour(region, levels=[0.5], colors=[colours[record["provisional_level"]]], linewidths=1.6)
        ax_map.text(x, y, record["cluster"], ha="center", va="center", fontsize=9, fontweight="bold", color="black", bbox={"facecolor":"white","edgecolor":"none","alpha":.8,"pad":1})
    ax_map.set_title("Prithvi detected flood clusters")
    ax_map.axis("off")
    ax_table.axis("off")
    data = [[r["cluster"], f'{r["flood_pixels"]:,}', f'{r["extent_priority_score"]:.1f}', r["provisional_level"]] for r in scored]
    table = ax_table.table(cellText=data, colLabels=["Cluster", "Flood pixels", "Proxy score", "Provisional priority"], cellLoc="center", loc="center")
    table.auto_set_font_size(False); table.set_fontsize(10); table.scale(1.25, 1.65)
    for index, record in enumerate(scored, start=1):
        table[(index, 3)].set_facecolor(colours[record["provisional_level"]]); table[(index, 3)].get_text().set_color("white")
    ax_table.set_title("Flood-extent priority proxy")
    fig.suptitle("Objective 2 Demonstration: Prithvi Flood Cluster Detection and Provisional Priority", fontweight="bold", fontsize=15)
    fig.text(0.5, 0.025, "India validation chip; score is derived from predicted flood extent only. Population, roads, terrain and severity layers are not available in this test dataset.", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.07, 1, 0.92))
    fig.savefig(out / f"{chip_id}_prithvi_cluster_priority.png", dpi=180, bbox_inches="tight")
    return count, scored


def main():
    chip_id = "India_900498"
    out = ROOT / "outputs" / "presentation_evidence"
    out.mkdir(parents=True, exist_ok=True)
    config = yaml.safe_load((ROOT / "code" / "configs" / "prithvi_sen2_flood.yaml").read_text())
    image, label, prediction = load_prediction(chip_id, config)
    iou, f1 = compute_metrics(prediction, label)
    np.save(out / f"{chip_id}_prithvi_prediction.npy", prediction)
    create_validation_panel(chip_id, image, label, prediction, iou, f1, out)
    count, clusters = create_cluster_panel(chip_id, prediction, out)
    (out / f"{chip_id}_prithvi_metrics.json").write_text(json.dumps({"chip_id":chip_id,"model":"Prithvi Sentinel-2","flood_iou":iou,"flood_f1":f1,"connected_components":int(count),"clusters_displayed":clusters}, indent=2))
    print(f"Flood IoU: {iou:.4f}; Flood F1: {f1:.4f}; components: {count}")


if __name__ == "__main__":
    main()
