from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR

from django.conf import settings
from ortools.constraint_solver import pywrapcp, routing_enums_pb2
from dispatch.services.distance_matrix import BIG_M_SECONDS


UNASSIGNED_PENALTY = 10**12


def solve_priority_weighted_vrp(
    distance_data, vehicles, cluster_demands, cluster_priorities, golden_hour_seconds, objective="priority",
    *, depot_inventory=None, commodities=None, stop_penalties=None, search_seconds=None,
):
    if not 0 < golden_hour_seconds < BIG_M_SECONDS:
        raise ValueError("The dispatch time limit must be positive and shorter than the unreachable-arc sentinel.")
    nodes = distance_data["nodes"]
    num_depots = distance_data["num_depots"]
    num_vehicles = len(vehicles)
    num_clusters = len(cluster_demands)
    if num_vehicles == 0 or num_clusters == 0:
        return {"status": "no_assignments", "routes": [], "unassigned_node_indices": list(range(num_depots, len(nodes))), "unassigned_reasons": {}}
    if len(distance_data["vehicle_time_matrices"]) != num_vehicles:
        raise ValueError("A vehicle-specific travel-time matrix is required for every vehicle")

    starts = distance_data["vehicle_start_indices"]
    ends = list(starts)
    manager = pywrapcp.RoutingIndexManager(len(nodes), num_vehicles, starts, ends)
    routing = pywrapcp.RoutingModel(manager)
    vehicle_time_matrices = distance_data["vehicle_time_matrices"]
    distance_matrices = distance_data.get("vehicle_distance_matrices") or [distance_data["distance_matrix"]] * num_vehicles

    time_callback_indices = []
    for vehicle_index, matrix in enumerate(vehicle_time_matrices):
        def time_callback(from_index, to_index, matrix=matrix):
            return int(matrix[manager.IndexToNode(from_index)][manager.IndexToNode(to_index)])

        time_callback_indices.append(routing.RegisterTransitCallback(time_callback))

        def cost_callback(from_index, to_index, matrix=matrix):
            from_node = manager.IndexToNode(from_index)
            to_node = manager.IndexToNode(to_index)
            base_time = matrix[from_node][to_node]
            if to_node < num_depots or objective == "shortest_time":
                return int(base_time)
            priority = max(float(cluster_priorities[to_node - num_depots]), 0.05)
            return int(round(base_time / priority))

        cost_index = routing.RegisterTransitCallback(cost_callback)
        routing.SetArcCostEvaluatorOfVehicle(cost_index, vehicle_index)

    routing.AddDimensionWithVehicleTransits(
        time_callback_indices,
        0,
        int(golden_hour_seconds),
        True,
        "Time",
    )
    time_dimension = routing.GetDimensionOrDie("Time")

    demand_by_node = [0] * len(nodes)
    demands_g = [mass_in_grams(demand, ROUND_CEILING) for demand in cluster_demands]
    demand_by_node[num_depots:] = demands_g

    def demand_callback(from_index):
        return demand_by_node[manager.IndexToNode(from_index)]

    demand_callback_index = routing.RegisterUnaryTransitCallback(demand_callback)
    capacities = [mass_in_grams(vehicle["capacity_kg"], ROUND_FLOOR) for vehicle in vehicles]
    routing.AddDimensionWithVehicleCapacity(demand_callback_index, 0, capacities, True, "Capacity")

    start_node_indices = set(starts)
    for depot_node in range(num_depots):
        if depot_node not in start_node_indices:
            index = manager.NodeToIndex(depot_node)
            if index >= 0:
                routing.AddDisjunction([index], 0)
    for node in range(num_depots, len(nodes)):
        penalty = UNASSIGNED_PENALTY if stop_penalties is None else stop_penalties[node - num_depots]
        routing.AddDisjunction([manager.NodeToIndex(node)], penalty)

    if depot_inventory is not None:
        add_depot_stock_constraints(routing, manager, vehicles, num_depots, commodities, depot_inventory, num_clusters)

    search = pywrapcp.DefaultRoutingSearchParameters()
    search.first_solution_strategy = routing_enums_pb2.FirstSolutionStrategy.PATH_CHEAPEST_ARC
    search.local_search_metaheuristic = routing_enums_pb2.LocalSearchMetaheuristic.GUIDED_LOCAL_SEARCH
    search.time_limit.FromSeconds(search_seconds or settings.PRECISION_RELIEF["VRP_TIME_LIMIT_SECONDS"])
    solution = routing.SolveWithParameters(search)
    if solution is None:
        nodes_unassigned = list(range(num_depots, len(nodes)))
        reasons = _diagnose_unassigned(nodes_unassigned, distance_data, vehicles, demands_g, capacities, golden_hour_seconds)
        return {"status": "infeasible", "routes": [], "unassigned_node_indices": nodes_unassigned, "unassigned_reasons": reasons}

    routes = []
    for vehicle_index, vehicle in enumerate(vehicles):
        index = routing.Start(vehicle_index)
        stops = []
        route_distance = 0
        route_time = 0
        while not routing.IsEnd(index):
            node = manager.IndexToNode(index)
            if node >= num_depots:
                stops.append({"node_array_index": node, "eta_seconds": solution.Value(time_dimension.CumulVar(index))})
            previous_index = index
            index = solution.Value(routing.NextVar(index))
            from_node = manager.IndexToNode(previous_index)
            to_node = manager.IndexToNode(index)
            route_distance += distance_matrices[vehicle_index][from_node][to_node]
            route_time += vehicle_time_matrices[vehicle_index][from_node][to_node]
        if stops:
            load = sum(demand_by_node[stop["node_array_index"]] for stop in stops)
            if load > capacities[vehicle_index] or route_time > golden_hour_seconds:
                raise RuntimeError("The returned route violates a vehicle constraint.")
            routes.append({
                "load_kg": load / 1000,
                "capacity_utilization": load / capacities[vehicle_index] if capacities[vehicle_index] else None,
                "vehicle": vehicle,
                "stops": stops,
                "total_distance_m": route_distance,
                "total_time_s": route_time,
            })

    unassigned = []
    for node in range(num_depots, len(nodes)):
        index = manager.NodeToIndex(node)
        if solution.Value(routing.NextVar(index)) == index:
            unassigned.append(node)
    reasons = _diagnose_unassigned(unassigned, distance_data, vehicles, demands_g, capacities, golden_hour_seconds)
    if depot_inventory is not None:
        for entry in reasons.values():
            entry["depot_inventory_constraint_enabled"] = True
    return {
        "status": "routed",
        "routes": routes,
        "unassigned_node_indices": unassigned,
        "unassigned_reasons": reasons,
        "objective": objective,
    }


