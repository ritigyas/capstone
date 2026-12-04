"""Generate separate, configurable simulated map and inventory-constrained dispatch."""

import gzip
import json
import math
from pathlib import Path

import networkx as nx
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pyproj import Transformer
from shapely.geometry import Point, mapping, shape
from shapely.ops import transform

from dispatch.models import District
from dispatch.serializers import DistrictSerializer
from dispatch.services.assessment import read_config
from dispatch.services.case_study_routing import path_details
from dispatch.services.vrp_solver import solve_priority_weighted_vrp
from dispatch.services.distance_matrix import BIG_M_SECONDS
from dispatch.services.operational_impact import severity


def simulation_geometry(district, config):
    projection = Transformer.from_crs(4326, 32643, always_xy=True)
    inverse = Transformer.from_crs(32643, 4326, always_xy=True).transform
    boundary = transform(projection.transform, shape(district.boundary_geojson))
    anchor = boundary.representative_point()
    n, radius, spacing = (config[key] for key in ("zone_count", "zone_radius_m", "zone_spacing_m"))
    if n < 1 or radius < 1 or spacing <= 2 * radius:
        raise ValueError("Synthetic zones require positive sizes and non-overlapping centers.")
    x0 = anchor.x - spacing * (n - 1) / 2
    y = anchor.y
    zones = []
    for index in range(n):
        point = Point(x0 + index * spacing, y)
        region = point.buffer(radius)
        if not boundary.covers(region):
            raise ValueError("The configured synthetic zones extend outside the district.")
        geometry = mapping(transform(inverse, region))
        lon, lat = inverse(point.x, point.y)
        area = region.area / 1_000_000
        residents = round(area * config["persons_per_km2"])
        depth = config["depth_start_m"] + config["depth_increment_m"] * index
        zones.append({
            "id": index + 1, "name": f"Simulated zone {index + 1}", "geometry_geojson": geometry,
            "centroid_latitude": lat, "centroid_longitude": lon, "area_km2": area,
            "population_affected": residents, "mean_depth_m": depth, "max_depth_m": depth,
            "location_address": "Synthetic geometry in the district",
            "demand_water_liters": residents * config["water_litres_per_person"],
        })
    graph = nx.DiGraph()
    width = n + 2
    for row in range(2):
        for column in range(width):
            point = (x0 + (column - 1) * spacing, y - radius - 200 - row * 550)
            if not boundary.covers(Point(point)):
                raise ValueError("The configured synthetic roads extend outside the district.")
            graph.add_node(row * width + column, point=point, coordinate=inverse(*point))
    roads = {"major": [], "blocked": []}
    closed = set(config["impassable_demo_links"])
    for row in range(2):
        for column in range(width):
            node = row * width + column
            neighbors = ([node + 1] if column + 1 < width else []) + ([node + width] if row == 0 else [])
            for other in neighbors:
                length = Point(graph.nodes[node]["point"]).distance(Point(graph.nodes[other]["point"]))
                line = [graph.nodes[key]["coordinate"] for key in (node, other)]
                if row == 0 and other == node + 1 and column in closed:
                    roads["blocked"].append(line)
                    continue
                roads["major"].append(line)
                edge = {"length": length, "seconds": length * 3.6 / 30, "name": "Simulated road"}
                graph.add_edge(node, other, **edge)
                graph.add_edge(other, node, **edge)
    return zones, graph, roads, [0, n + 1]


def solve_demo(zones, graph, depots, config):
    vertices = depots + [zone["id"] for zone in zones]
    paths, distance, times = {}, [], []
    for source in vertices:
        travel_seconds, routes = nx.single_source_dijkstra(graph, source, weight="seconds")
        paths[source] = routes
        distance.append([round(sum(graph[u][v]["length"] for u, v in zip(routes[target], routes[target][1:])))
                         if target in routes else BIG_M_SECONDS for target in vertices])
        times.append([math.ceil(travel_seconds[target]) if target in routes else BIG_M_SECONDS for target in vertices])
    starts = [i for i in range(2) for _ in range(config["vehicles_per_depot"])]
    vehicles = [{"id": index + 1, "depot_id": depot, "capacity_kg": config["vehicle_capacity_kg"]}
                for index, depot in enumerate(starts)]
    routing = {"nodes": vertices, "num_depots": 2, "distance_matrix": distance,
               "vehicle_time_matrices": [times] * len(vehicles), "vehicle_start_indices": starts}
    demand = [zone["demand_water_liters"] for zone in zones]
    depot_stock = {index: {"water_liters": config["depot_water_stock_litres"]} for index in range(2)}
    dispatch = solve_priority_weighted_vrp(routing, vehicles, demand, [1] * len(zones), 8 * 3600,
                                          depot_inventory=depot_stock,
                                          commodities=[{"water_liters": request} for request in demand])
    map_routes = {}
    for route in dispatch["routes"]:
        vehicle = route["vehicle"]
        source = depots[vehicle["depot_id"]]
        path = [source]
        for stop in route["stops"]:
            target = vertices[stop["node_array_index"]]
            path.extend(paths[source][target][1:])
            map_routes[str(target)] = {"access_gap_m": 200, "route": path_details(graph, path),
                                       "status": f"Simulated vehicle {vehicle['id']}", "baseline": None}
            source = target
    matrix = {
        "nodes": vertices, "seconds": times, "metres": distance,
        "depots": [{"name": f"Simulated depot {index + 1}", "node": node,
                    "coordinate": graph.nodes[node]["coordinate"]} for index, node in enumerate(depots)],
        "cluster_ids": [zone["id"] for zone in zones],
        "paths": {f"{i}:{j}": [graph.nodes[node]["coordinate"] for node in paths[source][target]]
                  for i, source in enumerate(vertices) for j, target in enumerate(vertices)
                  if source != target and target in paths[source]},
    }
    return dispatch, map_routes, depot_stock, vehicles, matrix


