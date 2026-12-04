"""Flood-screened accessibility and finite road matrices for dispatch planning."""

import networkx as nx
import numpy as np
import shapely
from scipy.sparse.csgraph import connected_components, dijkstra
from shapely.geometry import Point, shape
from shapely.ops import transform
from shapely.strtree import STRtree

from dispatch.services.case_study_routing import path_details
from dispatch.services.distance_matrix import BIG_M_SECONDS


def road_topology(network, screened):
    full, _, _, project = network
    ids = list(full)
    coordinates = np.array([full.nodes[node]["point"] for node in ids])
    points = shapely.points(coordinates)
    tree = STRtree(points)
    index_of = {node: index for index, node in enumerate(ids)}
    baseline = nx.to_scipy_sparse_array(full, nodelist=ids, weight="seconds", format="csr")
    dry = nx.to_scipy_sparse_array(screened, nodelist=ids, weight="seconds", format="csr")
    _, baseline_labels = connected_components(baseline, directed=True, connection="strong")
    _, dry_labels = connected_components(dry, directed=True, connection="strong")
    return ids, coordinates, points, tree, index_of, dry, baseline_labels, dry_labels


def road_groups(geometries, topology, gap):
    _, _, points, _, _, dry, _, labels = topology
    eligible = np.flatnonzero((np.diff(dry.indptr) > 0) & (np.bincount(labels)[labels] > 1))
    if not eligible.size or not geometries:
        return {}
    keys = list(geometries)
    tree = STRtree(points[eligible])
    indices = tree.query_nearest([shape(geometries[key]) for key in keys], max_distance=gap, all_matches=False)
    return {keys[row]: int(labels[eligible[col]]) for row, col in indices.T}


def road_inputs(network, clusters, office, config, topology, settlement_targets=()):
    full, _, _, project = network
    ids, coordinates, points, tree, index_of, dry, baseline_labels, dry_labels = topology
    start = int(tree.nearest(Point(project(office.longitude, office.latitude))))
    primary = dry_labels[start]
    depots = [{"name": office.name, "node": int(ids[start]), "coordinate": full.nodes[ids[start]]["coordinate"]}]
    separation = np.linalg.norm(coordinates - coordinates[start], axis=1)
    potential = np.flatnonzero((dry_labels == primary) & (separation >= config["min_depot_separation_m"]))
    if potential.size:
        # Assume a second staging site on the connected road system, near the flood work area.
        centers = [project(c["centroid_longitude"], c["centroid_latitude"]) for c in clusters]
        target = np.median(centers, axis=0) if centers else coordinates[start]
        second = potential[np.argmin(np.linalg.norm(coordinates[potential] - target, axis=1))]
        depots.append({"name": "Assumed secondary staging site", "node": int(ids[second]),
                       "coordinate": full.nodes[ids[second]]["coordinate"]})

    for cluster in [*clusters, *settlement_targets]:
        zone = transform(project, shapely.make_valid(shape(cluster["geometry_geojson"])))
        nearby = tree.query(zone, predicate="dwithin", distance=config["max_access_gap_m"])
        before = nearby[baseline_labels[nearby] == baseline_labels[start]]
        after = nearby[dry_labels[nearby] == primary]
        route = cluster.get("preview_route")
        status = "unknown"
        if after.size:
            distances = shapely.distance(points[after], zone)
            nearest = after[np.argmin(distances)]
            cluster["access_node_id"] = int(ids[nearest])
            cluster["access_gap_m"] = round(float(distances.min()))
            status = "detour" if route and route["baseline"] else "connected"
        elif before.size:
            status = "potentially_isolated"
        cluster["access"] = status

    return depots, dry, index_of


def route_matrix(screened, sparse_graph, index_of, depots, clusters):
    ids = list(index_of)
    nodes = [item["node"] for item in depots] + [item["access_node_id"] for item in clusters]
    indices = [index_of[node] for node in nodes]
    if not nodes:
        return {"nodes": [], "minutes": [], "seconds": [], "metres": [], "paths": {}}
    unique = list(dict.fromkeys(indices))
    distances, predecessors = dijkstra(sparse_graph, directed=True, indices=unique, return_predecessors=True)
    rows = {node: i for i, node in enumerate(unique)}
    size = len(nodes)
    seconds = np.full((size, size), BIG_M_SECONDS, dtype=np.int32)
    length = seconds.copy()
    paths = {}
    for row, origin in enumerate(indices):
        source = rows[origin]
        for column, destination in enumerate(indices):
            time = distances[source, destination]
            if not np.isfinite(time):
                continue
            seconds[row, column] = round(time)
            if origin == destination:
                length[row, column] = 0
                continue
            path = [destination]
            while path[-1] != origin:
                path.append(int(predecessors[source, path[-1]]))
            full_path = [ids[node] for node in reversed(path)]
            route = path_details(screened, full_path)
            length[row, column] = round(sum(screened[u][v]["length"] for u, v in zip(full_path, full_path[1:])))
            paths[f"{row}:{column}"] = route["geometry"]["coordinates"]
    return {"nodes": nodes, "seconds": seconds.tolist(), "metres": length.tolist(), "paths": paths,
            "depots": depots, "cluster_ids": [row["id"] for row in clusters]}
