from dispatch.models import Route, MissionSheet


def build_mission_sheet_payload(route: Route):
    stops = list(route.stops.select_related("cluster").order_by("sequence_index"))
    payload = {
        "route_id": route.id,
        "vehicle": route.vehicle.registration_code,
        "vehicle_type": route.vehicle.vehicle_type,
        "sab": route.vehicle.sab.name,
        "total_distance_m": route.total_distance_m,
        "total_time_s": route.total_time_s,
        "generated_at": None,
        "stops": [],
    }
    for stop in stops:
        payload["stops"].append(
            {
                "sequence": stop.sequence_index + 1,
                "cluster_name": stop.cluster.name,
                "latitude": stop.cluster.centroid_latitude,
                "longitude": stop.cluster.centroid_longitude,
                "priority_score": stop.cluster.priority_score,
                "population_affected": stop.cluster.population_affected,
                "eta_minutes": round(stop.eta_seconds_from_dispatch / 60.0, 1),
                "within_golden_hour": stop.within_golden_hour,
                "manifest": stop.cargo_manifest_json,
            }
        )
    return payload


def generate_mission_sheet(route: Route) -> MissionSheet:
    payload = build_mission_sheet_payload(route)
    mission_sheet, _ = MissionSheet.objects.update_or_create(
        route=route, defaults={"content_json": payload}
    )
    return mission_sheet
