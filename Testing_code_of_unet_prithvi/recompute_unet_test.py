"""Recompute held-out U-Net flood metrics from the saved checkpoint.

Uses the existing test split and the same deterministic centre crop as the
project evaluation pipeline. No weights are updated. Pixel counts and per-chip
metrics are saved for auditability; test results are not used for tuning.
"""
from __future__ import annotations

import csv
import argparse
import json
import sys
from pathlib import Path

import numpy as np
import torch
import yaml
from torch.utils.data import DataLoader

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
sys.path.insert(0, str(CODE))
from utils.dataset import Sen1FloodDataset  # noqa: E402
from models.unet.unet_model import build_unet  # noqa: E402


def scores(cm: np.ndarray) -> dict[str, float | int]:
    tn, fp, fn, tp = [int(v) for v in cm.ravel()]
    safe = lambda num, den: float(num / den) if den else 0.0
    iou0 = safe(tn, tn + fp + fn)
    iou1 = safe(tp, tp + fp + fn)
    p1 = safe(tp, tp + fp)
    r1 = safe(tp, tp + fn)
    f1 = safe(2 * p1 * r1, p1 + r1)
    return {
        "TN": tn, "FP": fp, "FN": fn, "TP": tp,
        "valid_pixels": int(cm.sum()),
        "flood_iou": iou1,
        "flood_f1": f1,
        "flood_precision": p1,
        "flood_recall": r1,
        "non_flood_iou": iou0,
        "mean_iou": (iou0 + iou1) / 2,
        "overall_accuracy": safe(tp + tn, int(cm.sum())),
        "specificity": safe(tn, tn + fp),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--crop-size", type=int, default=384, help="Deterministic center-crop size; use 224 for matched Prithvi comparison.")
    parser.add_argument("--output-name", default=None, help="Output subfolder name; defaults to unet or unet_<crop-size>.")
    args = parser.parse_args()
    torch.set_num_threads(min(4, torch.get_num_threads()))
    torch.manual_seed(42)
    cfg_path = CODE / "configs" / "unet_sen1_flood.yaml"
    cfg = yaml.safe_load(cfg_path.read_text(encoding="utf-8"))
    dataset_cfg = cfg["dataset"]
    aug_cfg = cfg.get("augmentation", {}).copy()
    aug_cfg["val"] = {**aug_cfg.get("val", {}), "center_crop": args.crop_size}
    dataset = Sen1FloodDataset(
        split_csv=str(ROOT / dataset_cfg["test_split"]),
        sen1_dir=str(ROOT / dataset_cfg["sen1_dir"]),
        label_dir=str(ROOT / dataset_cfg["label_dir"]),
        mean=cfg["normalization"]["mean"],
        std=cfg["normalization"]["std"],
        aug_config=aug_cfg,
        is_train=False,
    )
    loader = DataLoader(dataset, batch_size=1, shuffle=False, num_workers=0, pin_memory=False)
    model = build_unet(cfg)
    checkpoint_path = ROOT / "outputs" / "unet_logs" / "best_model.pth"
    checkpoint = torch.load(checkpoint_path, map_location="cpu", weights_only=False)
    state = checkpoint["model"] if isinstance(checkpoint, dict) and "model" in checkpoint else checkpoint
    model.load_state_dict(state, strict=True)
    model.eval()

    output_name = args.output_name or ("unet" if args.crop_size == 384 else f"unet_{args.crop_size}")
    out = ROOT / "outputs" / "recomputed_test_evaluation" / output_name
    mask_dir = out / "predicted_masks"
    out.mkdir(parents=True, exist_ok=True)
    mask_dir.mkdir(exist_ok=True)
    global_cm = np.zeros((2, 2), dtype=np.int64)
    per_chip: list[dict] = []
    samples: list[tuple[str, np.ndarray, np.ndarray, np.ndarray, dict]] = []

    with torch.inference_mode():
        for idx, batch in enumerate(loader, 1):
            image = batch["image"]
            label = batch["label"].numpy()[0]
            pred = model(image).argmax(dim=1).numpy()[0].astype(np.uint8)
            valid = label != -1
            truth = label[valid].astype(np.int64)
            predicted = pred[valid].astype(np.int64)
            cm = np.bincount(truth * 2 + predicted, minlength=4).reshape(2, 2)
            global_cm += cm
            item_scores = scores(cm)
            chip_id = str(batch["chip_id"][0])
            per_chip.append({"chip_id": chip_id, **item_scores})
            np.savez_compressed(mask_dir / f"{chip_id}_prediction.npz", prediction=pred, reference=label)
            samples.append((chip_id, image.numpy()[0, 0], label, pred, item_scores))
            if idx % 10 == 0 or idx == len(loader):
                print(f"evaluated {idx}/{len(loader)} test chips", flush=True)

    summary = scores(global_cm)
    summary.update({
        "model": "U-Net Sentinel-1 VV/VH",
        "checkpoint": str(checkpoint_path.relative_to(ROOT)),
        "split": str((ROOT / dataset_cfg["test_split"]).relative_to(ROOT)),
        "chips_evaluated": len(dataset),
        "center_crop_pixels": args.crop_size,
        "evaluation": "Pixel-pooled confusion counts over valid label pixels; deterministic validation/test centre crop; no model updates.",
        "confusion_matrix_rows_reference_columns_prediction": global_cm.tolist(),
    })
    (out / "unet_test_metrics.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    with (out / "unet_per_chip_metrics.csv").open("w", newline="", encoding="utf-8") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(per_chip[0]))
        writer.writeheader(); writer.writerows(per_chip)

    # Publication-ready audit figures, based on this evaluation output.
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    fig, ax = plt.subplots(figsize=(5.4, 4.5))
    mat = global_cm.astype(float)
    row_sums = mat.sum(axis=1, keepdims=True)
    norm = np.divide(mat, row_sums, out=np.zeros_like(mat), where=row_sums != 0) * 100
    im = ax.imshow(norm, cmap="Blues", vmin=0, vmax=100)
    ax.set_xticks([0, 1], labels=["Non-flood", "Flood"])
    ax.set_yticks([0, 1], labels=["Non-flood", "Flood"])
    ax.set_xlabel("Predicted class"); ax.set_ylabel("Reference class")
    ax.set_title("U-Net held-out test confusion matrix\n(row-normalized, pixel pooled)")
    for i in range(2):
        for j in range(2):
            ax.text(j, i, f"{norm[i,j]:.1f}%\n(n={global_cm[i,j]:,})", ha="center", va="center",
                    color="white" if norm[i,j] > 50 else "#18324A", fontsize=10)
    fig.colorbar(im, ax=ax, label="Percent of reference class")
    fig.tight_layout(); fig.savefig(out / "unet_test_confusion_matrix.png", dpi=300); plt.close(fig)

    metric_names = ["flood_iou", "flood_f1", "flood_precision", "flood_recall"]
    labels = ["Flood IoU", "Flood F1", "Precision", "Recall"]
    vals = [summary[k] * 100 for k in metric_names]
    fig, ax = plt.subplots(figsize=(7.2, 4.4))
    bars = ax.bar(labels, vals, color=["#2E6F9E", "#26898D", "#E6A73E", "#4988BD"])
    ax.set_ylim(0, 100); ax.set_ylabel("Percent")
    ax.set_title("U-Net held-out test performance")
    ax.grid(axis="y", alpha=.22)
    for b, v in zip(bars, vals): ax.text(b.get_x()+b.get_width()/2, v+1.3, f"{v:.2f}%", ha="center", fontsize=9)
    fig.text(.5, .015, f"{len(dataset)} test chips; {summary['valid_pixels']:,} valid pixels; threshold by argmax; center crop.", ha="center", fontsize=8)
    fig.tight_layout(rect=(0, .05, 1, 1)); fig.savefig(out / "unet_test_metrics.png", dpi=300); plt.close(fig)

    per_chip_sorted = sorted(per_chip, key=lambda x: x["flood_iou"])
    chosen = [per_chip_sorted[0], per_chip_sorted[len(per_chip_sorted)//2], per_chip_sorted[-1]]
    lookup = {s[0]: s for s in samples}
    fig, axes = plt.subplots(3, 3, figsize=(12, 10))
    for row, item in enumerate(chosen):
        chip_id, vv, truth, pred, sc = lookup[item["chip_id"]]
        axes[row,0].imshow(vv, cmap="gray"); axes[row,0].set_title(f"{chip_id}: VV")
        axes[row,1].imshow(truth, cmap="Blues", vmin=0, vmax=1); axes[row,1].set_title("Reference mask")
        axes[row,2].imshow(pred, cmap="Blues", vmin=0, vmax=1); axes[row,2].set_title(f"Prediction | IoU {sc['flood_iou']:.3f}")
        for ax in axes[row]: ax.axis("off")
    fig.suptitle("U-Net test-set examples selected by per-chip flood IoU\nLowest, median, and highest; selection is descriptive, not a new evaluation split", fontsize=13)
    fig.tight_layout(rect=(0,0,1,.96)); fig.savefig(out / "unet_test_chip_examples.png", dpi=240); plt.close(fig)
    print(json.dumps(summary, indent=2), flush=True)


if __name__ == "__main__":
    main()