def add_depot_stock_constraints(routing, manager, vehicles, num_depots, commodities, stock, num_clusters):
    if commodities is None or len(commodities) != num_clusters:
        raise ValueError("One commodity manifest is required for each inventory-constrained stop.")
    solver = routing.solver()
    items = set().union(*(manifest.keys() for manifest in commodities))
    for depot in {vehicle["depot_id"] for vehicle in vehicles}:
        vehicle_ids = [index for index, vehicle in enumerate(vehicles) if vehicle["depot_id"] == depot]
        for item in items:
            terms = [
                solver.IsEqualCstVar(routing.VehicleVar(manager.NodeToIndex(num_depots + offset)), vehicle)
                * manifest.get(item, 0)
                for offset, manifest in enumerate(commodities) if manifest.get(item, 0) > 0
                for vehicle in vehicle_ids
            ]
            if terms:
                solver.Add(solver.Sum(terms) <= stock[depot].get(item, 0))


def mass_in_grams(value, rounding):
    amount = Decimal(str(value))
    if not amount.is_finite() or amount < 0:
        raise ValueError("Cargo and capacity must be finite nonnegative kilogram values.")
    return int((amount * 1000).to_integral_value(rounding=rounding))


def _diagnose_unassigned(unassigned_nodes, distance_data, vehicles, demands, capacities, time_limit):
    starts = distance_data["vehicle_start_indices"]
    time_matrices = distance_data["vehicle_time_matrices"]
    num_depots = distance_data["num_depots"]
    result = {}
    for node in unassigned_nodes:
        cluster_index = node - num_depots
        demand = int(demands[cluster_index])
        reasons = []
        eligible_by_capacity = [i for i, capacity in enumerate(capacities) if demand <= capacity]
        if not eligible_by_capacity:
            reasons.append("demand_exceeds_all_vehicle_capacities")
        reachable_vehicles = []
        time_feasible_vehicles = []
        for i in eligible_by_capacity:
            start = starts[i]
            matrix = time_matrices[i]
            outbound = matrix[start][node]
            return_time = matrix[node][start]
            if outbound >= BIG_M_SECONDS or return_time >= BIG_M_SECONDS:
                continue
            reachable_vehicles.append(i)
            if outbound + return_time <= time_limit:
                time_feasible_vehicles.append(i)
        if eligible_by_capacity and not reachable_vehicles:
            reasons.append("no_capacity_eligible_vehicle_has_round_trip_road_access")
        elif reachable_vehicles and not time_feasible_vehicles:
            reasons.append("round_trip_exceeds_golden_hour")
        if not reasons:
            reasons.append("left_unassigned_by_solver_due_to_competing_route_cost_or_constraints")
        result[str(node)] = {
            "demand_kg": demand / 1000,
            "capacity_eligible_vehicle_ids": [vehicles[i]["id"] for i in eligible_by_capacity],
            "reachable_vehicle_ids": [vehicles[i]["id"] for i in reachable_vehicles],
            "time_feasible_vehicle_ids": [vehicles[i]["id"] for i in time_feasible_vehicles],
            "reasons": reasons,
        }
    return result
