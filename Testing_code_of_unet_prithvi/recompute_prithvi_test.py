"""Recompute held-out Prithvi metrics and masks from the saved checkpoint.

Uses the existing 90-chip test split, Sentinel-2 configuration and deterministic
224 x 224 centre crop. It never updates model weights. The model source imports
einops.rearrange but does not use it; a guard gives a clear error if that changes.
"""
from __future__ import annotations

import csv
import json
import sys
import types
from pathlib import Path

import numpy as np
import torch
import yaml
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
sys.path.insert(0, str(CODE))

# The project model has a stale, unused einops import. Keep this evaluation
# self-contained without changing the model source or installing packages.
try:
    import einops  # noqa: F401
except ModuleNotFoundError:
    shim = types.ModuleType("einops")
    def _unused_rearrange(*args, **kwargs):
        raise RuntimeError("The currently evaluated model unexpectedly called einops.rearrange")
    shim.rearrange = _unused_rearrange
    sys.modules["einops"] = shim

from utils.dataset import Sen2FloodDataset  # noqa: E402
from models.prithvi.prithvi_model import PrithviFloodModel  # noqa: E402


def score(cm: np.ndarray) -> dict[str, float | int]:
    tn, fp, fn, tp = [int(x) for x in cm.ravel()]
    div = lambda n, d: float(n / d) if d else 0.0
    iou0 = div(tn, tn + fp + fn)
    iou1 = div(tp, tp + fp + fn)
    precision = div(tp, tp + fp)
    recall = div(tp, tp + fn)
    return {
        "TN": tn, "FP": fp, "FN": fn, "TP": tp, "valid_pixels": int(cm.sum()),
        "flood_iou": iou1, "flood_f1": div(2 * precision * recall, precision + recall),
        "flood_precision": precision, "flood_recall": recall,
        "non_flood_iou": iou0, "mean_iou": (iou0 + iou1) / 2,
        "overall_accuracy": div(tn + tp, int(cm.sum())),
        "specificity": div(tn, tn + fp),
    }


def stretch_rgb(image: np.ndarray) -> np.ndarray:
    # Config order [1,2,3,...] is blue, green, red; reverse to RGB.
    rgb = image[[2, 1, 0]].transpose(1, 2, 0)
    out = np.zeros_like(rgb, dtype=np.float32)
    for c in range(3):
        lo, hi = np.percentile(rgb[..., c], [2, 98])
        out[..., c] = np.clip((rgb[..., c] - lo) / max(hi - lo, 1e-6), 0, 1)
    return out


