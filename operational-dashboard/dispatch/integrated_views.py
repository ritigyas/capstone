"""Five operational pages backed by a single district release."""

from functools import lru_cache
import json
import math
from pathlib import Path

from django.conf import settings
from django.http import HttpResponse, JsonResponse
from django.shortcuts import render
from django.urls import reverse
from django.views.decorators.gzip import gzip_page
from django.views.decorators.http import require_GET
from rasterio.errors import RasterioError
from pyproj import Transformer
from shapely.geometry import shape
from shapely.ops import transform
from shapely.strtree import STRtree

from dispatch.models import District
from dispatch.services.assessment import read_config
from dispatch.services.integrated_assessment import (
    ACCESS_LABELS, DEPTH_CLASSES, ROUTE_OBJECTIVES, assessment_for, compare_approach,
    depth_distribution, raster_cache_key, raster_paths, severity_image, stored_approach,
    version, zone_exposure,
)
from dispatch.services.relief_planning import commodity_manifest, demand_plan, dispatch_plan

PAGES = (
    ("flood", "Flood Intelligence", "command-dashboard-home"),
    ("population", "Population & Risk", "population-impact"),
    ("relief", "Relief Planning", "relief-demand"),
    ("routes", "Route Optimization", "route-optimization"),
    ("validation", "Validation & Sources", "integrated-validation"),
)
DISTRICT_CODES = ("ASR2025", "GSP2025")
WATER = ("drinking_water_l", "household_water_l")
BANDS = (0, 250, 500, 1000, 2000)
ASSUMPTIONS = (
    ("coverage", "Assistance coverage (%)", 25, 0, 100, 0.1),
    ("days", "Planning days", 1, 1, 30, 1),
    ("drinking", "Drinking water (L/person/day)", 3, 0, 50, 0.1),
    ("domestic", "Domestic water (L/person/day)", 12, 0, 100, 0.1),
    ("food", "Food (rations/person/day)", 1, 0, 10, 0.1),
    ("medical", "People per medical kit", 100, 1, 10000, 1),
    ("vehicles", "Trucks per depot", 3, 0, 20, 1),
    ("capacity", "Truck capacity (kg)", 3500, 1, 40000, 1),
)

SOURCES = (
    ("NRSC / ISRO flood observations", "Nine 2025 positive-inundation observations. Source grid varies. Analysis grid is 30 m.",
     "https://bhuvan-app1.nrsc.gov.in/disaster/usrtasks/flood/flood.php?uname=empty"),
    ("Sentinel-1 SAR · U-Net", "Archived VV/VH predictions for both districts. Event-scene acquisition metadata unavailable.",
     "https://dataspace.copernicus.eu/data-collections/copernicus-sentinel-missions/sentinel-1"),
    ("Sentinel-2 optical · Prithvi", "Archived optical predictions for both districts. Event-scene acquisition metadata unavailable.",
     "https://dataspace.copernicus.eu/data-collections/copernicus-sentinel-missions/sentinel-2"),
    ("JRC GHS-POP R2023A", "2025 population projection, native 100 m cells, clipped to each district.",
     "https://doi.org/10.2905/JRC.CXKEDRR"),
    ("Copernicus DEM GLO-30", "30 m digital surface model, vertical reference EGM2008.",
     "https://dataspace.copernicus.eu/sites/default/files/media/files/2024-06/geo1988-copernicusdem-spe-002_producthandbook_i5.0.pdf"),
    ("OpenStreetMap · Geofabrik Northern Zone", "In-district roads and mapped settlement locations from the 23 November 2026 extract.",
     "https://download.geofabrik.de/asia/india/northern-zone/index.html"),
    ("India Administrative Boundaries 2024", "District polygons for Amritsar and Gurdaspur.",
     "https://livingatlas.esri.in/server/rest/services/IAB2024/India_Administrative_Boundaries_2024/MapServer/2"),
)


def bounded_number(query, key, default, minimum, maximum, step=1):
    try:
        raw = query.get(key, default)
        value = int(raw) if step == 1 else float(raw)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError(f"Enter a valid value for {key.replace('_', ' ')}.") from exc
    if not minimum <= value <= maximum:
        raise ValueError(f"{key.replace('_', ' ').capitalize()} must be between {minimum} and {maximum}.")
    return value


