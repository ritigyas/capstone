from pathlib import Path
import csv
import json

import matplotlib.pyplot as plt
import numpy as np


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "presentation_evidence"

# Values are transcribed from source material, then scored by this script.
# The score is explicitly a partial-evidence priority model, not a replacement
# for the complete raster/road pipeline.
DISTRICTS = [
    {
        "district": "Gurdaspur",
        "affected_population": 145000,
        "population_density_2011_per_km2": 872,
        "flood_inundation_confirmed": 1.0,
        "road_disruption_confirmed": 1.0,
        "source_note": "329 villages and 1.45 lakh people affected; NRSC inundation mapping covers the district.",
    },
    {
        "district": "Amritsar",
        "affected_population": 136000,
        "population_density_2011_per_km2": 932,
        "flood_inundation_confirmed": 1.0,
        "road_disruption_confirmed": 1.0,
        "source_note": "1.36 lakh people affected; NRSC inundation mapping covers the district.",
    },
]

SOURCES = {
    "impact_report": "Sphere India, Secondary Data Analysis Report: Punjab Flood 2025, 8 Sep 2025, pp. 9-10.",
    "inundation_map": "NRSC/ISRO flood inundation map, Punjab, 31 Aug 2025 (RISAT-1A MRS), Map 2025/FL/PB/5/31082025.",
    "density": "Census 2011 district population/area values: Amritsar 932 persons/km2; Gurdaspur 872 persons/km2.",
    "method": "Available-feature score uses project weights for population (0.25), density (0.10), severity/inundation confirmation (0.20), and road disruption (0.10), then renormalises by 0.65. Expansion rate, isolation, and metric depth are excluded because public source inputs were not available at district-cluster resolution.",
}


def normalize(value, upper):
    return min(max(value / upper, 0.0), 1.0)


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    for row in DISTRICTS:
        row["population_score"] = normalize(row["affected_population"], 150000)
        row["density_score"] = normalize(row["population_density_2011_per_km2"], 1000)
        weighted = (
            0.25 * row["population_score"]
            + 0.10 * row["density_score"]
            + 0.20 * row["flood_inundation_confirmed"]
            + 0.10 * row["road_disruption_confirmed"]
        )
        row["priority_score_partial"] = round(weighted / 0.65, 3)
        row["priority_level_partial"] = "CRITICAL" if row["priority_score_partial"] >= 0.75 else "HIGH"

    DISTRICTS.sort(key=lambda row: row["priority_score_partial"], reverse=True)
    with (OUT / "punjab_2025_district_priority_partial.csv").open("w", newline="") as stream:
        fields = ["district", "affected_population", "population_density_2011_per_km2", "flood_inundation_confirmed", "road_disruption_confirmed", "priority_score_partial", "priority_level_partial", "source_note"]
        writer = csv.DictWriter(stream, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(DISTRICTS)
    (OUT / "punjab_2025_district_priority_sources.json").write_text(json.dumps(SOURCES, indent=2))

    names = [r["district"] for r in DISTRICTS]
    scores = [r["priority_score_partial"] for r in DISTRICTS]
    affected = [r["affected_population"] for r in DISTRICTS]
    density = [r["population_density_2011_per_km2"] for r in DISTRICTS]
    fig, (left, right) = plt.subplots(1, 2, figsize=(13.2, 6), gridspec_kw={"width_ratios": [1.05, 1]})
    bars = left.bar(names, scores, color=["#b71c1c", "#d32f2f"], width=0.55)
    left.axhline(0.75, color="#555555", linewidth=1, linestyle="--")
    left.text(1.42, 0.76, "Critical threshold", ha="right", fontsize=9)
    left.set_ylim(0, 1.1)
    left.set_ylabel("Partial-evidence priority score (0-1)")
    left.set_title("Priority result")
    for bar, score in zip(bars, scores):
        left.text(bar.get_x() + bar.get_width() / 2, score + 0.035, f"{score:.3f}\nCRITICAL", ha="center", fontweight="bold")

    right.axis("off")
    data = [[r["district"], f'{r["affected_population"]:,}', f'{r["population_density_2011_per_km2"]:,}', "Confirmed", "Confirmed"] for r in DISTRICTS]
    table = right.table(cellText=data, colLabels=["District", "Affected\npopulation", "Density\n(/km2)", "Flood\nmap", "Road\ndisruption"], cellLoc="center", loc="center")
    table.auto_set_font_size(False)
    table.set_fontsize(9.5)
    table.scale(1.2, 1.85)
    right.set_title("Publicly reported inputs", pad=10)

    fig.suptitle("Punjab Flood 2025: District-Level Priority Demonstration", fontsize=16, fontweight="bold")
    fig.text(0.5, 0.025, "Partial-evidence score: uses reported population, density, official inundation confirmation, and reported road disruption. Metric depth, expansion, and cluster isolation require georeferenced raster/road inputs and are excluded.", ha="center", fontsize=8.5)
    fig.tight_layout(rect=(0, 0.07, 1, 0.92))
    fig.savefig(OUT / "punjab_2025_district_priority_partial.png", dpi=190, bbox_inches="tight")


if __name__ == "__main__":
    main()
