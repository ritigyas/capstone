from django.db import models
from django.core.validators import MinValueValidator, MaxValueValidator


class District(models.Model):
    name = models.CharField(max_length=128, unique=True)
    state = models.CharField(max_length=128)
    code = models.CharField(max_length=32, unique=True)
    boundary_geojson = models.JSONField()
    census_population = models.PositiveIntegerField(default=0)
    last_synced_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return f"{self.name}, {self.state}"


class SeniorAuthorityBuilding(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="sabs")
    name = models.CharField(max_length=160)
    latitude = models.FloatField()
    longitude = models.FloatField()
    nearest_road_node_osm_id = models.BigIntegerField(null=True, blank=True)
    is_primary = models.BooleanField(default=True)
    is_active = models.BooleanField(default=True)
    contact_officer = models.CharField(max_length=160, blank=True)
    contact_phone = models.CharField(max_length=32, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["district", "-is_primary", "name"]

    def __str__(self):
        return f"SAB::{self.district.code}::{self.name}"


class RoadNode(models.Model):
    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="road_nodes")
    osm_id = models.BigIntegerField()
    latitude = models.FloatField()
    longitude = models.FloatField()

    class Meta:
        unique_together = ("district", "osm_id")
        indexes = [models.Index(fields=["district", "osm_id"])]

    def __str__(self):
        return f"Node::{self.osm_id}"


class RoadEdge(models.Model):
    HIGHWAY_CHOICES = [
        ("motorway", "Motorway"),
        ("trunk", "Trunk"),
        ("primary", "Primary"),
        ("secondary", "Secondary"),
        ("tertiary", "Tertiary"),
        ("residential", "Residential"),
        ("unclassified", "Unclassified"),
        ("service", "Service"),
        ("track", "Track"),
    ]

    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="road_edges")
    osm_id = models.BigIntegerField()
    u_node = models.ForeignKey(RoadNode, on_delete=models.CASCADE, related_name="edges_out")
    v_node = models.ForeignKey(RoadNode, on_delete=models.CASCADE, related_name="edges_in")
    geometry_geojson = models.JSONField()
    street_name = models.CharField(max_length=240, blank=True)
    length_m = models.FloatField()
    highway_class = models.CharField(max_length=32, choices=HIGHWAY_CHOICES, default="unclassified")
    default_speed_kmph = models.FloatField(default=25.0)
    is_oneway = models.BooleanField(default=False)
    is_submerged = models.BooleanField(default=False)
    submersion_overlap_ratio = models.FloatField(default=0.0)
    last_flood_event = models.ForeignKey(
        "FloodEvent", null=True, blank=True, on_delete=models.SET_NULL, related_name="pruned_edges"
    )
    last_pruned_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        unique_together = ("district", "osm_id", "u_node", "v_node")
        indexes = [models.Index(fields=["district", "is_submerged"])]

    def __str__(self):
        return f"Edge::{self.u_node_id}->{self.v_node_id}"

    @property
    def travel_time_seconds(self):
        speed_mps = max(self.default_speed_kmph, 1.0) * 1000 / 3600
        return self.length_m / speed_mps


class FloodEvent(models.Model):
    SOURCE_CHOICES = [
        ("unet_sar", "U-Net Sentinel-1 SAR"),
        ("prithvi_optical", "Prithvi Sentinel-2 Optical"),
        ("fused", "Fused Multi-Source"),
    ]

    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="flood_events")
    source_model = models.CharField(max_length=32, choices=SOURCE_CHOICES)
    captured_at = models.DateTimeField(null=True, blank=True)
    ingested_at = models.DateTimeField(auto_now_add=True)
    mask_geojson = models.JSONField()
    mean_confidence = models.FloatField(default=0.0)
    flood_extent_km2 = models.FloatField(default=0.0)
    scene_reference = models.CharField(max_length=256, blank=True)
    depth_raster_path = models.CharField(max_length=500, blank=True)
    severity_geojson = models.JSONField(default=dict, blank=True)
    depth_summary = models.JSONField(default=dict, blank=True)
    data_notes = models.JSONField(default=dict, blank=True)

    class Meta:
        ordering = ["-captured_at"]
        indexes = [models.Index(fields=["district", "-captured_at"])]

    def __str__(self):
        stamp = self.captured_at.isoformat() if self.captured_at else "date-unknown"
        return f"FloodEvent::{self.district.code}::{stamp}"


class Cluster(models.Model):
    STATUS_CHOICES = [
        ("normal", "Normal"),
        ("at_risk", "At Risk"),
        ("isolated", "Isolated"),
        ("relief_dispatched", "Relief Dispatched"),
        ("relief_delivered", "Relief Delivered"),
    ]

    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="clusters")
    flood_event = models.ForeignKey(FloodEvent, on_delete=models.CASCADE, related_name="clusters")
    name = models.CharField(max_length=160)
    centroid_latitude = models.FloatField()
    centroid_longitude = models.FloatField()
    nearest_road_node_osm_id = models.BigIntegerField(null=True, blank=True)
    population_affected = models.PositiveIntegerField(default=0)
    geometry_geojson = models.JSONField(null=True, blank=True, default=None)
    area_km2 = models.FloatField(default=0.0, validators=[MinValueValidator(0.0)])
    mean_depth_m = models.FloatField(null=True, blank=True, default=None, validators=[MinValueValidator(0.0)])
    max_depth_m = models.FloatField(null=True, blank=True, default=None, validators=[MinValueValidator(0.0)])
    location_address = models.CharField(max_length=320, blank=True)
    access_latitude = models.FloatField(null=True, blank=True)
    access_longitude = models.FloatField(null=True, blank=True)
    flood_depth_m = models.FloatField(null=True, blank=True, default=None, validators=[MinValueValidator(0.0)])
    rate_of_rise = models.FloatField(default=0.0)
    isolation_index = models.FloatField(default=0.0, validators=[MinValueValidator(0.0), MaxValueValidator(1.0)])
    priority_score = models.FloatField(default=0.0, db_index=True)
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="normal")
    demand_boats = models.PositiveIntegerField(default=0)
    demand_food_packets = models.PositiveIntegerField(default=0)
    demand_medical_kits = models.PositiveIntegerField(default=0)
    demand_life_jackets = models.PositiveIntegerField(default=0)
    demand_water_liters = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-priority_score"]
        indexes = [models.Index(fields=["district", "status"]), models.Index(fields=["-priority_score"])]

    def __str__(self):
        return f"Cluster::{self.name}::{self.status}"

    @property
    def total_weight_kg(self):
        return (
            self.demand_food_packets * 0.6
            + self.demand_medical_kits * 3.5
            + self.demand_life_jackets * 1.2
            + self.demand_water_liters * 1.0
        )