def map_data(product):
    return {
        "boundary": product["district"]["boundary_geojson"],
        "flood": product["flood_event"]["mask_geojson"],
        "blocked": product["road_access"]["roads"]["blocked"],
        "major_roads": product["road_access"]["roads"]["major"],
        "zones": [{"id": zone["id"], "geometry": zone["geometry_geojson"], "name": f"Relief zone {zone['id']}",
                   "priority": zone["severity"]["priority"], "residents": zone_exposure(zone)}
                  for zone in product["clusters"]],
        "depots": product.get("planning_roads", {}).get("depots", []),
        "approaches": {"type": "FeatureCollection", "features": [
            {"type": "Feature", "geometry": row["route"]["geometry"], "properties": {}}
            for row in product["road_access"]["routes"].values()
        ]},
    }


def population_context(product, query):
    selected = bounded_number(query, "radius", 500, 0, 2000)
    if selected not in BANDS:
        raise ValueError("Choose a population distance shown in the selector.")
    impact = product["population_impact"]
    official = impact.get("official") or {}
    reported = official.get("people")
    bands = impact["bands"]
    total = max(1, *(row["cumulative"] for row in bands))
    selected_count = next((row["cumulative"] for row in bands if row["radius_m"] == selected), None)
    isolated = [zone for zone in product["clusters"] if zone["access"] == "potentially_isolated"]
    isolated_counts = [zone_exposure(zone, selected) for zone in isolated]
    isolated_population = sum(isolated_counts) if all(value is not None for value in isolated_counts) else None
    try:
        severity = depth_distribution(raster_cache_key(raster_paths(product["district"]["code"])))
    except (OSError, ValueError, RasterioError):
        severity = []
    comparison_max = max(1, selected_count or 0, reported or 0)
    return {
        "radius": selected, "radii": BANDS, "impact": impact, "exposure": selected_count,
        "reported": reported, "relative": 100 * abs(selected_count - reported) / reported if reported and selected_count is not None else None,
        "comparison": [{"label": "Estimated Population Exposure", "value": selected_count,
                        "width": 100 * (selected_count or 0) / comparison_max},
                       {"label": "Official affected population", "value": reported,
                        "width": 100 * (reported or 0) / comparison_max}],
        "isolated_population": isolated_population, "isolated_zones": len(isolated),
        "bands": [{**row, "width": 100 * row["cumulative"] / total} for row in bands],
        "depth": product["flood_event"]["depth_summary"]["depth_m"], "severity": severity,
        "settlements": settlement_rows(product),
    }


def settlement_rows(product):
    zones = product["clusters"]
    project = Transformer.from_crs("EPSG:4326", "EPSG:32643", always_xy=True).transform
    tree = STRtree([transform(project, shape(zone["geometry_geojson"])) for zone in zones])
    rows = []
    for row in product["population_impact"]["settlements"]["intersections"]:
        geometry = transform(project, shape(row["geometry_geojson"]))
        polygon = geometry.geom_type in {"Polygon", "MultiPolygon"}
        candidates = (tree.query(geometry, predicate="intersects") if polygon else
                      tree.query_nearest(geometry, max_distance=1000))
        priority = max((zones[int(index)]["severity"] for index in candidates), key=lambda item: item["score"], default={})
        rows.append({**row, "road_label": ACCESS_LABELS.get(row.get("access"), ACCESS_LABELS["unknown"]),
                     "relation": "Intersects mapped flooding" if row.get("flood_components") else "Nearby mapped flooding",
                     "method": "Mapped boundary" if polygon else "Approximate map point",
                     "priority": priority.get("priority")})
    return rows


def planning_defaults():
    config = read_config("operational_planning.json")
    commodity = config["commodities"]
    routing = config["routing"]
    return {
        "coverage": config["scenarios"]["low"]["support_share"] * 100, "days": 1,
        "drinking": commodity[WATER[0]]["per_person_day"], "domestic": commodity[WATER[1]]["per_person_day"],
        "food": commodity["food_rations"]["per_person_day"],
        "medical": commodity["medical_kits"]["people_per_kit"],
        "vehicles": routing["vehicles_per_depot"], "capacity": routing["vehicle_capacity_kg"],
    }, routing["stock_per_depot"], commodity


