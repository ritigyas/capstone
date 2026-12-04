from rest_framework import serializers
from dispatch.services.population_comparison import raw_profile

from dispatch.models import (
    District,
    SeniorAuthorityBuilding,
    FloodEvent,
    Cluster,
    Vehicle,
    InventoryItem,
    DispatchRun,
    Route,
    RouteStop,
    MissionSheet,
    RoadEdge,
)


class DistrictSerializer(serializers.ModelSerializer):
    class Meta:
        model = District
        fields = "__all__"


class SABSerializer(serializers.ModelSerializer):
    class Meta:
        model = SeniorAuthorityBuilding
        fields = "__all__"


class FloodEventSerializer(serializers.ModelSerializer):
    residents_in_or_near_flooding = serializers.SerializerMethodField()

    def get_residents_in_or_near_flooding(self, obj):
        return raw_profile(obj.pk, model=obj.source_model).get("residents")

    class Meta:
        model = FloodEvent
        fields = "__all__"


class ClusterSerializer(serializers.ModelSerializer):
    total_weight_kg = serializers.ReadOnlyField()
    residents_in_or_near_flooding = serializers.SerializerMethodField()

    def get_residents_in_or_near_flooding(self, obj):
        return raw_profile(obj.flood_event_id).get("clusters", {}).get(str(obj.pk))

    class Meta:
        model = Cluster
        fields = "__all__"


class VehicleSerializer(serializers.ModelSerializer):
    class Meta:
        model = Vehicle
        fields = "__all__"


class InventoryItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = InventoryItem
        fields = "__all__"


class RouteStopSerializer(serializers.ModelSerializer):
    cluster_name = serializers.CharField(source="cluster.name", read_only=True)
    cluster_latitude = serializers.FloatField(source="cluster.centroid_latitude", read_only=True)
    cluster_longitude = serializers.FloatField(source="cluster.centroid_longitude", read_only=True)
    priority_score = serializers.FloatField(source="cluster.priority_score", read_only=True)

    class Meta:
        model = RouteStop
        fields = "__all__"


class RouteSerializer(serializers.ModelSerializer):
    stops = RouteStopSerializer(many=True, read_only=True)
    vehicle_code = serializers.CharField(source="vehicle.registration_code", read_only=True)
    vehicle_sab_latitude = serializers.FloatField(source="vehicle.sab.latitude", read_only=True)
    vehicle_sab_longitude = serializers.FloatField(source="vehicle.sab.longitude", read_only=True)

    class Meta:
        model = Route
        fields = "__all__"


class DispatchRunSerializer(serializers.ModelSerializer):
    routes = RouteSerializer(many=True, read_only=True)

    class Meta:
        model = DispatchRun
        fields = "__all__"


class MissionSheetSerializer(serializers.ModelSerializer):
    class Meta:
        model = MissionSheet
        fields = "__all__"


class RoadEdgeGeoSerializer(serializers.ModelSerializer):
    class Meta:
        model = RoadEdge
        fields = ["id", "geometry_geojson", "is_submerged", "submersion_overlap_ratio", "highway_class", "length_m", "is_oneway"]
