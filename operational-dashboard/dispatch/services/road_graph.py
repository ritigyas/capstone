import networkx as nx
from django.db import transaction
from django.utils import timezone

from dispatch.models import District, RoadNode, RoadEdge


HIGHWAY_SPEED_KMPH = {
    "motorway": 80.0,
    "trunk": 60.0,
    "primary": 50.0,
    "secondary": 40.0,
    "tertiary": 30.0,
    "residential": 20.0,
    "unclassified": 22.0,
    "service": 15.0,
    "track": 10.0,
}


def _normalize_highway_tag(raw_tag):
    if isinstance(raw_tag, list):
        raw_tag = raw_tag[0] if raw_tag else "unclassified"
    if raw_tag not in HIGHWAY_SPEED_KMPH:
        return "unclassified"
    return raw_tag


def _is_oneway(raw_value):
    if isinstance(raw_value, list):
        return any(_is_oneway(value) for value in raw_value)
    if isinstance(raw_value, bool):
        return raw_value
    return str(raw_value).strip().lower() in {"yes", "true", "1", "-1"}


def build_and_persist_district_graph(district: District):
    import osmnx as ox

    boundary = district.boundary_geojson
    if boundary.get("type") == "Feature":
        polygon_geojson = boundary["geometry"]
    else:
        polygon_geojson = boundary

    from shapely.geometry import shape

    polygon = shape(polygon_geojson)
    graph = ox.graph_from_polygon(polygon, network_type="drive", simplify=True)
    graph = ox.add_edge_speeds(graph, hwy_speeds=HIGHWAY_SPEED_KMPH, fallback=25.0)
    graph = ox.add_edge_travel_times(graph)

    node_objs = {}
    with transaction.atomic():
        RoadEdge.objects.filter(district=district).delete()
        RoadNode.objects.filter(district=district).delete()

        node_batch = []
        for osm_node_id, node_data in graph.nodes(data=True):
            node_batch.append(
                RoadNode(
                    district=district,
                    osm_id=osm_node_id,
                    latitude=node_data["y"],
                    longitude=node_data["x"],
                )
            )
        created_nodes = RoadNode.objects.bulk_create(node_batch, batch_size=2000)
        for node in RoadNode.objects.filter(district=district):
            node_objs[node.osm_id] = node

        edge_batch = []
        for u, v, key, edge_data in graph.edges(keys=True, data=True):
            if u not in node_objs or v not in node_objs:
                continue
            geometry = edge_data.get("geometry")
            if geometry is not None:
                geometry_geojson = {
                    "type": "LineString",
                    "coordinates": list(geometry.coords),
                }
            else:
                u_node = node_objs[u]
                v_node = node_objs[v]
                geometry_geojson = {
                    "type": "LineString",
                    "coordinates": [
                        [u_node.longitude, u_node.latitude],
                        [v_node.longitude, v_node.latitude],
                    ],
                }
            highway_class = _normalize_highway_tag(edge_data.get("highway", "unclassified"))
            speed = edge_data.get("speed_kph", HIGHWAY_SPEED_KMPH.get(highway_class, 25.0))
            edge_batch.append(
                RoadEdge(
                    district=district,
                    osm_id=edge_data.get("osmid", 0) if not isinstance(edge_data.get("osmid"), list) else edge_data["osmid"][0],
                    u_node=node_objs[u],
                    v_node=node_objs[v],
                    geometry_geojson=geometry_geojson,
                    street_name=", ".join(edge_data.get("name", [])) if isinstance(edge_data.get("name"), list) else str(edge_data.get("name", "")),
                    length_m=edge_data.get("length", 0.0),
                    highway_class=highway_class,
                    default_speed_kmph=float(speed),
                    is_oneway=_is_oneway(edge_data.get("oneway", False)),
                )
            )
        RoadEdge.objects.bulk_create(edge_batch, batch_size=2000)
        district.last_synced_at = timezone.now()
        district.save(update_fields=["last_synced_at"])

    return {
        "district_id": district.id,
        "node_count": len(node_objs),
        "edge_count": len(edge_batch),
    }


def load_networkx_graph_from_db(district: District, only_non_submerged=True) -> nx.DiGraph:
    graph = nx.DiGraph()
    nodes = RoadNode.objects.filter(district=district)
    for node in nodes:
        graph.add_node(node.osm_id, lat=node.latitude, lon=node.longitude, db_id=node.id)

    edge_qs = RoadEdge.objects.filter(district=district).select_related("u_node", "v_node")
    if only_non_submerged:
        edge_qs = edge_qs.filter(is_submerged=False)

    for edge in edge_qs:
        graph.add_edge(
            edge.u_node.osm_id,
            edge.v_node.osm_id,
            db_id=edge.id,
            length_m=edge.length_m,
            travel_time_s=edge.travel_time_seconds,
            base_speed_kmph=max(float(edge.default_speed_kmph), 1.0),
            highway_class=edge.highway_class,
            geometry_geojson=edge.geometry_geojson,
        )
        if not edge.is_oneway:
            graph.add_edge(
                edge.v_node.osm_id,
                edge.u_node.osm_id,
                db_id=edge.id,
                length_m=edge.length_m,
                travel_time_s=edge.travel_time_seconds,
                base_speed_kmph=max(float(edge.default_speed_kmph), 1.0),
                highway_class=edge.highway_class,
                geometry_geojson=edge.geometry_geojson,
            )
    return graph


def find_nearest_node(district: District, latitude: float, longitude: float):
    import math

    best_node = None
    best_dist = float("inf")
    for node in RoadNode.objects.filter(district=district).only("osm_id", "latitude", "longitude"):
        d = (node.latitude - latitude) ** 2 + (node.longitude - longitude) ** 2
        if d < best_dist:
            best_dist = d
            best_node = node
    return best_node
