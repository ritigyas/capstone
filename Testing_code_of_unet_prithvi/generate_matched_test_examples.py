"""Create matched Sen1Floods11 qualitative panels from saved test predictions."""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import yaml
from matplotlib.colors import ListedColormap

ROOT = Path(__file__).resolve().parents[1]
CODE = ROOT / "code"
OUT = ROOT / "outputs" / "publication_results"
sys.path.insert(0, str(CODE))
from utils.dataset import Sen1FloodDataset, Sen2FloodDataset  # noqa: E402

CASES = [
    "Mekong_1443339",   # both models strong on this chip
    "Pakistan_849790",  # major U-Net miss, Prithvi substantially better
    "USA_519181",       # U-Net stronger than Prithvi on this chip
    "India_747992",     # Prithvi stronger than U-Net on this chip
    "Ghana_141271",     # both models miss labeled flood pixels
]


def sen2_rgb(image: np.ndarray) -> np.ndarray:
    # Configured bands [1,2,3,...] are blue, green, red at indices [0,1,2].
    rgb = image[[2, 1, 0]].transpose(1, 2, 0)
    out = np.empty_like(rgb, dtype=np.float32)
    for c in range(3):
        lo, hi = np.percentile(rgb[..., c], [2, 98])
        out[..., c] = np.clip((rgb[..., c] - lo) / max(hi - lo, 1e-6), 0, 1)
    return out


def main() -> None:
    cfg_u = yaml.safe_load((CODE / "configs/unet_sen1_flood.yaml").read_text(encoding="utf-8"))
    cfg_p = yaml.safe_load((CODE / "configs/prithvi_sen2_flood.yaml").read_text(encoding="utf-8"))
    split = ROOT / "data/splits/flood_test_data.csv"
    aug_u = cfg_u.get("augmentation", {}).copy(); aug_u["val"] = {**aug_u.get("val", {}), "center_crop": 224}
    aug_p = cfg_p.get("augmentation", {}).copy(); aug_p["val"] = {**aug_p.get("val", {}), "center_crop": 224}
    ds_u = Sen1FloodDataset(str(split), str(ROOT / cfg_u["dataset"]["sen1_dir"]), str(ROOT / cfg_u["dataset"]["label_dir"]),
                            mean=cfg_u["normalization"]["mean"], std=cfg_u["normalization"]["std"], aug_config=aug_u, is_train=False)
    ds_p = Sen2FloodDataset(str(split), str(ROOT / cfg_p["dataset"]["sen2_dir"]), str(ROOT / cfg_p["dataset"]["label_dir"]),
                            bands=cfg_p["dataset"]["sen2_bands"], mean=cfg_p["normalization"]["mean"], std=cfg_p["normalization"]["std"], aug_config=aug_p, is_train=False)
    pos_u = {str(chip): i for i, chip in enumerate(ds_u.chip_ids)}
    pos_p = {str(chip): i for i, chip in enumerate(ds_p.chip_ids)}
    metrics_u = pd.read_csv(OUT.parent / "recomputed_test_evaluation/unet_224/unet_per_chip_metrics.csv").set_index("chip_id")
    metrics_p = pd.read_csv(OUT.parent / "recomputed_test_evaluation/prithvi_224/prithvi_per_chip_metrics.csv").set_index("chip_id")

    fig, axes = plt.subplots(len(CASES), 5, figsize=(15, 15.2))
    error_cmap = ListedColormap(["#F0F2F4", "#1F9D78", "#D1495B", "#3D6FA3", "#B0B0B0"])
    for row, chip in enumerate(CASES):
        if chip not in pos_u or chip not in pos_p:
            raise KeyError(f"Selected test chip not available in both datasets: {chip}")
        s1 = ds_u[pos_u[chip]]["image"].numpy()
        s2 = ds_p[pos_p[chip]]["image"].numpy()
        label_u = ds_u[pos_u[chip]]["label"].numpy()
        label_p = ds_p[pos_p[chip]]["label"].numpy()
        if not np.array_equal(label_u, label_p):
            raise RuntimeError(f"The two datasets returned different labels for {chip}")
        label = label_u
        ufile = OUT.parent / "recomputed_test_evaluation/unet_224/predicted_masks" / f"{chip}_prediction.npz"
        pfile = OUT.parent / "recomputed_test_evaluation/prithvi_224/predicted_masks" / f"{chip}_prediction.npz"
        with np.load(ufile) as f: pred_u = f["prediction"]
        with np.load(pfile) as f: pred_p = f["prediction"]
        if pred_u.shape != label.shape or pred_p.shape != label.shape:
            raise RuntimeError(f"Prediction/reference crop mismatch for {chip}")

        ax = axes[row]
        ax[0].imshow(s1[0], cmap="gray"); ax[0].set_title(f"{chip}\nSentinel-1 VV")
        ax[1].imshow(sen2_rgb(s2)); ax[1].set_title("Sentinel-2 RGB")
        ax[2].imshow(np.ma.masked_where(label < 0, label), cmap=ListedColormap(["#F1F3F5", "#173F75"]), vmin=0, vmax=1)
        ax[2].set_title("Reference mask")
        for a, pred, model_name, metric_row in [
            (ax[3], pred_u, "U-Net", metrics_u.loc[chip]),
            (ax[4], pred_p, "Prithvi", metrics_p.loc[chip]),
        ]:
            classes = np.full(label.shape, 4, dtype=np.uint8)  # ignored label pixels
            valid = label >= 0
            classes[valid & (label == 0) & (pred == 0)] = 0  # true negative
            classes[valid & (label == 1) & (pred == 1)] = 1  # true positive
            classes[valid & (label == 0) & (pred == 1)] = 2  # false positive
            classes[valid & (label == 1) & (pred == 0)] = 3  # false negative
            a.imshow(classes, cmap=error_cmap, vmin=0, vmax=4, interpolation="nearest")
            a.set_title(f"{model_name} error map\nIoU {metric_row['flood_iou']:.3f} | F1 {metric_row['flood_f1']:.3f}")
        for a in ax: a.axis("off")

    legend = [
        plt.Line2D([0],[0],marker="s",linestyle="",color="#1F9D78",label="Correct flood (TP)"),
        plt.Line2D([0],[0],marker="s",linestyle="",color="#D1495B",label="False alarm (FP)"),
        plt.Line2D([0],[0],marker="s",linestyle="",color="#3D6FA3",label="Missed flood (FN)"),
        plt.Line2D([0],[0],marker="s",linestyle="",color="#F0F2F4",label="Correct non-flood (TN)"),
        plt.Line2D([0],[0],marker="s",linestyle="",color="#B0B0B0",label="Ignored label pixel"),
    ]
    fig.legend(handles=legend, loc="lower center", ncol=5, frameon=False, bbox_to_anchor=(.5,.008), fontsize=9)
    fig.suptitle("Matched Sen1Floods11 test-chip examples\nSame held-out chips and 224 x 224 center crop; examples selected to show distinct outcomes", fontsize=14, y=.995)
    fig.tight_layout(rect=(0,.035,1,.965), h_pad=1.3, w_pad=.8)
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / "sen1flood11_matched_case_examples.png"
    fig.savefig(path, dpi=260, bbox_inches="tight"); plt.close(fig)
    print(path)


if __name__ == "__main__":
    main()
