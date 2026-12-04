from django.conf import settings
from django.utils import timezone
from shapely.geometry import shape, LineString
from shapely.ops import unary_union
from shapely.ops import transform as transform_geometry
from pyproj import Transformer
import networkx as nx

from dispatch.models import District, FloodEvent, RoadEdge, RoadNode, SeniorAuthorityBuilding


def _flood_polygon_union(flood_event: FloodEvent):
    mask = flood_event.mask_geojson
    geometries = []
    source_crs = mask.get("source_crs_epsg") or mask.get("crs_epsg") or "EPSG:4326"
    if isinstance(source_crs, int):
        source_crs = f"EPSG:{source_crs}"
    to_wgs84 = Transformer.from_crs(source_crs, "EPSG:4326", always_xy=True).transform

    if mask.get("type") == "FeatureCollection":
        for feature in mask.get("features", []):
            geom = transform_geometry(to_wgs84, shape(feature["geometry"]))
            if not geom.is_valid:
                geom = geom.buffer(0)
            geometries.append(geom)
    elif mask.get("type") == "Feature":
        geom = transform_geometry(to_wgs84, shape(mask["geometry"]))
        geometries.append(geom.buffer(0) if not geom.is_valid else geom)
    else:
        geom = transform_geometry(to_wgs84, shape(mask))
        geometries.append(geom.buffer(0) if not geom.is_valid else geom)

    if not geometries:
        return None
    return unary_union(geometries)


def prune_district_graph(district: District, flood_event: FloodEvent):
    cfg = settings.PRECISION_RELIEF
    flood_union = _flood_polygon_union(flood_event)
    if flood_union is None or flood_union.is_empty:
        RoadEdge.objects.filter(district=district).update(
            is_submerged=False,
            submersion_overlap_ratio=0.0,
            last_flood_event=flood_event,
            last_pruned_at=timezone.now(),
        )
        return {"pruned_edge_count": 0, "total_edges": RoadEdge.objects.filter(district=district).count()}

    boundary = district.boundary_geojson
    boundary_geometry = shape(boundary["geometry"] if boundary.get("type") == "Feature" else boundary)
    center = boundary_geometry.representative_point()
    zone = max(1, min(60, int((center.x + 180) // 6) + 1))
    metric_epsg = (32600 if center.y >= 0 else 32700) + zone
    to_metric = Transformer.from_crs("EPSG:4326", f"EPSG:{metric_epsg}", always_xy=True).transform
    flood_union_metric = transform_geometry(to_metric, flood_union) if flood_union is not None else None
    buffer_tolerance_m = float(cfg["EDGE_BUFFER_TOLERANCE_M"])
    overlap_threshold = cfg["SUBMERGED_OVERLAP_THRESHOLD"]

    edges = list(RoadEdge.objects.filter(district=district).select_related("u_node", "v_node"))
    newly_pruned = 0
    newly_restored = 0
    pruned_count = 0
    now = timezone.now()

    for edge in edges:
        coords = edge.geometry_geojson.get("coordinates", [])
        if len(coords) < 2:
            overlap_ratio = 0.0
        else:
            line_metric = transform_geometry(to_metric, LineString(coords))
            buffered_line = line_metric.buffer(buffer_tolerance_m)
            if not buffered_line.intersects(flood_union_metric):
                overlap_ratio = 0.0
            else:
                intersection = buffered_line.intersection(flood_union_metric)
                overlap_ratio = intersection.area / buffered_line.area if buffered_line.area > 0 else 0.0

        is_submerged_now = overlap_ratio >= overlap_threshold
        if is_submerged_now and not edge.is_submerged:
            newly_pruned += 1
        elif edge.is_submerged and not is_submerged_now:
            newly_restored += 1
        pruned_count += int(is_submerged_now)
        edge.is_submerged = is_submerged_now
        edge.submersion_overlap_ratio = overlap_ratio
        edge.last_flood_event = flood_event
        edge.last_pruned_at = now

    RoadEdge.objects.bulk_update(
        edges, ["is_submerged", "submersion_overlap_ratio", "last_flood_event", "last_pruned_at"], batch_size=2000
    )

    return {
        "pruned_edge_count": pruned_count,
        "newly_pruned_edge_count": newly_pruned,
        "restored_edge_count": newly_restored,
        "total_edges": len(edges),
        "flood_event_id": flood_event.id,
    }


def compute_islanded_nodes(district: District, only_non_submerged=True):
    from dispatch.services.road_graph import load_networkx_graph_from_db

    live_graph = load_networkx_graph_from_db(district, only_non_submerged=only_non_submerged)
    sabs = SeniorAuthorityBuilding.objects.filter(district=district, is_active=True)

    reachable_from_any_sab = set()
    for sab in sabs:
        if sab.nearest_road_node_osm_id is None:
            continue
        if sab.nearest_road_node_osm_id not in live_graph:
            continue
        reachable = nx.descendants(live_graph, sab.nearest_road_node_osm_id)
        reachable.add(sab.nearest_road_node_osm_id)
        reachable_from_any_sab |= reachable

    all_nodes = set(live_graph.nodes())
    islanded_nodes = all_nodes - reachable_from_any_sab
    return islanded_nodes, reachable_from_any_sab, live_graph


def isolation_index_for_node(node_osm_id, reachable_from_any_sab, live_graph, full_graph):
    if node_osm_id not in full_graph:
        return 1.0
    if node_osm_id in reachable_from_any_sab:
        degree_live = live_graph.degree(node_osm_id) if node_osm_id in live_graph else 0
        degree_full = full_graph.degree(node_osm_id)
        if degree_full == 0:
            return 0.0
        connectivity_ratio = degree_live / degree_full
        return max(0.0, 1.0 - connectivity_ratio) * 0.5
    return 1.0
