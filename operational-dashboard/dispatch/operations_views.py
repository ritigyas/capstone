"""Read-only population, relief and route planning endpoints."""

from django.shortcuts import get_object_or_404
from django.views.decorators.gzip import gzip_page
from rest_framework.decorators import api_view
from rest_framework.response import Response

from dispatch.models import District
from dispatch.integrated_views import DISTRICT_CODES
from dispatch.services.integrated_assessment import assessment_for, version
from dispatch.services.population_comparison import reference_comparison
from dispatch.services.relief_planning import BASES, DEFAULT_BASIS, demand_plan, dispatch_plan

HEADINGS = {"population": "Population impact", "relief": "Relief demand", "routes": "Route optimization"}
SCENARIOS = ("low", "moderate", "high")
DAYS = (1, 3, 7)


def planning_options(params):
    basis = params.get("basis", DEFAULT_BASIS)
    scenario = params.get("scenario", "low")
    try:
        days = int(params.get("days", "1"))
    except ValueError as exc:
        raise ValueError("Select a planning period of 1, 3 or 7 days.") from exc
    if basis not in BASES or scenario not in SCENARIOS or days not in DAYS:
        raise ValueError("Invalid population basis, impact level or planning period.")
    return basis, scenario, days


def run_planning(district, page, options):
    basis, scenario, days = options
    if basis == "simulated":
        raise ValueError("Use the research demonstration endpoint for simulated planning.")
    product = assessment_for(district.code)
    if not product:
        return None
    population_check = reference_comparison(district.code, product)
    if page == "population":
        impact = product.get("population_impact")
        return {**impact, "population_comparison": population_check, "assessment_version": version(product)} if impact else None
    if "planning_roads" not in product:
        return None
    plan = demand_plan(product, basis, scenario, days)
    return {"demand": plan, "dispatch": dispatch_plan(product, plan) if page == "routes" else None,
            "population_comparison": population_check, "assessment_version": version(product)}


@gzip_page
@api_view(["GET"])
def operations_api(request, district_id, page):
    if page not in HEADINGS:
        return Response({"detail": "Unknown operations section."}, status=404)
    district = get_object_or_404(District, pk=district_id, code__in=DISTRICT_CODES)
    try:
        data = run_planning(district, page, planning_options(request.GET))
    except ValueError as exc:
        return Response({"detail": str(exc)}, status=400)
    if data is None:
        return Response({"detail": "Operational assessment needs to be generated."}, status=503)
    return Response(data)
