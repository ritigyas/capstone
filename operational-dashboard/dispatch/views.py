from rest_framework import viewsets, status
from rest_framework.decorators import api_view
from rest_framework.response import Response
from django.shortcuts import get_object_or_404
from django.db.models import Q
from django.views.decorators.gzip import gzip_page

from dispatch.models import (
    District,
    SeniorAuthorityBuilding,
    FloodEvent,
    Cluster,
    Vehicle,
    InventoryItem,
    DispatchRun,
    Route,
    RoadEdge,
)
from dispatch.serializers import (
    DistrictSerializer,
    SABSerializer,
    FloodEventSerializer,
    ClusterSerializer,
    VehicleSerializer,
    InventoryItemSerializer,
    DispatchRunSerializer,
    RouteSerializer,
    RoadEdgeGeoSerializer,
)
from dispatch.services.pipeline import run_dispatch_cycle
from dispatch.services.mission_sheet import generate_mission_sheet
from dispatch.report_pages import ARTIFACT_GEOMETRIES, DISTRICT_CODES, comparison_inputs
from dispatch.services.evaluation import district_evaluation
from dispatch.services.event_assessment import load_event_assessment
from dispatch.services.assessment import read_config, reported_impact, verified_quality
from dispatch.services.population_comparison import comparison
from dispatch.services.road_graph import build_and_persist_district_graph
from dispatch.assessment_views import reference_payload
from dispatch.services.integrated_assessment import assessment_for, version
from dispatch.services.relief_planning import demand_plan


class DistrictViewSet(viewsets.ModelViewSet):
    queryset = District.objects.all()
    serializer_class = DistrictSerializer


class SABViewSet(viewsets.ModelViewSet):
    queryset = SeniorAuthorityBuilding.objects.all()
    serializer_class = SABSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        district_id = self.request.query_params.get("district")
        if district_id:
            qs = qs.filter(district_id=district_id)
        return qs


class FloodEventViewSet(viewsets.ModelViewSet):
    queryset = FloodEvent.objects.all()
    serializer_class = FloodEventSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        district_id = self.request.query_params.get("district")
        if district_id:
            qs = qs.filter(district_id=district_id)
        return qs


class ClusterViewSet(viewsets.ModelViewSet):
    queryset = Cluster.objects.all()
    serializer_class = ClusterSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        district_id = self.request.query_params.get("district")
        status_filter = self.request.query_params.get("status")
        if district_id:
            qs = qs.filter(district_id=district_id)
        if status_filter:
            qs = qs.filter(status=status_filter)
        return qs.order_by("-priority_score")


class VehicleViewSet(viewsets.ModelViewSet):
    queryset = Vehicle.objects.all()
    serializer_class = VehicleSerializer


class InventoryItemViewSet(viewsets.ModelViewSet):
    queryset = InventoryItem.objects.all()
    serializer_class = InventoryItemSerializer


class DispatchRunViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = DispatchRun.objects.all().prefetch_related("routes__stops__cluster")
    serializer_class = DispatchRunSerializer

    def get_queryset(self):
        qs = super().get_queryset()
        district_id = self.request.query_params.get("district")
        if district_id:
            qs = qs.filter(district_id=district_id)
        return qs


class RouteViewSet(viewsets.ReadOnlyModelViewSet):
    queryset = Route.objects.all().prefetch_related("stops__cluster")
    serializer_class = RouteSerializer