def planning_inputs(query, defaults, stock, commodity):
    basis = query.get("basis", "official")
    if basis not in {"official", "broader", "direct"}:
        raise ValueError("Choose an available population basis.")
    values = {key: bounded_number(query, key, defaults[key], low, high, step)
              for key, _, _, low, high, step in ASSUMPTIONS}
    adjusted_stock = {key: bounded_number(query, f"stock_{key}", default, 0, 10_000_000)
                      for key, default in stock.items()}
    fields = [{"key": key, "label": label, "value": values[key], "min": low, "max": high, "step": step}
              for key, label, _, low, high, step in ASSUMPTIONS]
    stock_fields = [{"key": f"stock_{key}", "label": f"{commodity[key]['name']} ({commodity[key]['unit']})",
                     "value": adjusted_stock[key]} for key in stock]
    return basis, values, adjusted_stock, fields, stock_fields


@lru_cache(maxsize=16)
def fleet_scenario(code, assessment_path, stamp, config_stamp, basis, values, stock):
    product = assessment_for(code)
    if product is None:
        raise ValueError("The integrated assessment is unavailable.")
    options = dict(values)
    rates = {WATER[0]: options["drinking"], WATER[1]: options["domestic"], "food_rations": options["food"]}
    plan = demand_plan(product, basis, "low", options["days"], support_share=options["coverage"] / 100,
                       rates=rates, medical_people_per_kit=options["medical"])
    resources = {"vehicles_per_depot": options["vehicles"], "vehicle_capacity_kg": options["capacity"],
                 "stock_per_depot": dict(stock)}
    return plan, dispatch_plan(product, plan, resources=resources)


def relief_context(product, query):
    defaults, stock, commodity = planning_defaults()
    basis, values, adjusted_stock, fields, stock_fields = planning_inputs(query, defaults, stock, commodity)
    release = Path(settings.PRECISION_RELIEF_REFERENCE_ASSESSMENT)
    code = product["district"]["code"]
    config_path = settings.BASE_DIR / "config/operational_planning.json"
    plan, fleet = fleet_scenario(code, str(release), (release / f"{code}.json.gz").stat().st_mtime_ns,
                                config_path.stat().st_mtime_ns, basis, tuple(values.items()), tuple(adjusted_stock.items()))
    commodities = plan["commodities"]
    daily = commodity_manifest(plan["beneficiaries"], 1, {"household_size": plan["household_size"],
                                                              "commodities": plan["commodity_specs"]})
    mass = sum(value * commodity[key]["kg_per_unit"] for key, value in commodities.items())
    served_mass = sum(value * commodity[key]["kg_per_unit"] for key, value in fleet["served"].items())
    dispatched_capacity = values["capacity"] * fleet["vehicle_count"]
    zone_rows = []
    for zone in product["clusters"]:
        key = zone["id"]
        required, assigned = plan["cluster_commodities"][key], fleet["assigned"][key]
        status = "No demand" if not any(required.values()) else (
            "Assigned" if required == assigned else "Partially assigned" if any(assigned.values()) else "Unassigned"
        )
        zone_rows.append({
            "id": key, "priority": zone["severity"]["priority"], "residents": zone_exposure(zone),
            "beneficiaries": plan["cluster_beneficiaries"][key],
            "water": sum(required[item] for item in WATER), "assigned": sum(assigned[item] for item in WATER),
            "other_resources": [{"label": spec["name"], "unit": spec["unit"], "required": required[item],
                                 "assigned": assigned[item]} for item, spec in commodity.items() if item not in WATER],
            "access": ACCESS_LABELS[zone["access"]], "status": status,
        })
    stock_rows = []
    for key, spec in commodity.items():
        total_stock = adjusted_stock[key] * len(fleet["depots"])
        stock_rows.append({"label": spec["name"], "unit": spec["unit"], "required": commodities[key],
                           "stock": total_stock, "stock_shortfall": max(0, commodities[key] - total_stock),
                           "assigned": fleet["served"][key], "unassigned": fleet["unserved"][key]})
    return {
        "basis": basis, "fields": fields, "stock_fields": stock_fields, "plan": plan, "fleet": fleet,
        "water": sum(commodities[key] for key in WATER),
        "daily_water": sum(daily[key] for key in WATER),
        "load_equivalents": math.ceil(mass / values["capacity"]),
        "utilization": (100 * served_mass / dispatched_capacity) if dispatched_capacity else None,
        "stock_rows": stock_rows, "zone_rows": zone_rows,
    }


