from django.conf import settings
from django.db import transaction
from django.utils import timezone

from dispatch.models import District, FloodEvent, DispatchRun, Route, RouteStop, Cluster, SeniorAuthorityBuilding, Vehicle
from dispatch.services.pruning import prune_district_graph, compute_islanded_nodes
from dispatch.services.priority import recompute_cluster_priorities
from dispatch.services.distance_matrix import build_time_distance_matrix
from dispatch.services.vrp_solver import solve_priority_weighted_vrp


def run_dispatch_cycle(district_id: int, flood_event_id: int, routing_mode="flood_pruned", recompute_priorities=True, objective="priority", require_inventory=False) -> DispatchRun:
    if routing_mode not in {"flood_pruned", "unpruned"}:
        raise ValueError("routing_mode must be 'flood_pruned' or 'unpruned'")
    if objective not in {"priority", "shortest_time"}:
        raise ValueError("Unknown routing objective")
    district = District.objects.get(id=district_id)
    flood_event = FloodEvent.objects.get(id=flood_event_id, district=district)
    dispatch_run = DispatchRun.objects.create(district=district, flood_event=flood_event, status="pending", routing_mode=routing_mode)
    use_pruned_graph = routing_mode == "flood_pruned"

    try:
        if use_pruned_graph:
            prune_result = prune_district_graph(district, flood_event)
            dispatch_run.pruned_edge_count = prune_result["pruned_edge_count"]
        else:
            dispatch_run.pruned_edge_count = 0
        dispatch_run.status = "graph_pruned"
        dispatch_run.save(update_fields=["pruned_edge_count", "status"])

        islanded_nodes, _, _ = compute_islanded_nodes(district, only_non_submerged=use_pruned_graph)
        dispatch_run.islanded_node_count = len(islanded_nodes)
        dispatch_run.save(update_fields=["islanded_node_count"])

        if recompute_priorities:
            ranked_clusters = recompute_cluster_priorities(district, flood_event, only_non_submerged=use_pruned_graph)
        else:
            ranked_clusters = list(Cluster.objects.filter(district=district, flood_event=flood_event).order_by("-priority_score"))
        dispatch_run.status = "priority_scored"
        dispatch_run.save(update_fields=["status"])
        active_clusters = [c for c in ranked_clusters if c.status in ("isolated", "at_risk", "relief_dispatched")]
        sabs = list(SeniorAuthorityBuilding.objects.filter(district=district, is_active=True).exclude(nearest_road_node_osm_id__isnull=True))
        sab_ids = [sab.id for sab in sabs]
        vehicles_qs = list(Vehicle.objects.filter(sab_id__in=sab_ids, is_available=True).select_related("sab"))

        speed_defaults = settings.PRECISION_RELIEF["DEFAULT_VEHICLE_SPEED_KMPH"]
        dispatch_run.configuration_snapshot = {
            "flood_event": {
                "id": flood_event.id,
                "captured_at": flood_event.captured_at.isoformat() if flood_event.captured_at else None,
                "source_model": flood_event.source_model,
                "scene_reference": flood_event.scene_reference,
                "mean_confidence": flood_event.mean_confidence,
                "flood_extent_km2": flood_event.flood_extent_km2,
            },
            "district_id": district.id,
            "routing_mode": routing_mode,
            "routing_objective": objective,
            "depot_inventory_constrained": require_inventory,
            "road_evidence": "Modeled flood intersection scenario. Field closure status is unknown.",
            "priority_scores_recomputed": bool(recompute_priorities),
            "settings": {
                "golden_hour_seconds": settings.PRECISION_RELIEF["GOLDEN_HOUR_SECONDS"],
                "edge_buffer_tolerance_m": settings.PRECISION_RELIEF["EDGE_BUFFER_TOLERANCE_M"],
                "submerged_overlap_threshold": settings.PRECISION_RELIEF["SUBMERGED_OVERLAP_THRESHOLD"],
                "priority_weights": settings.PRECISION_RELIEF["PRIORITY_WEIGHTS"],
                "vehicle_default_speeds_kmph": speed_defaults,
                "vrp_time_limit_seconds": settings.PRECISION_RELIEF["VRP_TIME_LIMIT_SECONDS"],
            },
            "candidate_clusters": [
                {
                    "id": cluster.id,
                    "name": cluster.name,
                    "road_node_osm_id": cluster.nearest_road_node_osm_id,
                    "priority_score": cluster.priority_score,
                    "demand_kg": cluster.total_weight_kg,
                }
                for cluster in active_clusters
            ],
            "vehicles": [
                {
                    "id": vehicle.id,
                    "sab_id": vehicle.sab_id,
                    "sab_road_node_osm_id": vehicle.sab.nearest_road_node_osm_id,
                    "vehicle_type": vehicle.vehicle_type,
                    "capacity_kg": vehicle.capacity_kg,
                    "speed_kmph": speed_defaults.get(vehicle.vehicle_type, 25.0),
                }
                for vehicle in vehicles_qs
            ],
        }
        dispatch_run.save(update_fields=["configuration_snapshot"])

        diagnostic = {}
        routable_clusters = []
        for cluster in active_clusters:
            if not cluster.nearest_road_node_osm_id:
                diagnostic[str(cluster.id)] = {"cluster": cluster.name, "reasons": ["no_road_node_assigned"]}
            else:
                routable_clusters.append(cluster)
        if not sabs:
            for cluster in routable_clusters:
                diagnostic[str(cluster.id)] = {"cluster": cluster.name, "reasons": ["no_active_sab_with_road_node"]}
            routable_clusters = []
        elif not vehicles_qs:
            for cluster in routable_clusters:
                diagnostic[str(cluster.id)] = {"cluster": cluster.name, "reasons": ["no_available_vehicle_at_active_sab"]}
            routable_clusters = []

        if not routable_clusters:
            dispatch_run.status = "routed"
            dispatch_run.clusters_covered = 0
            dispatch_run.clusters_unreachable = len(active_clusters)
            dispatch_run.cluster_assignment_diagnostics = diagnostic
            dispatch_run.completed_at = timezone.now()
            dispatch_run.save()
            return dispatch_run

        sab_nodes = [sab.nearest_road_node_osm_id for sab in sabs]
        cluster_nodes = [cluster.nearest_road_node_osm_id for cluster in routable_clusters]
        vehicle_payload = [
            {
                "id": vehicle.id,
                "capacity_kg": vehicle.capacity_kg,
                "vehicle_type": vehicle.vehicle_type,
                "registration_code": vehicle.registration_code,
                "sab_osm_id": vehicle.sab.nearest_road_node_osm_id,
                "depot_id": vehicle.sab_id,
                "speed_kmph": speed_defaults.get(vehicle.vehicle_type, 25.0),
            }
            for vehicle in vehicles_qs
        ]
        distance_data = build_time_distance_matrix(
            district, sab_nodes, cluster_nodes, vehicles=vehicle_payload, only_non_submerged=use_pruned_graph
        )
        for vehicle in vehicle_payload:
            vehicle["home_depot_index"] = sab_nodes.index(vehicle["sab_osm_id"])

        cluster_demands = [cluster.total_weight_kg for cluster in routable_clusters]
        cluster_priorities = [max(cluster.priority_score, 0.01) for cluster in routable_clusters]
        golden_hour_seconds = settings.PRECISION_RELIEF["GOLDEN_HOUR_SECONDS"]
        stock = None
        commodities = None
        if require_inventory:
            goods = ("food_packets", "medical_kits", "life_jackets", "water_liters")
            stock = {site.pk: dict(site.inventory.filter(item_type__in=goods).values_list(
                "item_type", "quantity_available",
            )) for site in sabs}
            commodities = [{item: getattr(cluster, f"demand_{item}") for item in goods}
                           for cluster in routable_clusters]
            dispatch_run.configuration_snapshot["depot_stock_snapshot"] = stock
        solver_start = timezone.now()
        solution = solve_priority_weighted_vrp(
            distance_data, vehicle_payload, cluster_demands, cluster_priorities, golden_hour_seconds, objective=objective,
            depot_inventory=stock, commodities=commodities,
        )
        solver_wall_time = (timezone.now() - solver_start).total_seconds()
        for node_index, details in solution.get("unassigned_reasons", {}).items():
            cluster = routable_clusters[int(node_index) - distance_data["num_depots"]]
            diagnostic[str(cluster.id)] = {"cluster": cluster.name, **details}

        with transaction.atomic():
            covered_cluster_ids = set()
            total_distance = 0.0
            for route_payload in solution.get("routes", []):
                vehicle_obj = Vehicle.objects.get(id=route_payload["vehicle"]["id"])
                route = Route.objects.create(
                    dispatch_run=dispatch_run,
                    vehicle=vehicle_obj,
                    total_distance_m=route_payload["total_distance_m"],
                    total_time_s=route_payload["total_time_s"],
                    is_feasible=True,
                )
                total_distance += route_payload["total_distance_m"]
                priority_sum = 0.0
                for seq_idx, stop in enumerate(route_payload["stops"]):
                    cluster_index = stop["node_array_index"] - distance_data["num_depots"]
                    cluster_obj = routable_clusters[cluster_index]
                    covered_cluster_ids.add(cluster_obj.id)
                    priority_sum += cluster_obj.priority_score
                    manifest = {
                        "food_packets": cluster_obj.demand_food_packets,
                        "medical_kits": cluster_obj.demand_medical_kits,
                        "life_jackets": cluster_obj.demand_life_jackets,
                        "water_liters": cluster_obj.demand_water_liters,
                        "boats_needed": cluster_obj.demand_boats,
                    }
                    RouteStop.objects.create(
                        route=route,
                        cluster=cluster_obj,
                        sequence_index=seq_idx,
                        eta_seconds_from_dispatch=stop["eta_seconds"],
                        within_golden_hour=stop["eta_seconds"] <= golden_hour_seconds,
                        cargo_manifest_json=manifest,
                    )
                    cluster_obj.status = "relief_dispatched"
                route.total_priority_covered = priority_sum
                route.save(update_fields=["total_priority_covered"])

            Cluster.objects.bulk_update([c for c in routable_clusters if c.id in covered_cluster_ids], ["status"])
            dispatch_run.status = "routed"
            dispatch_run.clusters_covered = len(covered_cluster_ids)
            dispatch_run.clusters_unreachable = len(active_clusters) - len(covered_cluster_ids)
            dispatch_run.total_distance_m = total_distance
            dispatch_run.solver_wall_time_s = solver_wall_time
            dispatch_run.configuration_snapshot["route_feasibility"] = [{
                "vehicle_id": item["vehicle"]["id"], "load_kg": item["load_kg"],
                "capacity_utilization": item["capacity_utilization"],
            } for item in solution.get("routes", [])]
            dispatch_run.cluster_assignment_diagnostics = diagnostic
            dispatch_run.completed_at = timezone.now()
            dispatch_run.save()
        return dispatch_run
    except Exception as exc:
        dispatch_run.status = "failed"
        dispatch_run.error_message = str(exc)
        dispatch_run.completed_at = timezone.now()
        dispatch_run.save()
        raise
