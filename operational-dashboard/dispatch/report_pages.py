"""District comparison and accuracy pages and their read-only API."""

import csv
import json

from django.conf import settings
from django.shortcuts import get_object_or_404, render
from rest_framework.decorators import api_view
from rest_framework.response import Response

from dispatch.models import District, FloodEvent
from dispatch.services.evaluation import district_evaluation
from dispatch.services.event_assessment import load_event_assessment
from dispatch.services.assessment import load_reference
from dispatch.services.population_comparison import comparison, raw_profile, reference_comparison

DISTRICT_CODES = ("ASR2025", "GSP2025")
MODEL_NAMES = {"unet_sar": "U-Net", "prithvi_optical": "Prithvi"}

ARTIFACT_GEOMETRIES = ("observed_geojson", "additions_geojson")


def inference_smoke_test():
    path = settings.BASE_DIR / "outputs/research/inference-audit-v1/split_diagnostic.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None


def comparison_inputs(district):
    with (settings.BASE_DIR / "data/punjab_2025_reference.csv").open(encoding="utf-8-sig", newline="") as source:
        references = [row for row in csv.DictReader(source) if row["district_code"] in {district.code, "PUNJAB"}]

    models = []
    for code in MODEL_NAMES:
        event = FloodEvent.objects.filter(district=district, source_model=code).order_by(
            "-ingested_at", "-pk",
        ).values("pk", "flood_extent_km2", "data_notes__population").first()
        if event is not None:
            population = event["data_notes__population"]
            models.append({
                "model": code,
                "area_km2": event["flood_extent_km2"],
                "population": population if isinstance(population, dict) else None,
                "residents_in_or_near_flooding": raw_profile(event["pk"], district.code, code).get("residents"),
            })
    return references, models


def report_data(district):
    references, models = comparison_inputs(district)
    reference = load_reference(district.code)
    if reference:
        models.append({"model": "reference", "area_km2": reference["flood_event"]["flood_extent_km2"],
                       "population": reference["flood_event"]["data_notes"].get("population"),
                       "residents_in_or_near_flooding": reference_comparison(district.code, reference)["residents"]})
    evaluation = district_evaluation(district.code, references, models) or {}
    assessment = load_event_assessment(district.code) or {}
    return {
        "district": {"id": district.pk, "code": district.code, "name": district.name},
        "models": models,
        "population_comparison": [comparison(district.code, row["residents_in_or_near_flooding"], row["model"])
                                  for row in models],
        "benchmarks": evaluation.get("benchmarks", []),
        "references": references,
        "event_assessment": {
            key: value for key, value in assessment.items()
            if key not in (*ARTIFACT_GEOMETRIES, "holdout")
        },
        "accuracy": {
            "held_out": evaluation.get("held_out"),
            "calibration": evaluation.get("calibration", []),
            "model_agreement": evaluation.get("footprint"),
            "satellite_check": assessment.get("holdout"),
        },
    }


