"""Serve the versioned research release and read-only planning scenarios."""

import json
import math
from pathlib import Path

from django.conf import settings
from django.http import FileResponse, Http404
from django.shortcuts import get_object_or_404, render
from rasterio.warp import transform_geom
from rest_framework.decorators import api_view
from rest_framework.response import Response
from shapely.geometry import shape

from dispatch.models import District
from dispatch.report_pages import DISTRICT_CODES, MODEL_NAMES, count, population_rows, report_data
from dispatch.services.assessment import load_reference, verified_quality
from dispatch.services.relief_planning import reference_dispatch_inputs, reference_relief_summary
from dispatch.services.population_comparison import band_total, comparison, raw_profile, reference_comparison


def selected_model(request, default="unet_sar"):
    value = request.GET.get("model", default)
    return value if value in {*MODEL_NAMES, "reference"} else default


def reference_planning(district):
    product = load_reference(district.code)
    if product is None:
        return None
    relief, inputs = product["relief"], product["dispatch_inputs"]
    if "population_impact" in product:
        relief, zone_water = reference_relief_summary(product)
        inputs = reference_dispatch_inputs(inputs, zone_water)
    return {
        "district": district.name, "model": "reference", "source_label": product["source_label"],
        "modeled_residents_exposed": product["flood_event"]["data_notes"]["population"]["people"],
        "population_comparison": reference_comparison(district.code, product),
        "reference_relief": relief, "dispatch_inputs": inputs,
        "modeled_road_intersections": product["road_access"]["blocked_count"],
        "confirmed_closure_count": None, "operational_road_graph_loaded": False,
        "water_standard": product["reference_profile"]["relief"]["standard"],
        "zones": [{"name": zone["name"], "modeled_residential_exposure": zone["population_affected"],
                   "residents_in_or_near_flooding": band_total(zone.get("population_bands", [])),
                   "mean_depth_proxy_m": zone["mean_depth_m"],
                   "access": "modeled_approach_found" if str(zone["id"]) in product["road_access"]["routes"]
                   else "no_approach_found_in_scenario"} for zone in product["clusters"]],
    }


def release_data(district):
    location = Path(settings.PRECISION_RELIEF_RESEARCH_RELEASE)
    try:
        with (location / "summary.json").open(encoding="utf-8") as source:
            summary = json.load(source).get(district.code)
    except FileNotFoundError:
        return None
    if summary is None:
        return None

    geometry = district.boundary_geojson.get("geometry", district.boundary_geojson)
    area = shape(transform_geom("EPSG:4326", summary["grid"]["crs"], geometry)).area / 1_000_000
    alerts = []
    for model, name in MODEL_NAMES.items():
        stats = summary["positive_footprint_agreement"][model]
        area_share = stats["prediction_km2"] / area if area else None
        population_share = (summary["exposure_people"][model] / summary["exposure_people"]["district_total"]
                            if summary["exposure_people"]["district_total"] else None)
        if (area_share is not None and area_share > 0.5) or (population_share is not None and population_share > 0.5):
            alerts.append({"model": model, "label": name, "flood_area_share": area_share,
                           "residential_exposure_share": population_share,
                           "reason": "Flood area or residential exposure exceeds 50% of the district."})
    exposed_depth_fields = {"depth_m", "shoreline_support_p95_m", "zero_depth_pixels",
                            "negative_depth_pixels_clipped", "independently_validated", "validity_assumption"}
    public_depths = {
        model: {key: value for key, value in item.items() if key in exposed_depth_fields}
        for model, item in summary["depth_proxies"].items()
    }
    return {"release_id": location.name, "district_code": district.code, **summary,
            "depth_proxies": public_depths,
            "anomaly_flags": alerts, "historical_acquisition_known": False, "depth_validated": False}