def route_context(product, query):
    depots = product["planning_roads"]["depots"]
    zones = product["clusters"]
    road_extract = (settings.BASE_DIR / "data/roads/punjab_osm_segments.json.gz").is_file()
    if not road_extract:
        depots = [depot for depot in depots if depot["node"] == product["road_access"]["origin_node_id"]]
    modes = ROUTE_OBJECTIVES if road_extract else {"time": ROUTE_OBJECTIVES["time"]}
    context = {"depots": depots, "routes_available": bool(depots and zones), "zones": zones,
               "objective_choices": modes, "calculated": "zone" in query and "fleet" not in query}
    if context["calculated"] and context["routes_available"]:
        index = bounded_number(query, "depot", 0, 0, len(depots) - 1)
        zone_id = bounded_number(query, "zone", 0, 1, 1_000_000)
        objective = query.get("objective", "time")
        zone = next((row for row in zones if row["id"] == zone_id), None)
        if zone is None or objective not in modes:
            raise ValueError("Choose an available relief zone and route objective.")
        approach = compare_approach if road_extract else stored_approach
        route = approach(product, depots[index], zone, objective)
        context.update({"chosen_depot": index, "chosen_zone": zone_id, "objective": objective, "route": route})
    if "fleet" in query:
        scenario = relief_context(product, query)
        fleet = scenario["fleet"]
        specs = scenario["plan"]["commodity_specs"]
        context.update({"fleet": fleet, "fleet_geometry": [row["geometry"] for row in fleet["routes"]],
                        "fleet_rows": [
                            {**row, "minutes": row["total_time_s"] / 60,
                             "load": sum(amount * specs[key]["kg_per_unit"] for stop in row["stops"]
                                         for key, amount in stop["commodities"].items())}
                            for row in fleet["routes"]
                        ]})
    return context


def agreement(row):
    mapped, reference, shared = (row[key] for key in ("prediction_km2", "reference_km2", "intersection_km2"))
    union = mapped + reference - shared
    return {"mapped": mapped, "shared": shared,
            "precision": 100 * shared / mapped if mapped else None,
            "recall": 100 * shared / reference if reference else None,
            "iou": 100 * shared / union if union else None,
            "f1": 200 * shared / (mapped + reference) if mapped + reference else None}


def validation_context(product, district):
    try:
        summary_path = Path(settings.PRECISION_RELIEF_RESEARCH_RELEASE) / "summary.json"
        summary = json.loads(summary_path.read_text(encoding="utf-8"))[district.code]
    except (OSError, ValueError, KeyError):
        summary = {}
    results = summary.get("positive_footprint_agreement", {})
    labels = {"earlier_nrsc": "Earlier NRSC observations", "earlier_nrsc_assisted": "Earlier NRSC + supplementary model water"}
    comparison = [{"label": label, **agreement(results[key])} for key, label in labels.items() if key in results]
    differences = {}
    if len(comparison) == 2:
        differences = {key: comparison[1][key] - comparison[0][key]
                       for key in ("recall", "iou", "precision") if all(row[key] is not None for row in comparison)}
    observations = product["reference_profile"]["observation_times"]
    official = product["population_impact"]["official"]
    sources = [*SOURCES, ("Punjab flood bulletin", f"District-wide affected population, {official['as_of']}", official["source"])]
    rolling = [{"label": date, **agreement(row)} for date, row in summary.get("rolling_nrsc_only_checks", {}).items()]
    evidence = product.get("dated_model_evidence", {})
    experiments = [{"label": name.replace("_", " "), **agreement(result)}
                   for name, result in product.get("experimental_comparisons", {}).get("results", {}).items()]
    return {
        "comparisons": comparison, "differences": differences, "observations": observations, "sources": sources,
        "rolling": rolling, "experiments": experiments, "model_pixels": evidence.get("added_pixels", 0),
        "check_date": summary.get("reference_check_date"), "model_scenes": evidence.get("scenes", []),
        "coverage_label": product.get("coverage_label"),
    }