@api_view(["POST"])
def sync_road_graph(request):
    district_id = request.data.get("district_id")
    district = get_object_or_404(District, id=district_id)
    result = build_and_persist_district_graph(district)
    return Response(result, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def trigger_dispatch_cycle(request):
    district_id = request.data.get("district_id")
    flood_event_id = request.data.get("flood_event_id")
    if not district_id or not flood_event_id:
        return Response({"error": "district_id and flood_event_id required"}, status=status.HTTP_400_BAD_REQUEST)

    require_inventory = request.data.get("require_inventory", False)
    if not isinstance(require_inventory, bool):
        return Response({"error": "require_inventory must be a JSON boolean"}, status=status.HTTP_400_BAD_REQUEST)
    dispatch_run = run_dispatch_cycle(int(district_id), int(flood_event_id), require_inventory=require_inventory)
    serializer = DispatchRunSerializer(dispatch_run)
    return Response(serializer.data, status=status.HTTP_201_CREATED)


@api_view(["POST"])
def generate_route_mission_sheet(request, route_id):
    route = get_object_or_404(Route, id=route_id)
    mission_sheet = generate_mission_sheet(route)
    return Response(mission_sheet.content_json, status=status.HTTP_201_CREATED)


@gzip_page
@api_view(["GET"])
def live_command_map(request, district_id):
    district = get_object_or_404(District, id=district_id)
    source_model = request.query_params.get("model")
    if (district.code in DISTRICT_CODES and source_model in {None, "reference"}
            and request.query_params.get("view") != "research"):
        product = assessment_for(district.code)
        if product is None:
            return Response({"detail": "Integrated assessment unavailable."}, status=503)
        return Response(reference_payload(district, product))

    edge_qs = RoadEdge.objects.filter(district=district)
    events = FloodEvent.objects.filter(district=district)
    if source_model in {"unet_sar", "prithvi_optical", "fused"}:
        events = events.filter(source_model=source_model)
    latest_event = events.order_by("-ingested_at").first()
    clusters = Cluster.objects.filter(district=district, flood_event=latest_event).order_by("-mean_depth_m") if latest_event else Cluster.objects.none()
    sabs = SeniorAuthorityBuilding.objects.filter(district=district, is_active=True)
    latest_run = DispatchRun.objects.filter(district=district, flood_event=latest_event).order_by("-created_at").first()

    roads = []
    for edge in edge_qs.only("id", "geometry_geojson", "is_submerged", "submersion_overlap_ratio", "highway_class", "length_m", "is_oneway", "street_name"):
        roads.append({"id": edge.id, "geometry_geojson": edge.geometry_geojson, "is_submerged": edge.is_submerged,
                      "submersion_overlap_ratio": edge.submersion_overlap_ratio, "highway_class": edge.highway_class,
                      "length_m": edge.length_m, "is_oneway": edge.is_oneway, "street_name": edge.street_name})

    notes = latest_event.data_notes if latest_event else {}
    road_access = notes.get("road_access")
    has_database_roads = bool(roads)
    event_payload = FloodEventSerializer(latest_event).data if latest_event else None
    if event_payload and road_access is not None:
        event_payload["data_notes"] = {key: value for key, value in notes.items() if key != "road_access"}
    assessment = load_event_assessment(district.code)
    operations = request.query_params.get("view") == "operations"
    if operations and assessment is not None:
        assessment = {key: assessment[key] for key in ARTIFACT_GEOMETRIES if key in assessment}
    payload = {
        "district": DistrictSerializer(district).data,
        "sabs": SABSerializer(sabs, many=True).data,
        "clusters": ClusterSerializer(clusters, many=True).data,
        "road_edges": roads,
        "latest_dispatch_run": DispatchRunSerializer(latest_run).data if latest_run else None,
        "flood_event": event_payload,
        "road_access": road_access,
        "population_comparison": comparison(
            district.code, (event_payload or {}).get("residents_in_or_near_flooding"),
            latest_event.source_model if latest_event else "raw",
        ),
        "event_assessment": assessment,
        "routing_status": road_access["status"] if road_access else (
            "Road graph available. Event-specific analysis is pending." if has_database_roads else "No source road graph loaded."
        ),
        "road_graph_available": bool(road_access) or has_database_roads,
        "authority_address": (sabs.first().contact_officer if sabs.exists() else ""),
    }
    if operations:
        payload["assessment_mode"] = "raw"
        payload["reported_impact"] = reported_impact(district.code)
        payload["quality_checks"] = verified_quality(district.code)
        payload["coverage_label"] = "Original image dates and observed coverage unavailable."
        payload["quality_label"] = "Historical model prediction for comparison"
    else:
        references, model_rows = comparison_inputs(district) if district.code in DISTRICT_CODES else ([], [])
        payload.update(
            reference_rows=references,
            model_comparison=model_rows,
            evaluation=district_evaluation(district.code, references, model_rows),
        )
    return Response(payload)


@api_view(["GET"])
def resource_gap_analysis(request, district_id):
    district = get_object_or_404(District, id=district_id)
    if district.code in DISTRICT_CODES and request.query_params.get("view") != "research":
        product = assessment_for(district.code)
        if product is None:
            return Response({"detail": "Integrated assessment unavailable."}, status=503)
        plan = demand_plan(product, "official", "low", 1)
        stock = read_config("operational_planning.json")["routing"]["stock_per_depot"]
        depot_count = len(product["planning_roads"]["depots"])
        supply = {key: value * depot_count for key, value in stock.items()}
        demand = plan["commodities"]
        return Response({"assessment_version": version(product), "basis": plan["population_basis"],
                         "assumed_resources": True, "demand": demand, "supply": supply,
                         "gap": {key: amount - supply[key] for key, amount in demand.items()}})
    clusters = Cluster.objects.filter(district=district).exclude(status="relief_delivered")
    sabs = SeniorAuthorityBuilding.objects.filter(district=district, is_active=True)

    demand_totals = {"food_packets": 0, "medical_kits": 0, "life_jackets": 0, "water_liters": 0, "boats": 0}
    for cluster in clusters:
        demand_totals["food_packets"] += cluster.demand_food_packets
        demand_totals["medical_kits"] += cluster.demand_medical_kits
        demand_totals["life_jackets"] += cluster.demand_life_jackets
        demand_totals["water_liters"] += cluster.demand_water_liters
        demand_totals["boats"] += cluster.demand_boats

    supply_totals = {"food_packets": 0, "medical_kits": 0, "life_jackets": 0, "water_liters": 0, "boats": 0}
    for item in InventoryItem.objects.filter(sab__in=sabs):
        if item.item_type in supply_totals:
            supply_totals[item.item_type] += item.quantity_available

    gap = {key: demand_totals[key] - supply_totals[key] for key in demand_totals}

    return Response({"demand": demand_totals, "supply": supply_totals, "gap": gap})