def planning_data(district, model):
    if model == "reference":
        return reference_planning(district)
    event = district.flood_events.filter(source_model=model).only(
        "data_notes", "captured_at", "source_model",
    ).order_by("-ingested_at", "-pk").first()
    if event is None:
        return None
    population = event.data_notes.get("population")
    direct = population.get("people") if isinstance(population, dict) else None
    profile = raw_profile(event.pk, district.code, model)
    residents = profile.get("residents")
    simulated_access = event.data_notes.get("road_access")
    scenarios = []
    # Illustrative fractions of modeled exposure for sensitivity, not demand estimates from a census.
    for name, share in (("Low", 0.25), ("Medium", 0.5), ("High", 1)):
        people = math.ceil(residents * share) if residents is not None else None
        scenarios.append({"name": name, "modeled_share": share, "people": people,
                          "household_water_litres_per_day": people * 15 if people is not None else None})
    accessible = (simulated_access or {}).get("routes", {})
    zones = []
    for cluster in event.clusters.only("name", "population_affected", "mean_depth_m"):
        exposed = profile.get("clusters", {}).get(str(cluster.pk))
        depth = cluster.mean_depth_m
        zones.append({"name": cluster.name, "modeled_residential_exposure": cluster.population_affected if direct is not None else None,
                      "residents_in_or_near_flooding": exposed,
                      "mean_depth_proxy_m": depth,
                      "population_depth_review_score": round(exposed * depth, 2) if exposed is not None and depth is not None else None,
                      "confidence": "unverified",
                      "access": ("modeled_approach_found" if str(cluster.pk) in accessible else
                                 "no_approach_found_in_scenario" if simulated_access else "unknown")})
    zones.sort(key=lambda row: row["population_depth_review_score"] or 0, reverse=True)
    residents_without_approach = (sum(row["residents_in_or_near_flooding"] or 0 for row in zones
                                      if row["access"] == "no_approach_found_in_scenario")
                                  if residents is not None and simulated_access else None)
    road_graph_loaded = district.road_edges.exists()
    return {"district": district.name, "model": model, "acquired_at": event.captured_at,
            "modeled_residents_exposed": direct, "population_comparison": comparison(district.code, residents, model),
            "scenarios": scenarios, "zones": zones,
            "water_litres_per_person_per_day": 15, "water_standard": "https://spherestandards.org/handbook/",
            "modeled_road_intersections": (simulated_access or {}).get("blocked_count"),
            "modeled_cluster_residents_without_approach": residents_without_approach,
            "confirmed_closure_count": None, "operational_road_graph_loaded": road_graph_loaded,
            "depot_count": district.sabs.filter(is_active=True, nearest_road_node_osm_id__isnull=False).count(),
            "available_vehicles": sum(site.vehicles.filter(is_available=True).count() for site in district.sabs.filter(is_active=True)),
            "meaning": "Historical planning scenarios. Confirm demand, access, stock and vehicle assignments in the field."}


@api_view(["GET"])
def research_api(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    data = release_data(district)
    if data is None:
        return Response({"detail": "No completed research release for the district."}, status=404)
    return Response({**data, "population_comparison": report_data(district)["population_comparison"]})


@api_view(["GET"])
def planning_api(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    data = planning_data(district, selected_model(request, "reference"))
    if data is None:
        return Response({"detail": "No model data for the district."}, status=404)
    return Response(data)


def research_overlay(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    path = Path(settings.PRECISION_RELIEF_RESEARCH_RELEASE) / district.code / "nrsc_comparison.png"
    try:
        return FileResponse(path.open("rb"), content_type="image/png")
    except FileNotFoundError as exc:
        raise Http404("Research overlay unavailable.") from exc


def research_page(request, page):
    districts = list(District.objects.filter(code__in=DISTRICT_CODES).order_by("name"))
    district = next((item for item in districts if str(item.pk) == request.GET.get("district")),
                    districts[0] if districts else None)
    context = {"page": page, "districts": districts, "district": district,
               "model": selected_model(request, "reference"), "models": {"reference": "Reference-Assisted Assessment", **MODEL_NAMES}}
    if district and page == "research":
        data = release_data(district)
        if data:
            names = {**MODEL_NAMES, "union": "Union of models", "intersection": "Intersection of models",
                     "earlier_nrsc": "Earlier NRSC observations", "earlier_nrsc_assisted": "Earlier observations plus nearby model water"}
            operational = load_reference(district.code) or {}
            population_report = report_data(district)
            latest_benchmark = next(iter(population_report["benchmarks"]), None)
            comparisons = operational.get("experimental_comparisons", {}).get("results", {})
            context.update({
                "quality_checks": verified_quality(district.code).values(),
                "fusion_trials": [{"name": name.replace("_", " "), "iou": f"{result['positive_footprint_iou']:.2%}"}
                                  for name, result in comparisons.items() if result["positive_footprint_iou"] is not None],
                "release": data,
                "spatial": [{"name": names[method], **row,
                             "recovery_percent": f"{row['reference_water_recovered']:.2%}" if row["reference_water_recovered"] is not None else "Unavailable",
                             "overlap_percent": f"{row['positive_footprint_iou']:.2%}" if row["positive_footprint_iou"] is not None else "Unavailable"}
                            for method, row in data["positive_footprint_agreement"].items()],
                "population": {key: count(value) for key, value in data["exposure_people"].items()},
                "population_rows": list(population_rows(population_report, latest_benchmark)),
            })
    elif district:
        data = planning_data(district, context["model"])
        if data:
            context["nearby_population"] = count(data["population_comparison"]["residents"])
            reference_relief = data.get("reference_relief")
            if reference_relief:
                context["reference_water"] = count(reference_relief["water_litres"])
            context.update({"planning": data, "scenarios": [
                {**item, "people": count(item["people"]), "water": count(item["household_water_litres_per_day"])}
                for item in data.get("scenarios", [])
            ]})
    return render(request, "dispatch/research.html", context)