@gzip_page
@require_GET
def integrated_page(request, page="flood", district_id=None):
    districts = list(District.objects.filter(code__in=DISTRICT_CODES).order_by("name"))
    selected_id = request.GET.get("district", str(district_id or ""))
    district = next((row for row in districts if str(row.pk) == selected_id), districts[0] if districts else None)
    nav = [{"key": key, "label": label, "url": reverse(view_name)} for key, label, view_name in PAGES]
    headings = dict((key, label) for key, label, _ in PAGES)
    context = {"page": page, "district": district, "districts": districts, "nav": nav,
               "heading": "Flood Intelligence Dashboard" if page == "flood" else headings[page],
               "current_url": next(row["url"] for row in nav if row["key"] == page)}
    if not district:
        return render(request, "dispatch/integrated.html", {**context, "problem": "No Punjab districts are configured."}, status=503)
    product = assessment_for(district.code)
    if not product:
        return render(request, "dispatch/integrated.html", {**context, "problem": "The integrated assessment is unavailable for this district."}, status=503)
    context["assessment_version"] = version(product)
    context["official"] = product["population_impact"].get("official", {})
    try:
        if page == "flood":
            context.update({
                "area": product["flood_event"]["flood_extent_km2"],
                "exposure": next(band["cumulative"] for band in product["population_impact"]["bands"] if band["radius_m"] == 500),
                "zones": [{**row, "residents": zone_exposure(row), "access_label": ACCESS_LABELS[row["access"]]}
                          for row in product["clusters"]],
                "isolated": product["population_impact"]["accessibility"]["potentially_isolated_clusters"],
            })
        elif page == "population":
            context.update(population_context(product, request.GET))
        elif page == "relief":
            context.update(relief_context(product, request.GET))
            params = request.GET.copy()
            params["district"] = district.pk
            params["fleet"] = 1
            context["fleet_url"] = reverse("route-optimization") + "?" + params.urlencode()
        elif page == "routes":
            context.update(route_context(product, request.GET))
        elif page == "validation":
            context.update(validation_context(product, district))
    except ValueError as exc:
        return render(request, "dispatch/integrated.html", {**context, "problem": str(exc)}, status=400)
    except (OSError, RasterioError):
        return render(request, "dispatch/integrated.html", {**context, "problem": "A required assessment layer is unavailable."}, status=503)
    return render(request, "dispatch/integrated.html", context)


@gzip_page
@require_GET
def integrated_map(request, district_id):
    district = District.objects.filter(pk=district_id, code__in=DISTRICT_CODES).first()
    if district is None:
        return JsonResponse({"detail": "District unavailable."}, status=404)
    product = assessment_for(district.code)
    if product is None:
        return JsonResponse({"detail": "Integrated assessment unavailable."}, status=503)
    data = map_data(product)
    data["assessment_version"] = version(product)
    try:
        _, bounds = severity_image(raster_cache_key(raster_paths(district.code)))
    except (OSError, ValueError, RasterioError):
        pass
    else:
        data["severity"] = {"url": reverse("integrated-severity", args=[district.pk]), "bounds": bounds,
                            "legend": [{"label": name, "color": "#%02x%02x%02x" % color[:3]}
                                       for _, name, _, color in DEPTH_CLASSES]}
    return JsonResponse(data)


@require_GET
def integrated_severity(request, district_id):
    district = District.objects.filter(pk=district_id, code__in=DISTRICT_CODES).first()
    if not district or assessment_for(district.code) is None:
        return JsonResponse({"detail": "Assessment unavailable."}, status=404)
    try:
        image, _ = severity_image(raster_cache_key(raster_paths(district.code)))
    except (OSError, ValueError, RasterioError):
        return JsonResponse({"detail": "Severity layer unavailable."}, status=503)
    return HttpResponse(image, content_type="image/png")