def main() -> None:
    torch.set_num_threads(4)
    cfg = yaml.safe_load((CODE / "configs" / "prithvi_sen2_flood.yaml").read_text(encoding="utf-8"))
    ds_cfg = cfg["dataset"]
    dataset = Sen2FloodDataset(
        split_csv=str(ROOT / ds_cfg["test_split"]),
        sen2_dir=str(ROOT / ds_cfg["sen2_dir"]),
        label_dir=str(ROOT / ds_cfg["label_dir"]),
        bands=ds_cfg["sen2_bands"],
        mean=cfg["normalization"]["mean"], std=cfg["normalization"]["std"],
        aug_config=cfg.get("augmentation", {}), is_train=False,
    )
    loader = DataLoader(dataset, batch_size=1, shuffle=False, num_workers=0, pin_memory=False)
    model = PrithviFloodModel(in_channels=6, num_classes=2)
    checkpoint_path = ROOT / "outputs" / "prithvi_logs" / "best_model.pth"
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    state = checkpoint["model"] if isinstance(checkpoint, dict) and "model" in checkpoint else checkpoint
    model.load_state_dict(state, strict=True)
    model.eval()

    out = ROOT / "outputs" / "recomputed_test_evaluation" / "prithvi_224"
    mask_dir = out / "predicted_masks"
    out.mkdir(parents=True, exist_ok=True); mask_dir.mkdir(exist_ok=True)
    cm_total = np.zeros((2, 2), dtype=np.int64)
    per_chip: list[dict] = []
    visual_samples = []

    with torch.inference_mode():
        for n, batch in enumerate(loader, 1):
            image = batch["image"]
            label = batch["label"].numpy()[0]
            logits = model(image)
            prediction = logits.argmax(dim=1).numpy()[0].astype(np.uint8)
            valid = label != -1
            truth = label[valid].astype(np.int64)
            pred = prediction[valid].astype(np.int64)
            cm = np.bincount(truth * 2 + pred, minlength=4).reshape(2, 2)
            cm_total += cm
            metrics = score(cm)
            chip_id = str(batch["chip_id"][0])
            per_chip.append({"chip_id": chip_id, **metrics})
            np.savez_compressed(mask_dir / f"{chip_id}_prediction.npz", prediction=prediction, reference=label)
            visual_samples.append((chip_id, image.numpy()[0], label, prediction, metrics))
            if n % 10 == 0 or n == len(loader):
                print(f"evaluated {n}/{len(loader)} test chips", flush=True)

    aggregate = score(cm_total)
    aggregate.update({
        "model": "Prithvi-based Sentinel-2 six-band model",
        "checkpoint": str(checkpoint_path.relative_to(ROOT)),
        "split": str((ROOT / ds_cfg["test_split"]).relative_to(ROOT)),
        "chips_evaluated": len(dataset), "center_crop_pixels": 224,
        "evaluation": "Pixel-pooled confusion counts over valid label pixels; deterministic 224 x 224 centre crop; no model updates.",
        "confusion_matrix_rows_reference_columns_prediction": cm_total.tolist(),
    })
    (out / "prithvi_test_metrics.json").write_text(json.dumps(aggregate, indent=2), encoding="utf-8")
    with (out / "prithvi_per_chip_metrics.csv").open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(per_chip[0])); writer.writeheader(); writer.writerows(per_chip)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    matrix = cm_total.astype(float)
    row_sum = matrix.sum(axis=1, keepdims=True)
    normalized = np.divide(matrix, row_sum, out=np.zeros_like(matrix), where=row_sum != 0) * 100
    fig, ax = plt.subplots(figsize=(5.5, 4.5))
    im = ax.imshow(normalized, cmap="Blues", vmin=0, vmax=100)
    ax.set_xticks([0,1], labels=["Non-flood", "Flood"]); ax.set_yticks([0,1], labels=["Non-flood", "Flood"])
    ax.set_xlabel("Predicted class"); ax.set_ylabel("Reference class")
    ax.set_title("Prithvi held-out test confusion matrix\n(row-normalized, pixel pooled)")
    for i in range(2):
        for j in range(2):
            ax.text(j,i,f"{normalized[i,j]:.1f}%\n(n={cm_total[i,j]:,})",ha="center",va="center",
                    color="white" if normalized[i,j] > 50 else "#18324A",fontsize=10)
    fig.colorbar(im,ax=ax,label="Percent of reference class")
    fig.tight_layout(); fig.savefig(out / "prithvi_test_confusion_matrix.png",dpi=300); plt.close(fig)

    metric_keys=["flood_iou","flood_f1","flood_precision","flood_recall"]
    names=["Flood IoU","Flood F1","Precision","Recall"]
    vals=[aggregate[k]*100 for k in metric_keys]
    fig,ax=plt.subplots(figsize=(7.2,4.4))
    bars=ax.bar(names,vals,color=["#2E6F9E","#26898D","#E6A73E","#4988BD"])
    ax.set_ylim(0,100); ax.set_ylabel("Percent"); ax.set_title("Prithvi held-out test performance")
    ax.grid(axis="y",alpha=.22)
    for b,v in zip(bars,vals): ax.text(b.get_x()+b.get_width()/2,v+1.3,f"{v:.2f}%",ha="center",fontsize=9)
    fig.text(.5,.015,f"{len(dataset)} test chips; {aggregate['valid_pixels']:,} valid pixels; 224 x 224 center crop.",ha="center",fontsize=8)
    fig.tight_layout(rect=(0,.05,1,1)); fig.savefig(out / "prithvi_test_metrics.png",dpi=300); plt.close(fig)

    sorted_rows=sorted(per_chip,key=lambda x:x["flood_iou"])
    chosen=[sorted_rows[0],sorted_rows[len(sorted_rows)//2],sorted_rows[-1]]
    samples={x[0]:x for x in visual_samples}
    fig,axes=plt.subplots(3,3,figsize=(12,10))
    for r,row in enumerate(chosen):
        chip_id,img,truth,pred,metrics=samples[row["chip_id"]]
        axes[r,0].imshow(stretch_rgb(img)); axes[r,0].set_title(f"{chip_id}: Sentinel-2 RGB")
        axes[r,1].imshow(truth,cmap="Blues",vmin=0,vmax=1); axes[r,1].set_title("Reference mask")
        axes[r,2].imshow(pred,cmap="Blues",vmin=0,vmax=1); axes[r,2].set_title(f"Prediction | IoU {metrics['flood_iou']:.3f}")
        for ax in axes[r]: ax.axis("off")
    fig.suptitle("Prithvi test examples selected by per-chip flood IoU\nLowest, median, and highest; selection is descriptive",fontsize=13)
    fig.tight_layout(rect=(0,0,1,.96)); fig.savefig(out / "prithvi_test_chip_examples.png",dpi=240); plt.close(fig)
    print(json.dumps(aggregate,indent=2),flush=True)


if __name__ == "__main__":
    main()
