from django.urls import path, include
from rest_framework.routers import DefaultRouter
from dispatch.assessment_views import reference_assessment
from dispatch.operations_views import operations_api
from dispatch.report_pages import model_comparison_api, model_accuracy_api
from dispatch.research_pages import planning_api, research_api, research_overlay

from dispatch.views import (
    DistrictViewSet,
    SABViewSet,
    FloodEventViewSet,
    ClusterViewSet,
    VehicleViewSet,
    InventoryItemViewSet,
    DispatchRunViewSet,
    RouteViewSet,
    sync_road_graph,
    trigger_dispatch_cycle,
    generate_route_mission_sheet,
    live_command_map,
    resource_gap_analysis,
)

router = DefaultRouter()
router.register("districts", DistrictViewSet)
router.register("sabs", SABViewSet)
router.register("flood-events", FloodEventViewSet)
router.register("clusters", ClusterViewSet)
router.register("vehicles", VehicleViewSet)
router.register("inventory", InventoryItemViewSet)
router.register("dispatch-runs", DispatchRunViewSet)
router.register("routes", RouteViewSet)

urlpatterns = [
    path("", include(router.urls)),
    path("road-graph/sync/", sync_road_graph, name="sync-road-graph"),
    path("dispatch/trigger/", trigger_dispatch_cycle, name="trigger-dispatch"),
    path("routes/<int:route_id>/mission-sheet/", generate_route_mission_sheet, name="mission-sheet"),
    path("reference-assessment/<int:district_id>/", reference_assessment, name="reference-assessment"),
    path("operations/<int:district_id>/<slug:page>/", operations_api, name="operations-api"),
    path("command-map/<int:district_id>/", live_command_map, name="live-command-map"),
    path("model-comparison/<int:district_id>/", model_comparison_api, name="model-comparison-api"),
    path("model-accuracy/<int:district_id>/", model_accuracy_api, name="model-accuracy-api"),
    path("research/<int:district_id>/", research_api, name="research-api"),
    path("research/<int:district_id>/overlay.png", research_overlay, name="research-overlay"),
    path("planning/<int:district_id>/", planning_api, name="planning-api"),
    path("resource-gap/<int:district_id>/", resource_gap_analysis, name="resource-gap"),
]
