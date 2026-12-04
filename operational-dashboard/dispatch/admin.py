from django.contrib import admin

from dispatch.models import (
    District,
    SeniorAuthorityBuilding,
    RoadNode,
    RoadEdge,
    FloodEvent,
    Cluster,
    Vehicle,
    InventoryItem,
    DispatchRun,
    Route,
    RouteStop,
    MissionSheet,
)


@admin.register(District)
class DistrictAdmin(admin.ModelAdmin):
    list_display = ("name", "state", "code", "census_population", "last_synced_at")
    search_fields = ("name", "code")


@admin.register(SeniorAuthorityBuilding)
class SABAdmin(admin.ModelAdmin):
    list_display = ("name", "district", "is_primary", "is_active")
    list_filter = ("district", "is_active")


@admin.register(RoadNode)
class RoadNodeAdmin(admin.ModelAdmin):
    list_display = ("osm_id", "district", "latitude", "longitude")
    list_filter = ("district",)


@admin.register(RoadEdge)
class RoadEdgeAdmin(admin.ModelAdmin):
    list_display = ("id", "district", "highway_class", "is_submerged", "submersion_overlap_ratio")
    list_filter = ("district", "is_submerged", "highway_class")


@admin.register(FloodEvent)
class FloodEventAdmin(admin.ModelAdmin):
    list_display = ("district", "source_model", "captured_at", "flood_extent_km2")
    list_filter = ("district", "source_model")


@admin.register(Cluster)
class ClusterAdmin(admin.ModelAdmin):
    list_display = ("name", "district", "status", "priority_score", "isolation_index", "population_affected")
    list_filter = ("district", "status")
    ordering = ("-priority_score",)


@admin.register(Vehicle)
class VehicleAdmin(admin.ModelAdmin):
    list_display = ("registration_code", "sab", "vehicle_type", "is_available", "capacity_kg")
    list_filter = ("sab", "vehicle_type", "is_available")


@admin.register(InventoryItem)
class InventoryItemAdmin(admin.ModelAdmin):
    list_display = ("sab", "item_type", "quantity_available", "last_updated_at")
    list_filter = ("sab", "item_type")


class RouteStopInline(admin.TabularInline):
    model = RouteStop
    extra = 0


@admin.register(Route)
class RouteAdmin(admin.ModelAdmin):
    list_display = ("id", "dispatch_run", "vehicle", "total_distance_m", "total_time_s", "total_priority_covered")
    inlines = [RouteStopInline]


@admin.register(DispatchRun)
class DispatchRunAdmin(admin.ModelAdmin):
    list_display = ("id", "district", "flood_event", "status", "clusters_covered", "clusters_unreachable", "created_at")
    list_filter = ("district", "status")


@admin.register(MissionSheet)
class MissionSheetAdmin(admin.ModelAdmin):
    list_display = ("route", "generated_at")
