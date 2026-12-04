from django.conf import settings

from dispatch.models import Cluster
from dispatch.services.pruning import compute_islanded_nodes, isolation_index_for_node
from dispatch.services.road_graph import load_networkx_graph_from_db, find_nearest_node


def _minmax_normalize(values):
    if not values:
        return {}
    lo, hi = min(values.values()), max(values.values())
    if hi - lo < 1e-9:
        return {k: 0.0 for k in values}
    return {k: (v - lo) / (hi - lo) for k, v in values.items()}


def recompute_cluster_priorities(district, flood_event, only_non_submerged=True):
    weights = settings.PRECISION_RELIEF["PRIORITY_WEIGHTS"]
    clusters = list(Cluster.objects.filter(district=district, flood_event=flood_event))
    if not clusters:
        return []

    islanded_nodes, reachable_nodes, live_graph = compute_islanded_nodes(district, only_non_submerged=only_non_submerged)
    full_graph = load_networkx_graph_from_db(district, only_non_submerged=False)

    population_raw = {}
    depth_raw = {}
    rate_raw = {}
    isolation_raw = {}

    for cluster in clusters:
        if cluster.nearest_road_node_osm_id is None:
            node = find_nearest_node(district, cluster.centroid_latitude, cluster.centroid_longitude)
            cluster.nearest_road_node_osm_id = node.osm_id if node else None

        population_raw[cluster.id] = cluster.population_affected
        depth_raw[cluster.id] = cluster.flood_depth_m if cluster.flood_depth_m is not None else 0.0
        rate_raw[cluster.id] = cluster.rate_of_rise

        if cluster.nearest_road_node_osm_id is None:
            isolation_raw[cluster.id] = 1.0
        elif cluster.nearest_road_node_osm_id in islanded_nodes:
            isolation_raw[cluster.id] = 1.0
            cluster.status = "isolated"
        else:
            isolation_raw[cluster.id] = isolation_index_for_node(
                cluster.nearest_road_node_osm_id, reachable_nodes, live_graph, full_graph
            )
            if cluster.status == "isolated":
                cluster.status = "at_risk"

    population_norm = _minmax_normalize(population_raw)
    depth_norm = _minmax_normalize(depth_raw)
    rate_norm = _minmax_normalize(rate_raw)

    for cluster in clusters:
        isolation_value = isolation_raw[cluster.id]
        score = (
            weights["population"] * population_norm.get(cluster.id, 0.0)
            + weights["flood_depth"] * depth_norm.get(cluster.id, 0.0)
            + weights["rate_of_rise"] * rate_norm.get(cluster.id, 0.0)
            + weights["isolation"] * isolation_value
        )
        cluster.isolation_index = isolation_value
        cluster.priority_score = round(score, 6)
        if cluster.status == "normal" and score > 0.15:
            cluster.status = "at_risk"

    Cluster.objects.bulk_update(clusters, ["isolation_index", "priority_score", "status", "nearest_road_node_osm_id"])
    return sorted(clusters, key=lambda c: c.priority_score, reverse=True)