class Command(BaseCommand):
    help = "Generate isolated simulation artifacts for the capstone dashboard."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, default=settings.BASE_DIR / "outputs/assessments/demo-v2")

    def handle(self, *args, **options):
        output = options["output"]
        if output.exists():
            raise CommandError("Choose a new demonstration output directory.")
        output.mkdir(parents=True)
        config = read_config("demo_scenarios.json")
        operational = read_config("operational_planning.json")
        for district in District.objects.filter(code__in=config["scenarios"]):
            params = config["scenarios"][district.code]
            zones, graph, roads, depots = simulation_geometry(district, params)
            dispatch, routes, stock, vehicles, matrix = solve_demo(zones, graph, depots, params)
            for zone in zones:
                zone["p95_depth_m"] = zone["mean_depth_m"]
                zone["severity"] = severity(zone, operational["severity"])
            resources = {**operational["routing"], "vehicles_per_depot": params["vehicles_per_depot"],
                         "vehicle_capacity_kg": params["vehicle_capacity_kg"],
                         "stock_per_depot": {**operational["routing"]["stock_per_depot"],
                            "drinking_water_l": params["depot_water_stock_litres"] // 5,
                            "household_water_l": params["depot_water_stock_litres"] * 4 // 5}}
            depths = sorted(zone["mean_depth_m"] for zone in zones)
            middle = len(depths) // 2
            median = depths[middle] if len(depths) % 2 else (depths[middle - 1] + depths[middle]) / 2
            data = {
                "assessment_mode": "demo", "simulated": True, "source_label": "Simulated capstone demonstration",
                "quality_label": "Illustrative inputs only", "coverage_label": "Synthetic zones. No satellite observations.",
                "district": DistrictSerializer(district).data, "origin_label": "Simulated depots",
                "sabs": [{"name": f"Simulated depot {index + 1}", "longitude": graph.nodes[node]["coordinate"][0],
                          "latitude": graph.nodes[node]["coordinate"][1]} for index, node in enumerate(depots)],
                "authority_address": "Synthetic road grid and simulated depot stock",
                "flood_event": {"source_model": "demo", "flood_extent_km2": sum(zone["area_km2"] for zone in zones),
                    "depth_summary": {"depth_m": {"mean": sum(depths) / len(depths), "median": median, "max": max(depths)}},
                    "mask_geojson": {"type": "FeatureCollection", "features": [
                        {"type": "Feature", "geometry": zone["geometry_geojson"], "properties": {"zone_id": zone["id"]}} for zone in zones]},
                    "data_notes": {"population": {"people": sum(zone["population_affected"] for zone in zones)},
                                   "assumption": config["notice"]}},
                "clusters": zones, "planning_roads": matrix, "planning_resources": resources,
                "relief": {"kind": "Simulated water cargo", "water_litres": sum(z["demand_water_liters"] for z in zones)},
                "dispatch": {**dispatch, "stock": stock, "vehicles": vehicles, "served_zones": len(routes),
                             "served_water_litres": sum(z["demand_water_liters"] for z in zones if str(z["id"]) in routes)},
                "road_access": {"routes": routes, "source": "Synthetic roads", "status": "Simulated depot dispatch.",
                                "segment_count": len(roads["major"]) + len(roads["blocked"]), "blocked_count": len(roads["blocked"]),
                                "roads": {key: {"type": "MultiLineString", "coordinates": value} for key, value in roads.items()}},
            }
            path = output / f"{district.code}.json.gz"
            with gzip.open(path, "wt", encoding="utf-8") as stream:
                json.dump(data, stream, allow_nan=False)
            self.stdout.write(f"{district.code}: {len(routes)}/{len(zones)} synthetic stops served")
