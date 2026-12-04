from pathlib import Path

import matplotlib.pyplot as plt


ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "outputs" / "presentation_evidence"


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    fig, ax = plt.subplots(figsize=(8.5, 5.5))
    values = [75, 25]
    labels = ["Completed\n75%", "Pending\n25%"]
    wedges, _, autotexts = ax.pie(
        values,
        labels=labels,
        autopct="%1.0f%%",
        startangle=90,
        counterclock=False,
        colors=["#2e7d32", "#f9a825"],
        wedgeprops={"edgecolor": "white", "linewidth": 2},
        textprops={"fontsize": 12},
    )
    for text in autotexts:
        text.set_color("white")
        text.set_fontweight("bold")
    ax.set_title("Current Project Progress", fontsize=18, fontweight="bold", pad=18)
    ax.text(0, 0, "75%\nComplete", ha="center", va="center", fontsize=18, fontweight="bold")
    fig.text(0.5, 0.035, "Completed: data integration, flood detection, impact/prioritisation and routing modules\nPending: dashboard deployment and Punjab end-to-end validation", ha="center", fontsize=9)
    fig.tight_layout(rect=(0, 0.1, 1, 1))
    fig.savefig(OUT / "project_progress_pie_chart.png", dpi=200, bbox_inches="tight")


if __name__ == "__main__":
    main()