class Vehicle(models.Model):
    VEHICLE_TYPES = [
        ("boat", "Rescue Boat"),
        ("truck", "Relief Truck"),
        ("amphibious", "Amphibious Vehicle"),
    ]

    sab = models.ForeignKey(SeniorAuthorityBuilding, on_delete=models.CASCADE, related_name="vehicles")
    vehicle_type = models.CharField(max_length=16, choices=VEHICLE_TYPES)
    registration_code = models.CharField(max_length=64, unique=True)
    capacity_kg = models.FloatField(default=500.0)
    capacity_people = models.PositiveIntegerField(default=6)
    is_available = models.BooleanField(default=True)
    current_latitude = models.FloatField(null=True, blank=True)
    current_longitude = models.FloatField(null=True, blank=True)

    class Meta:
        ordering = ["sab", "vehicle_type"]

    def __str__(self):
        return f"{self.vehicle_type}::{self.registration_code}"


class InventoryItem(models.Model):
    ITEM_TYPES = [
        ("food_packets", "Food Packets"),
        ("medical_kits", "Medical Kits"),
        ("life_jackets", "Life Jackets"),
        ("water_liters", "Drinking Water (L)"),
        ("boats", "Boats"),
    ]

    sab = models.ForeignKey(SeniorAuthorityBuilding, on_delete=models.CASCADE, related_name="inventory")
    item_type = models.CharField(max_length=32, choices=ITEM_TYPES)
    quantity_available = models.PositiveIntegerField(default=0)
    last_updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        unique_together = ("sab", "item_type")

    def __str__(self):
        return f"{self.sab_id}::{self.item_type}::{self.quantity_available}"


class DispatchRun(models.Model):
    STATUS_CHOICES = [
        ("pending", "Pending"),
        ("graph_pruned", "Graph Pruned"),
        ("priority_scored", "Priority Scored"),
        ("routed", "Routed"),
        ("failed", "Failed"),
    ]

    district = models.ForeignKey(District, on_delete=models.CASCADE, related_name="dispatch_runs")
    flood_event = models.ForeignKey(FloodEvent, on_delete=models.CASCADE, related_name="dispatch_runs")
    status = models.CharField(max_length=32, choices=STATUS_CHOICES, default="pending")
    ROUTING_MODE_CHOICES = [("flood_pruned", "Flood-pruned graph"), ("unpruned", "Unpruned baseline")]
    routing_mode = models.CharField(max_length=24, choices=ROUTING_MODE_CHOICES, default="flood_pruned")
    cluster_assignment_diagnostics = models.JSONField(default=dict, blank=True)
    configuration_snapshot = models.JSONField(default=dict, blank=True)
    islanded_node_count = models.PositiveIntegerField(default=0)
    pruned_edge_count = models.PositiveIntegerField(default=0)
    clusters_covered = models.PositiveIntegerField(default=0)
    clusters_unreachable = models.PositiveIntegerField(default=0)
    total_distance_m = models.FloatField(default=0.0)
    solver_wall_time_s = models.FloatField(default=0.0)
    error_message = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"DispatchRun::{self.id}::{self.status}"


class Route(models.Model):
    dispatch_run = models.ForeignKey(DispatchRun, on_delete=models.CASCADE, related_name="routes")
    vehicle = models.ForeignKey(Vehicle, on_delete=models.CASCADE, related_name="routes")
    total_distance_m = models.FloatField(default=0.0)
    total_time_s = models.FloatField(default=0.0)
    total_priority_covered = models.FloatField(default=0.0)
    is_feasible = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["dispatch_run", "vehicle"]

    def __str__(self):
        return f"Route::{self.id}::{self.vehicle.registration_code}"


class RouteStop(models.Model):
    route = models.ForeignKey(Route, on_delete=models.CASCADE, related_name="stops")
    cluster = models.ForeignKey(Cluster, on_delete=models.CASCADE, related_name="route_stops")
    sequence_index = models.PositiveIntegerField()
    eta_seconds_from_dispatch = models.FloatField()
    within_golden_hour = models.BooleanField(default=True)
    cargo_manifest_json = models.JSONField(default=dict)

    class Meta:
        ordering = ["route", "sequence_index"]
        unique_together = ("route", "sequence_index")

    def __str__(self):
        return f"Stop::{self.route_id}::{self.sequence_index}::{self.cluster.name}"


class MissionSheet(models.Model):
    route = models.OneToOneField(Route, on_delete=models.CASCADE, related_name="mission_sheet")
    generated_at = models.DateTimeField(auto_now_add=True)
    content_json = models.JSONField()
    pdf_file = models.FileField(upload_to="mission_sheets/", null=True, blank=True)

    def __str__(self):
        return f"MissionSheet::{self.route_id}"
