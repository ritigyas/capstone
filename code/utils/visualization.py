

from pathlib import Path
from typing import Optional, List, Tuple
import numpy as np
import matplotlib.pyplot as plt
import matplotlib.patches as mpatches
from matplotlib.colors import ListedColormap



FLOOD_COLORS = {
    -1: (0.7, 0.7, 0.7),   
    0:  (0.9, 0.85, 0.7),  
    1:  (0.0, 0.45, 0.85), 
}


def plot_prediction(
    image:      np.ndarray,       
    label:      Optional[np.ndarray],  
    pred:       np.ndarray,            
    chip_id:    str = "",
    rgb_bands:  Tuple[int, int, int] = (2, 1, 0),   
    save_path:  Optional[str] = None,
    show:       bool = True,
) -> plt.Figure:
   
    if pred.ndim == 3:
        pred_mask = pred.argmax(axis=0)
        pred_prob = pred[1]   
    else:
        pred_mask = pred.astype(np.int16)
        pred_prob = None

   
    if image.shape[0] >= 3:
        r, g, b = rgb_bands
        rgb = np.stack([image[r], image[g], image[b]], axis=-1)
        
        for i in range(3):
            ch = rgb[:, :, i]
            lo, hi = np.percentile(ch, 2), np.percentile(ch, 98)
            rgb[:, :, i] = np.clip((ch - lo) / (hi - lo + 1e-8), 0, 1)
    elif image.shape[0] == 2:
        
        vv = image[0]; vh = image[1]
        gray = (vv - vv.min()) / (vv.max() - vv.min() + 1e-8)
        rgb = np.stack([gray, gray, gray], axis=-1)
    else:
        rgb = None

   
    def colorize(mask: np.ndarray) -> np.ndarray:
        H, W = mask.shape
        out  = np.ones((H, W, 3), dtype=np.float32) * 0.5
        for val, color in FLOOD_COLORS.items():
            out[mask == val] = color
        return out


    has_label = label is not None
    has_prob  = pred_prob is not None
    ncols = 2 + has_label + has_prob
    fig, axes = plt.subplots(1, ncols, figsize=(5 * ncols, 5))
    if ncols == 1:
        axes = [axes]

    ax_idx = 0


    if rgb is not None:
        axes[ax_idx].imshow(rgb)
        axes[ax_idx].set_title("Input Image\n(RGB / SAR composite)")
        ax_idx += 1

    if has_label:
        axes[ax_idx].imshow(colorize(label))
        axes[ax_idx].set_title("Ground Truth")
        ax_idx += 1


    axes[ax_idx].imshow(colorize(pred_mask))
    axes[ax_idx].set_title("Prediction")
    ax_idx += 1


    if has_prob:
        im = axes[ax_idx].imshow(pred_prob, cmap="Blues", vmin=0, vmax=1)
        plt.colorbar(im, ax=axes[ax_idx], fraction=0.046, pad=0.04)
        axes[ax_idx].set_title("Flood Probability")
        ax_idx += 1


    legend_patches = [
        mpatches.Patch(color=FLOOD_COLORS[-1], label="Cloud/No Data"),
        mpatches.Patch(color=FLOOD_COLORS[0],  label="No Water"),
        mpatches.Patch(color=FLOOD_COLORS[1],  label="Flood Water"),
    ]
    fig.legend(handles=legend_patches, loc="lower center", ncol=3,
               fontsize=10, bbox_to_anchor=(0.5, -0.02))

    title = f"Flood Detection: {chip_id}" if chip_id else "Flood Detection"
    if has_label and pred.ndim <= 2:
   
        valid = label != -1
        intersection = ((pred_mask == 1) & (label == 1) & valid).sum()
        union        = ((pred_mask == 1) | (label == 1)) & valid
        iou = intersection / union.sum() if union.sum() > 0 else 0
        title += f"\nFlood IoU: {iou*100:.1f}%"

    fig.suptitle(title, fontsize=13, fontweight="bold")
    plt.tight_layout()

    if save_path:
        Path(save_path).parent.mkdir(parents=True, exist_ok=True)
        plt.savefig(save_path, bbox_inches="tight", dpi=150)
        print(f"  Saved: {save_path}")

    if show:
        plt.show()

    return fig


def plot_training_history(
    history_path: str,
    save_path:    Optional[str] = None,
    show:         bool = True,
) -> plt.Figure:
    """
    Plot training/validation loss and mIoU curves from history JSON.
    """
    import json
    with open(history_path) as f:
        history = json.load(f)

    epochs     = [h["epoch"]            for h in history]
    train_loss = [h["train"].get("loss", 0) for h in history]
    val_loss   = [h["val"].get("loss", 0)   for h in history]
    train_miou = [h["train"].get("mIoU", 0) for h in history]
    val_miou   = [h["val"].get("mIoU", 0)   for h in history]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 4))

    # Loss
    ax1.plot(epochs, train_loss, "b-o", label="Train", markersize=3)
    ax1.plot(epochs, val_loss,   "r-o", label="Val",   markersize=3)
    ax1.set_xlabel("Epoch")
    ax1.set_ylabel("Loss")
    ax1.set_title("Training / Validation Loss")
    ax1.legend()
    ax1.grid(True, alpha=0.3)


    ax2.plot(epochs, [m * 100 for m in train_miou], "b-o", label="Train", markersize=3)
    ax2.plot(epochs, [m * 100 for m in val_miou],   "r-o", label="Val",   markersize=3)
    best_val_epoch = epochs[np.argmax(val_miou)]
    best_val_miou  = max(val_miou)
    ax2.axvline(best_val_epoch, color="green", linestyle="--", alpha=0.5)
    ax2.text(best_val_epoch + 0.5, best_val_miou * 95,
             f"Best: {best_val_miou*100:.1f}%", color="green", fontsize=9)
    ax2.set_xlabel("Epoch")
    ax2.set_ylabel("mIoU (%)")
    ax2.set_title("Training / Validation mIoU")
    ax2.legend()
    ax2.grid(True, alpha=0.3)

    plt.tight_layout()

    if save_path:
        plt.savefig(save_path, bbox_inches="tight", dpi=150)
        print(f"  Saved: {save_path}")

    if show:
        plt.show()

    return fig


def visualize_batch(
    batch:      dict,
    predictions: np.ndarray,   
    n_show:     int = 4,
    model_type: str = "sen2",
    save_dir:   Optional[str] = None,
) -> None:

    n = min(n_show, len(batch["image"]))
    for i in range(n):
        image = batch["image"][i].numpy()
        label = batch["label"][i].numpy() if "label" in batch else None
        pred  = predictions[i]
        cid   = batch.get("chip_id", [f"chip_{i}"])[i]

        save_path = None
        if save_dir:
            save_path = str(Path(save_dir) / f"{cid}_pred.png")

        rgb_bands = (2, 1, 0) if model_type == "sen2" else (0, 0, 0)
        plot_prediction(image, label, pred,
                        chip_id=cid, rgb_bands=rgb_bands,
                        save_path=save_path, show=False)

    if save_dir:
        print(f"Saved {n} prediction visualizations to {save_dir}")
    plt.show()