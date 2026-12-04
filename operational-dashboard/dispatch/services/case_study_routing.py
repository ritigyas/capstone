"""Historical road access scenarios based on directed OSM segments and a flood raster."""

import networkx as nx
import numpy as np
import rasterio
import shapely
from pyproj import Transformer
from rasterio.features import shapes
from shapely.geometry import Point, shape
from shapely.ops import transform
from shapely.strtree import STRtree

from dispatch.services.road_graph import HIGHWAY_SPEED_KMPH

MAX_ORIGIN_SNAP_M = 250
MAX_ACCESS_GAP_M = 1000
MAJOR = {"motorway", "trunk", "primary", "secondary", "tertiary"}


def district_network(segments, district_geometry):
    geometry = district_geometry.get("geometry", district_geometry)
    boundary = shapely.make_valid(shape(geometry))
    shapely.prepare(boundary)
    project = Transformer.from_crs(4326, 32643, always_xy=True).transform
    coordinates = np.asarray([(a, b) for _, _, a, b, *_ in segments])
    inside = shapely.covers(boundary, shapely.linestrings(coordinates))
    if not inside.any():
        raise ValueError("The OSM extract contains no roads within the district")
    segments = [segment for segment, included in zip(segments, inside) if included]
    coordinates = coordinates[inside]
    x, y = project(coordinates[..., 0], coordinates[..., 1])
    lines = shapely.linestrings(np.stack((x, y), axis=-1))
    lengths = shapely.length(lines)
    graph = nx.DiGraph()
    for index, (u, v, a, b, highway, direction, name) in enumerate(segments):
        graph.add_node(u, coordinate=a, point=(x[index, 0], y[index, 0]))
        graph.add_node(v, coordinate=b, point=(x[index, 1], y[index, 1]))
        speed = HIGHWAY_SPEED_KMPH.get(highway.removesuffix("_link"), 25)
        length = float(lengths[index])
        attributes = {"road_index": index, "length": length, "seconds": length * 3.6 / speed, "name": name, "highway": highway}
        for origin, destination in ([(u, v)] if direction == 1 else [(v, u)] if direction == -1 else [(u, v), (v, u)]):
            if not graph.has_edge(origin, destination) or graph[origin][destination]["seconds"] > attributes["seconds"]:
                graph.add_edge(origin, destination, **attributes)
    return graph, segments, STRtree(lines), project


def screen_network(event, network):
    full, segments, road_tree, project = network
    with rasterio.open(event.depth_raster_path) as raster:
        depth = raster.read(1, masked=True).filled(-1)
        wet = np.isfinite(depth) & (depth >= 0)
        metric = Transformer.from_crs(raster.crs, 32643, always_xy=True).transform
        polygons = [
            transform(metric, shapely.make_valid(shape(geometry)))
            for geometry, _ in shapes(wet.astype(np.uint8), mask=wet, transform=raster.transform)
        ]
    blocked = np.zeros(len(segments), dtype=bool)
    if polygons:
        # Query with polygons so GEOS can prepare each flood boundary once.
        road_indices = road_tree.query(polygons, predicate="intersects")[1]
        blocked[road_indices] = True
    dry = nx.subgraph_view(full, filter_edge=lambda u, v: not blocked[full[u][v]["road_index"]])
    return dry, blocked


def build_access(event, clusters, office, network, snapshot, *, screened=None):
    full, segments, _, project = network
    dry, blocked = screened if screened is not None else screen_network(event, network)
    ids = list(full)
    points = shapely.points([full.nodes[node]["point"] for node in ids])
    tree = STRtree(points)
    origin = Point(project(office.longitude, office.latitude))
    snapped = int(tree.nearest(origin))
    start = ids[snapped]
    snap_m = float(origin.distance(points[snapped]))
    display = {"major": [], "blocked": []}
    for index, (_, _, a, b, highway, _, _) in enumerate(segments):
        if blocked[index]:
            display["blocked"].append([a, b])
        elif highway.removesuffix("_link") in MAJOR:
            display["major"].append([a, b])
    result = {
        "source": "OpenStreetMap contributors via Geofabrik Northern Zone",
        "snapshot": snapshot,
        "segment_count": len(segments),
        "blocked_count": int(blocked.sum()),
        "origin_snap_m": round(snap_m),
        "origin_node_id": int(start) if snap_m <= MAX_ORIGIN_SNAP_M else None,
        "roads": {kind: {"type": "MultiLineString", "coordinates": coords} for kind, coords in display.items()},
        "routes": {},
    }
    if snap_m > MAX_ORIGIN_SNAP_M:
        result["status"] = "No mapped road within 250 m of the Deputy Commissioner Office."
        return result

    parents, distances = nx.dijkstra_predecessor_and_distance(dry, start, weight="seconds")
    baseline_parents, _ = nx.dijkstra_predecessor_and_distance(full, start, weight="seconds")
    result["status"] = "Flood-screened road scenarios from the Deputy Commissioner Office."
    for cluster in clusters:
        zone = transform(project, shapely.make_valid(shape(cluster.geometry_geojson)))
        candidates = (
            (zone.distance(points[index]), distances[ids[index]], ids[index])
            for index in tree.query(zone, predicate="dwithin", distance=MAX_ACCESS_GAP_M)
            if ids[index] in distances and ids[index] != start
        )
        best = min(candidates, default=None)
        if best is None:
            continue
        gap, _, target = best
        baseline_path = path_to(baseline_parents, start, target)
        needs_detour = any(blocked[full[u][v]["road_index"]] for u, v in zip(baseline_path, baseline_path[1:]))
        route_path = path_to(parents, start, target) if needs_detour else baseline_path
        route = path_details(dry, route_path)
        baseline = path_details(full, baseline_path) if needs_detour else None
        result["routes"][str(cluster.pk)] = {
            "access_gap_m": round(gap),
            "access_node_id": int(target),
            "route": route,
            "baseline": baseline,
        }
    return result


def path_to(parents, start, target):
    nodes = [target]
    while nodes[-1] != start:
        nodes.append(parents[nodes[-1]][0])
    return nodes[::-1]


def path_details(graph, path):
    edges = [graph[u][v] for u, v in zip(path, path[1:])]
    steps = []
    for edge in edges:
        name = edge["name"] or f"{edge['highway'].replace('_', ' ').capitalize()} road"
        if steps and steps[-1]["road"] == name:
            steps[-1]["metres"] += edge["length"]
        else:
            steps.append({"road": name, "metres": edge["length"]})
    return {
        "geometry": {"type": "LineString", "coordinates": [graph.nodes[node]["coordinate"] for node in path]},
        "distance_km": round(sum(edge["length"] for edge in edges) / 1000, 2),
        "minutes": round(sum(edge["seconds"] for edge in edges) / 60, 1),
        "steps": [{"road": step["road"], "metres": round(step["metres"])} for step in steps],
    }
