import math

import networkx as nx
from django.conf import settings

from dispatch.services.road_graph import load_networkx_graph_from_db

BIG_M_SECONDS = 10**7


def distances_for_paths(graph, source, targets, speed_kmph):
    def travel_time(_u, _v, edge):
        speed = min(speed_kmph, edge["base_speed_kmph"])
        return max(edge["length_m"] * 3.6 / speed, 1e-6)

    parents, seconds = nx.dijkstra_predecessor_and_distance(graph, source, weight=travel_time)
    metres = {source: 0.0}
    for target in targets:
        node = target
        chain = []
        while node in parents and node not in metres:
            parent = parents[node][0]
            chain.append((parent, node))
            node = parent
        for parent, child in reversed(chain):
            metres[child] = metres[parent] + graph[parent][child]["length_m"]
    return {target: seconds[target] for target in targets if target in seconds}, metres


def build_time_distance_matrix(district, sab_nodes, cluster_nodes, vehicles=None, only_non_submerged=True):
    """Compute travel time and distance over the same speed-limited road path."""
    graph = load_networkx_graph_from_db(district, only_non_submerged=only_non_submerged)
    nodes = list(sab_nodes) + list(cluster_nodes)
    configured = settings.PRECISION_RELIEF["DEFAULT_VEHICLE_SPEED_KMPH"]
    distance_matrix = []
    for i, source in enumerate(nodes):
        lengths = nx.single_source_dijkstra_path_length(graph, source, weight="length_m") if source in graph else {}
        distance_matrix.append([
            0 if i == j else int(round(lengths[target])) if target in lengths else BIG_M_SECONDS
            for j, target in enumerate(nodes)
        ])

    by_speed = {}
    vehicle_time_matrices, vehicle_distance_matrices, vehicle_starts = [], [], []
    for vehicle in vehicles or []:
        speed = float(vehicle.get("speed_kmph", configured.get(vehicle["vehicle_type"], 25.0)))
        if not math.isfinite(speed) or speed <= 0:
            raise ValueError(f"Vehicle {vehicle.get('id')} requires a positive finite speed.")
        if vehicle["sab_osm_id"] not in sab_nodes or vehicle["sab_osm_id"] not in graph:
            raise ValueError(f"Vehicle {vehicle.get('id')} has no depot on the road network.")
        vehicle_starts.append(sab_nodes.index(vehicle["sab_osm_id"]))
        if speed not in by_speed:
            time, distance = [], []
            paths = {source: distances_for_paths(graph, source, nodes, speed) for source in set(nodes) if source in graph}
            for i, source in enumerate(nodes):
                seconds, metres = paths.get(source, ({}, {}))
                time.append([0 if i == j else math.ceil(seconds[target]) if target in seconds else BIG_M_SECONDS
                             for j, target in enumerate(nodes)])
                distance.append([0 if i == j else int(round(metres[target])) if target in metres else BIG_M_SECONDS
                                 for j, target in enumerate(nodes)])
            by_speed[speed] = time, distance
        time, distance = by_speed[speed]
        vehicle_time_matrices.append(time)
        vehicle_distance_matrices.append(distance)

    return {
        "nodes": nodes,
        "time_matrix": vehicle_time_matrices[0] if vehicle_time_matrices else [[0] * len(nodes) for _ in nodes],
        "vehicle_time_matrices": vehicle_time_matrices,
        "vehicle_distance_matrices": vehicle_distance_matrices,
        "vehicle_start_indices": vehicle_starts,
        "distance_matrix": distance_matrix,
        "reachability": [[value < BIG_M_SECONDS for value in row] for row in distance_matrix],
        "num_depots": len(sab_nodes),
    }
