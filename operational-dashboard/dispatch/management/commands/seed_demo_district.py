from django.core.management.base import BaseCommand

from dispatch.models import (
    District,
    SeniorAuthorityBuilding,
    RoadNode,
    RoadEdge,
    FloodEvent,
    Cluster,
    Vehicle,
    InventoryItem,
)


class Command(BaseCommand):
    help = "Seed a synthetic grid-shaped district, road graph, SAB, vehicles and a flood event for local demo/testing"

    def add_arguments(self, parser):
        parser.add_argument("--grid-size", type=int, default=8)
        parser.add_argument("--district-code", default="DEMO01")

    def handle(self, *args, **options):
        grid_size = options["grid_size"]
        code = options["district_code"]

        district, _ = District.objects.update_or_create(
            code=code,
            defaults={
                "name": "Demo District",
                "state": "Demo State",
                "boundary_geojson": {
                    "type": "Polygon",
                    "coordinates": [[[0, 0], [0, grid_size], [grid_size, grid_size], [grid_size, 0], [0, 0]]],
                },
                "census_population": 250000,
            },
        )

        RoadEdge.objects.filter(district=district).delete()
        RoadNode.objects.filter(district=district).delete()

        node_lookup = {}
        osm_id_counter = 1
        for row in range(grid_size):
            for col in range(grid_size):
                node = RoadNode.objects.create(
                    district=district, osm_id=osm_id_counter, latitude=row * 0.01, longitude=col * 0.01
                )
                node_lookup[(row, col)] = node
                osm_id_counter += 1

        edge_osm_id = 1
        for row in range(grid_size):
            for col in range(grid_size):
                current = node_lookup[(row, col)]
                if col + 1 < grid_size:
                    neighbor = node_lookup[(row, col + 1)]
                    RoadEdge.objects.create(
                        district=district,
                        osm_id=edge_osm_id,
                        u_node=current,
                        v_node=neighbor,
                        geometry_geojson={
                            "type": "LineString",
                            "coordinates": [
                                [current.longitude, current.latitude],
                                [neighbor.longitude, neighbor.latitude],
                            ],
                        },
                        length_m=1100.0,
                        highway_class="tertiary",
                        default_speed_kmph=30.0,
                    )
                    edge_osm_id += 1
                if row + 1 < grid_size:
                    neighbor = node_lookup[(row + 1, col)]
                    RoadEdge.objects.create(
                        district=district,
                        osm_id=edge_osm_id,
                        u_node=current,
                        v_node=neighbor,
                        geometry_geojson={
                            "type": "LineString",
                            "coordinates": [
                                [current.longitude, current.latitude],
                                [neighbor.longitude, neighbor.latitude],
                            ],
                        },
                        length_m=1100.0,
                        highway_class="tertiary",
                        default_speed_kmph=30.0,
                    )
                    edge_osm_id += 1

        sab_node = node_lookup[(0, 0)]
        sab, _ = SeniorAuthorityBuilding.objects.update_or_create(
            district=district,
            name="District SAB HQ",
            defaults={
                "latitude": sab_node.latitude,
                "longitude": sab_node.longitude,
                "nearest_road_node_osm_id": sab_node.osm_id,
                "is_primary": True,
                "is_active": True,
            },
        )

        Vehicle.objects.filter(sab=sab).delete()
        for i in range(3):
            Vehicle.objects.create(
                sab=sab,
                vehicle_type="boat" if i % 2 == 0 else "truck",
                registration_code=f"{code}-VEH-{i+1}",
                capacity_kg=800.0,
                capacity_people=8,
                is_available=True,
            )

        InventoryItem.objects.filter(sab=sab).delete()
        for item_type, qty in [
            ("food_packets", 500),
            ("medical_kits", 100),
            ("life_jackets", 200),
            ("water_liters", 2000),
            ("boats", 3),
        ]:
            InventoryItem.objects.create(sab=sab, item_type=item_type, quantity_available=qty)

        flood_polygon = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "properties": {},
                    "geometry": {
                        "type": "Polygon",
                        "coordinates": [
                            [
                                [grid_size * 0.01 * 0.35, grid_size * 0.01 * 0.35],
                                [grid_size * 0.01 * 0.35, grid_size * 0.01 * 0.65],
                                [grid_size * 0.01 * 0.65, grid_size * 0.01 * 0.65],
                                [grid_size * 0.01 * 0.65, grid_size * 0.01 * 0.35],
                                [grid_size * 0.01 * 0.35, grid_size * 0.01 * 0.35],
                            ]
                        ],
                    },
                }
            ],
        }

        from django.utils import timezone

        flood_event = FloodEvent.objects.create(
            district=district,
            source_model="fused",
            captured_at=timezone.now(),
            mask_geojson=flood_polygon,
            mean_confidence=0.91,
            flood_extent_km2=4.2,
            scene_reference="demo-synthetic-scene",
        )

        Cluster.objects.filter(district=district, flood_event=flood_event).delete()
        # Deterministic demo fixtures only: the synthetic dashboard has no
        # terrain-backed depth input, so it must not invent depth values.
        cluster_positions = [
            (grid_size // 4, grid_size // 4), (grid_size // 4, grid_size // 2),
            (grid_size // 4, 3 * grid_size // 4), (grid_size // 2, grid_size // 4),
            (grid_size // 2, grid_size // 2), (3 * grid_size // 4, 3 * grid_size // 4),
        ]
        for i, (row, col) in enumerate(cluster_positions):
            node = node_lookup[(row, col)]
            Cluster.objects.create(
                district=district,
                flood_event=flood_event,
                name=f"Cluster-{i+1}",
                centroid_latitude=node.latitude,
                centroid_longitude=node.longitude,
                nearest_road_node_osm_id=node.osm_id,
                population_affected=500 + 250 * i,
                flood_depth_m=None,
                rate_of_rise=0.0,
                demand_boats=1,
                demand_food_packets=100,
                demand_medical_kits=10,
                demand_life_jackets=20,
                demand_water_liters=500,
            )

        self.stdout.write(
            self.style.SUCCESS(
                f"Seeded district={district.code} flood_event_id={flood_event.id} sab={sab.id} clusters=6"
            )
        )