@api_view(["GET"])
def model_comparison_api(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    return Response(report_data(district))


@api_view(["GET"])
def model_accuracy_api(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    data = report_data(district)
    return Response({"district": data["district"], **data["accuracy"], "inference_smoke_test": inference_smoke_test(),
                     "population_comparison": data["population_comparison"]})


def count(value):
    return "Unavailable" if value is None else f"{value:,}"


def percent(ratio):
    return "Unavailable" if ratio is None else f"{ratio:.2%}"


def gap_label(gap):
    if gap is None:
        return "Unavailable"
    difference = gap["people"]
    if not difference:
        return "Same count"
    direction = "fewer" if difference < 0 else "more"
    share = gap["percent"]
    suffix = f" ({abs(share):.1f}%)" if share is not None else ""
    return f"{abs(difference):,} {direction}{suffix}"


def population_rows(data, benchmark):
    for entry in data["models"]:
        population = entry["population"] or {}
        gaps = (benchmark or {}).get("models", {}).get(entry["model"], {})
        yield {
            "name": MODEL_NAMES.get(entry["model"], "Reference-assisted"),
            "estimated": count(entry["residents_in_or_near_flooding"]),
            "gap": gap_label(gaps.get("nearby_500m")),
            "screened": count(population.get("screened_people")),
            "screened_gap": gap_label(gaps.get("screened")),
        }


def accuracy_rows(data):
    accuracy = data["accuracy"]
    test = accuracy["held_out"] or {}
    calibrations = {item["model"]: item for item in accuracy["calibration"]}
    for code, name in MODEL_NAMES.items():
        metrics = test.get("models", {}).get(code)
        calibration = calibrations.get("unet" if code == "unet_sar" else "prithvi")
        if not metrics and not calibration:
            continue
        baseline = calibration["test_baseline"] if calibration else metrics
        selected = calibration["test_selected"] if calibration else metrics
        yield {
            "name": name,
            "baseline_iou": percent(baseline["flood_iou"]),
            "iou": percent(selected["flood_iou"]),
            "recall": percent(selected["flood_recall"]),
            "precision": percent(selected["flood_precision"]),
            "f1": percent(selected["flood_f1"]),
            "false_positives": count(selected.get("FP")),
            "baseline_false_positives": count(baseline.get("FP")),
            "threshold": f'{calibration["selected_threshold"]:.2f}' if calibration else "Unavailable",
        }


def report_page(request, page):
    districts = list(District.objects.filter(code__in=DISTRICT_CODES).only("id", "name", "code").order_by("name"))
    selected = request.GET.get("district")
    district = next((item for item in districts if str(item.pk) == selected), districts[0] if districts else None)
    context = {"page": page, "districts": districts, "district": district}
    if district is None:
        return render(request, "dispatch/report.html", context)

    data = report_data(district)
    benchmarks = data["benchmarks"]
    date = request.GET.get("date")
    benchmark = next((row for row in benchmarks if row["date"] == date), benchmarks[0] if benchmarks else None)
    distance = request.GET.get("distance", "500")
    if distance not in {"100", "250", "500"}:
        distance = "500"
    assessment = data["event_assessment"]
    satellite_check = data["accuracy"]["satellite_check"] or {}
    satellite_names = {**MODEL_NAMES, "prior_nrsc": "Earlier NRSC maps", "assisted_prior": "Earlier NRSC maps + nearby model predictions"}
    agreement = data["accuracy"]["model_agreement"] or {}
    context.update({
        "benchmarks": benchmarks, "benchmark": benchmark,
        "reported": count(benchmark["reported"] if benchmark else None),
        "rows": list(population_rows(data, benchmark)),
        "references": [{**row, "display": count(int(row["value"])) if row["value"] else ""} for row in data["references"]],
        "nearby": count(assessment.get("nearby", {}).get(distance)),
        "direct": count(assessment.get("direct")),
        "assisted": count(assessment.get("assisted")),
        "has_assessment": bool(assessment),
        "distance": distance,
        "held_out_chips": (data["accuracy"]["held_out"] or {}).get("chips"),
        "accuracy_rows": list(accuracy_rows(data)),
        "inference_smoke": [
            {"model": "U-Net" if key == "unet" else "Prithvi", "threshold": row["threshold"],
             "iou": percent(row["flood_iou"])}
            for key, rows in ((inference_smoke_test() or {}).get("models", {})).items() for row in rows
        ] if page == "accuracy" else [],
        "satellite_rows": [
            {"name": satellite_names[key], "captured": percent(row["mapped_flood_recovered"]),
             "overlap": percent(row["positive_iou"])}
            for key, row in satellite_check.get("models", {}).items()
        ],
        "satellite_date": (satellite_check.get("date") or "").split("T")[0],
        "agreement": percent(agreement["model_iou"]) if agreement.get("model_iou") is not None else None,
        "nrsc_source": assessment.get("source_url"),

    })
    return render(request, "dispatch/report.html", context)
