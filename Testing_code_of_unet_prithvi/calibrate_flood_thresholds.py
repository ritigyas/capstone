"""Select a flood threshold on validation chips and compare on the held-out split."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np
import torch
import yaml
from torch.utils.data import DataLoader

from recompute_unet_test import CODE, ROOT, Sen1FloodDataset, scores
from recompute_prithvi_test import Sen2FloodDataset
from scripts.inference import checkpoint_digest, load_model

THRESHOLDS = np.arange(20, 81, 5) / 100


def evaluate(model, config, model_type, split, device):
    dataset = config["dataset"]
    common = {
        "split_csv": str(ROOT / dataset[f"{split}_split"]),
        "label_dir": str(ROOT / dataset["label_dir"]),
        **config["normalization"],
        "aug_config": {"val": {"center_crop": 224}},
        "is_train": False,
    }
    if model_type == "unet":
        samples = Sen1FloodDataset(sen1_dir=str(ROOT / dataset["sen1_dir"]), **common)
    else:
        samples = Sen2FloodDataset(sen2_dir=str(ROOT / dataset["sen2_dir"]), bands=dataset["sen2_bands"], **common)
    counts = np.zeros((2, len(THRESHOLDS) + 1), dtype=np.int64)
    reliability = np.zeros((3, 20), dtype=np.float64)
    squared_error = 0.0
    with torch.inference_mode():
        for i, batch in enumerate(DataLoader(samples, batch_size=1), 1):
            truth = batch["label"].numpy()
            valid = (truth == 0) | (truth == 1)
            probabilities = model(batch["image"].to(device)).softmax(dim=1)[:, 1].cpu().numpy()
            probabilities, targets = probabilities[valid], truth[valid]
            squared_error += np.square(probabilities - targets).sum()
            confidence_bin = np.minimum((probabilities * 20).astype(int), 19)
            for index, weight in enumerate((None, probabilities, targets)):
                reliability[index] += np.bincount(confidence_bin, weights=weight, minlength=20)
            bins = np.searchsorted(THRESHOLDS.astype(probabilities.dtype), probabilities, side="right")
            encoded = targets * counts.shape[1] + bins
            counts += np.bincount(encoded, minlength=counts.size).reshape(counts.shape)
            if i % 15 == 0 or i == len(samples):
                print(f"{model_type} {split}: {i}/{len(samples)}", flush=True)
    positives = np.cumsum(counts[:, :0:-1], axis=1)[:, ::-1]
    negatives = counts.sum(axis=1, keepdims=True) - positives
    metrics = [scores(np.stack((negatives[:, i], positives[:, i]), axis=1)) for i in range(len(THRESHOLDS))]
    pixels = int(reliability[0].sum())
    return metrics, len(samples), {
        "brier": float(squared_error / pixels),
        "ece_20_bins": float(np.abs(reliability[1] - reliability[2]).sum() / pixels),
        "valid_pixels": pixels,
    }


def write_validation_curve(output, model, validation):
    output.mkdir(parents=True, exist_ok=True)
    with (output / f"{model}_validation_curve.csv").open("w", newline="", encoding="utf-8") as stream:
        rows = [{
            "threshold": threshold, "iou": row["flood_iou"], "precision": row["flood_precision"],
            "recall": row["flood_recall"], "f1": row["flood_f1"],
            "false_positive_rate": row["FP"] / max(row["FP"] + row["TN"], 1),
            "false_negative_rate": row["FN"] / max(row["FN"] + row["TP"], 1),
            "predicted_flood_pixels": row["FP"] + row["TP"],
        } for threshold, row in zip(THRESHOLDS, validation)]
        sink = csv.DictWriter(stream, fieldnames=rows[0].keys())
        sink.writeheader()
        sink.writerows(rows)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=["unet", "prithvi"], required=True)
    parser.add_argument("--threads", type=int, default=4)
    parser.add_argument("--validation-only", action="store_true")
    parser.add_argument("--output", type=Path, default=ROOT / "outputs" / "threshold_calibration")
    args = parser.parse_args()
    torch.set_num_threads(args.threads)
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    family = "sen1" if args.model == "unet" else "sen2"
    config = yaml.safe_load((CODE / "configs" / f"{args.model}_{family}_flood.yaml").read_text(encoding="utf-8"))
    checkpoint = ROOT / config["experiment"]["output_dir"] / "best_model.pth"
    model = load_model(args.model, checkpoint, device, config)
    validation, validation_chips, reliability = evaluate(model, config, args.model, "val", device)
    selected = max(range(len(THRESHOLDS)), key=lambda i: (validation[i]["flood_iou"], -abs(THRESHOLDS[i] - 0.5)))
    baseline = int(np.where(THRESHOLDS == 0.5)[0][0])
    print(f"Validation selected {THRESHOLDS[selected]:.2f} before held-out evaluation.", flush=True)
    output = args.output
    write_validation_curve(output, args.model, validation)
    (output / f"{args.model}_validation_summary.json").write_text(json.dumps({
        "validation_chips": validation_chips, "selected_threshold": float(THRESHOLDS[selected]), **reliability,
    }, indent=2) + "\n", encoding="utf-8")
    if args.validation_only:
        return
    test, test_chips, test_reliability = evaluate(model, config, args.model, "test", device)
    report = {
        "model": args.model, "checkpoint": str(checkpoint.relative_to(ROOT)),
        "checkpoint_sha256": checkpoint_digest(checkpoint),
        "crop_px": 224, "validation_chips": validation_chips, "test_chips": test_chips,
        "baseline_threshold": 0.5, "selected_threshold": float(THRESHOLDS[selected]),
        "validation_baseline_iou": validation[baseline]["flood_iou"],
        "validation_selected_iou": validation[selected]["flood_iou"],
        "test_baseline": test[baseline], "test_selected": test[selected], "test_reliability": test_reliability,
    }
    destination = output / f"{args.model}.json"
    destination.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(destination)


if __name__ == "__main__":
    main()
