"""Compare estimated residential exposure with reported district impacts."""

import json
from pathlib import Path

from django.conf import settings

REPORT_PATH = Path("data/punjab_model_evaluation.json")


def benchmark_gap(estimate, reported):
    if estimate is None:
        return None
    difference = estimate - reported
    return {
        "people": difference,
        "percent": 100 * difference / reported if reported else None,
    }


def district_evaluation(code, references, models):
    benchmarks = []
    for row in references:
        if row["district_code"] != code or row["metric"] != "People affected" or row["role"] != "benchmark":
            continue
        reported = int(row["value"])
        benchmarks.append({
            "reported": reported,
            "date": row["as_of"],
            "source": row["source"],
            "url": row["url"],
            "models": {
                entry["model"]: {
                    "nearby_500m": benchmark_gap(entry.get("residents_in_or_near_flooding"), reported),
                    "full": benchmark_gap((entry["population"] or {}).get("people"), reported),
                    "screened": benchmark_gap((entry["population"] or {}).get("screened_people"), reported),
                }
                for entry in models
            },
        })
    if not benchmarks:
        return None

    try:
        with (settings.BASE_DIR / REPORT_PATH).open(encoding="utf-8") as source:
            diagnostics = json.load(source)
    except FileNotFoundError:
        diagnostics = {}

    calibration = []
    for path in sorted((settings.BASE_DIR / "data/model_calibration").glob("*.json")):
        calibration.append(json.loads(path.read_text(encoding="utf-8")))

    return {
        "calibration": calibration,
        "benchmarks": sorted(benchmarks, key=lambda item: item["date"], reverse=True),
        "footprint": diagnostics.get("districts", {}).get(code),
        "held_out": diagnostics.get("held_out"),
    }
