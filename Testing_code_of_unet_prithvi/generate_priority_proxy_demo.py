from pathlib import Path
import csv

import matplotlib.pyplot as plt
import numpy as np
from scipy import ndimage


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "presentation_evidence"
CHIP_ID = "India_900498"


def main():
    prediction = np.load(OUT / f"{CHIP_ID}_unet_prediction.npy")
    labels, component_count = ndimage.label(prediction == 1)
    component_sizes = np.bincount(labels.ravel())[1:]
    components = [(index + 1, int(size)) for index, size in enumerate(component_sizes) if size >= 100]
    components.sort(key=lambda item: item[1], reverse=True)
    components = components[:5]

    max_size = components[0][1]
    records = []
    for rank, (component_id, size) in enumerate(components, start=1):
        score = round(100 * size / max_size, 1)
        level = "Critical" if score >= 75 else "High" if score >= 50 else "Moderate" if score >= 25 else "Low"
        records.append({
            "cluster": f"C-{rank}",
            "component_id": component_id,
            "flood_pixels": size,
            "extent_priority_score": score,
            "provisional_level": level,
            "affected_population": "Not available in test dataset",
        })

    with (OUT / "objective2_cluster_priority_proxy.csv").open("w", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)

    fig, (ax_map, ax_table) = plt.subplots(1, 2, figsize=(13.5, 6.3), gridspec_kw={"width_ratios": [1.05, 1]})
    ax_map.imshow(prediction, cmap="Blues", vmin=0, vmax=1)
    colours = {"Critical": "#c62828", "High": "#ef6c00", "Moderate": "#f9a825", "Low": "#2e7d32"}
    for record in records:
        comp = labels == record["component_id"]
        ys, xs = np.where(comp)
        y, x = ys.mean(), xs.mean()
        ax_map.contour(comp, levels=[0.5], colors=[colours[record["provisional_level"]]], linewidths=1.6)
        ax_map.text(x, y, record["cluster"], ha="center", va="center", fontsize=9, fontweight="bold", color="black", bbox={"facecolor": "white", "edgecolor": "none", "alpha": 0.8, "pad": 1})
    ax_map.set_title("Stage 02: Connected Flood Clusters")
    ax_map.axis("off")

    ax_table.axis("off")
    table_data = [[r["cluster"], f'{r["flood_pixels"]:,}', f'{r["extent_priority_score"]:.1f}', r["provisional_level"]] for r in records]
    table = ax_table.table(cellText=table_data, colLabels=["Cluster", "Flood pixels", "Proxy score", "Provisional priority"], cellLoc="center", loc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(10)
    table.scale(1.25, 1.65)
    for row_index, record in enumerate(records, start=1):
        table[(row_index, 3)].set_facecolor(colours[record["provisional_level"]])
        table[(row_index, 3)].get_text().set_color("white")
    ax_table.set_title("Stage 03: Priority Result (Extent Fallback)")

    fig.suptitle("Flood Response Intelligence Pipeline | Objective-2 Diagnostic Run", fontweight="bold", fontsize=15)
    fig.text(0.5, 0.055, "RUN_ID: VAL-IND-900498  |  INPUT: India_900498_S1Hand.tif  |  MODEL: U-Net Sentinel-1 SAR  |  MASK: India_900498_unet_prediction.npy", ha="center", fontsize=8.5, family="monospace")
    fig.text(0.5, 0.025, "Fallback policy active: population, terrain, temporal, and road layers absent; priority is computed from detected flood extent only.", ha="center", fontsize=8.5)
    fig.tight_layout(rect=(0, 0.1, 1, 0.92))
    fig.savefig(OUT / "objective2_pipeline_diagnostic_run.png", dpi=180, bbox_inches="tight")
    print(f"Analysed {component_count} connected components; exported top {len(records)} clusters.")


if __name__ == "__main__":
    main()
