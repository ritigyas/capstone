from pathlib import Path
import numpy as np
import matplotlib.pyplot as plt
from matplotlib.colors import ListedColormap
from PIL import Image
import rasterio
from rasterio.enums import Resampling

ROOT = Path(__file__).resolve().parent.parent
PRED = ROOT / "punjab_results" / "01_Raw_Prediction_GeoTIFF"
OUT = ROOT / "outputs" / "publication_results"
NRSC = ROOT / "outputs" / "nrsc_reference_render" / "nrsc-1.png"
FILES = {
    ("Amritsar", "U-Net"): PRED / "Amritsar_UNet_S1_prediction.tif",
    ("Amritsar", "Prithvi"): PRED / "Amritsar_Prithvi_S2_prediction.tif",
    ("Gurdaspur", "U-Net"): PRED / "Gurdaspur_UNet_S1_prediction.tif",
    ("Gurdaspur", "Prithvi"): PRED / "Gurdaspur_Prithvi_S2_prediction.tif",
}


def read_mask(path, max_side=1800):
    with rasterio.open(path) as src:
        scale = min(1.0, max_side / max(src.height, src.width))
        shape = (max(1, round(src.height * scale)), max(1, round(src.width * scale)))
        a = src.read(1, out_shape=shape, resampling=Resampling.nearest)
        valid = np.ones(shape, dtype=bool)  # Raw prediction files are binary; 0 is dry, not nodata.
        return (a > 0) & valid, valid


def style(ax, title):
    ax.set_title(title, fontsize=12, weight="bold", pad=8)
    ax.set_xticks([]); ax.set_yticks([])
    for spine in ax.spines.values():
        spine.set_color("#cbd5e1"); spine.set_linewidth(0.8)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    missing = [p for p in [NRSC, *FILES.values()] if not p.is_file()]
    if missing:
        raise FileNotFoundError("Missing required input(s): " + ", ".join(map(str, missing)))
    fig = plt.figure(figsize=(16, 10), facecolor="white")
    gs = fig.add_gridspec(2, 3, width_ratios=[1.0, 1, 1], wspace=0.18, hspace=0.24)
    ax_ref = fig.add_subplot(gs[:, 0])
    ax_ref.imshow(Image.open(NRSC).convert("RGB"))
    style(ax_ref, "Official NRSC–ISRO reference map")
    ax_ref.text(0.5, -0.025, "Map 2025/FL/PB/5/31082025 · RISAT-1A MRS · 31 Aug 2025\nSource page shown as provided; not georeferenced to prediction grids.", transform=ax_ref.transAxes, ha="center", va="top", fontsize=8, color="#475569")
    for row, district in enumerate(("Amritsar", "Gurdaspur")):
        for col, model in enumerate(("U-Net", "Prithvi"), start=1):
            ax = fig.add_subplot(gs[row, col])
            mask, valid = read_mask(FILES[(district, model)])
            ax.imshow(np.ma.masked_where(~valid, mask), cmap=ListedColormap(["#f1f5f9", "#e53935"]), vmin=0, vmax=1, interpolation="nearest")
            style(ax, f"{district} · {model} prediction")
    fig.suptitle("Punjab 2025: Model Predictions and Independent NRSC–ISRO Reference", fontsize=17, weight="bold", y=0.98)
    fig.text(0.5, 0.025, "Red = predicted flood · pale gray = predicted non-flood · prediction panels use each source GeoTIFF grid. Qualitative visual comparison only.", ha="center", fontsize=9, color="#475569")
    fig.savefig(OUT / "punjab_reference_comparison.png", dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    cmap = ListedColormap(["#f1f5f9", "#f59e0b", "#2563eb", "#16a34a"])
    fig, axes = plt.subplots(1, 2, figsize=(13, 6), facecolor="white")
    for ax, district in zip(axes, ("Amritsar", "Gurdaspur")):
        unet, uv = read_mask(FILES[(district, "U-Net")]); prithvi, pv = read_mask(FILES[(district, "Prithvi")])
        if unet.shape != prithvi.shape:
            raise ValueError(f"{district}: paired rasters differ in shape; pixel overlap is unsafe")
        valid = uv & pv
        categories = np.zeros(unet.shape, dtype=np.uint8)
        categories[unet & ~prithvi] = 1; categories[~unet & prithvi] = 2; categories[unet & prithvi] = 3
        ax.imshow(np.ma.masked_where(~valid, categories), cmap=cmap, vmin=0, vmax=3, interpolation="nearest")
        style(ax, district)
    fig.suptitle("U-Net and Prithvi Spatial Agreement", fontsize=17, weight="bold", y=0.96)
    handles = [plt.Line2D([0], [0], marker="s", linestyle="", color="#f1f5f9", markeredgecolor="#94a3b8", label="Neither predicted flooded"), plt.Line2D([0], [0], marker="s", linestyle="", color="#f59e0b", label="U-Net only"), plt.Line2D([0], [0], marker="s", linestyle="", color="#2563eb", label="Prithvi only"), plt.Line2D([0], [0], marker="s", linestyle="", color="#16a34a", label="Common prediction")]
    fig.legend(handles=handles, loc="lower center", ncol=4, frameon=False, bbox_to_anchor=(0.5, 0.06))
    fig.text(0.5, 0.015, "Computed pixelwise from paired prediction GeoTIFFs on shared district grids. Colors show prediction overlap, not validation accuracy.", ha="center", fontsize=9, color="#475569")
    fig.subplots_adjust(top=0.86, bottom=0.20, left=0.04, right=0.98, wspace=0.10)
    fig.savefig(OUT / "intermodel_spatial_agreement.png", dpi=180, bbox_inches="tight", facecolor="white")
    plt.close(fig)
    print(OUT / "punjab_reference_comparison.png")
    print(OUT / "intermodel_spatial_agreement.png")

if __name__ == "__main__": main()

