"""Endpoints for the historical reconstruction and the isolated simulation."""

import gzip
import json
from pathlib import Path

from django.conf import settings
from django.shortcuts import get_object_or_404
from django.views.decorators.gzip import gzip_page
from rest_framework.decorators import api_view
from rest_framework.response import Response

from dispatch.models import District
from dispatch.report_pages import DISTRICT_CODES
from dispatch.services.assessment import load_reference, reported_impact
from dispatch.services.integrated_assessment import version
from dispatch.services.relief_planning import reference_dispatch_inputs, reference_relief_summary
from dispatch.services.population_comparison import band_total, comparison, reference_comparison


@gzip_page
@api_view(["GET"])
def reference_assessment(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    data = load_reference(district.code)
    if data is None:
        return Response({"detail": "Reference assessment is missing or outdated. Regenerate the assessment artifacts."}, status=503)
    return Response(reference_payload(district, data))


def reference_payload(district, data):
    payload = {key: value for key, value in data.items() if key != "planning_roads"}
    if "input_fingerprint" in data:
        payload["assessment_version"] = version(data)
    payload["reported_impact"] = reported_impact(district.code)
    payload["population_comparison"] = reference_comparison(district.code, data)
    if "population_impact" in data:
        payload["relief"], zone_water = reference_relief_summary(data)
        payload["clusters"] = [
            {**zone, "demand_water_liters": zone_water[zone["id"]],
             "residents_in_or_near_flooding": band_total(zone["population_bands"])}
            for zone in data["clusters"]
        ]
        payload["dispatch_inputs"] = reference_dispatch_inputs(data["dispatch_inputs"], zone_water)
    return payload


@api_view(["GET"])
def demonstration_assessment(request, district_id):
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    simulation = load_demo(district.code)
    if simulation is None:
        return Response({"detail": "Demonstration has not been generated."}, status=503)
    payload = {key: value for key, value in simulation.items() if key not in {"planning_roads", "planning_resources"}}
    payload["reported_impact"] = reported_impact(district.code)
    # The simulation assigns all synthetic residents to their own flooded zones.
    residents = simulation["flood_event"]["data_notes"]["population"]["people"]
    payload["population_comparison"] = comparison(district.code, residents, "simulated")
    if "clusters" in simulation:
        payload["clusters"] = [{**zone, "residents_in_or_near_flooding": zone["population_affected"]}
                               for zone in simulation["clusters"]]
    return Response(payload)


def load_demo(code):
    path = Path(settings.PRECISION_RELIEF_DEMO_ASSESSMENT) / f"{code}.json.gz"
    try:
        with gzip.open(path, "rt", encoding="utf-8") as source:
            return json.load(source)
    except FileNotFoundError:
        return None
