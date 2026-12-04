"""Build per-component products and operational relief clusters on a shared grid."""

import json

import numpy as np
import shapely
from rasterio.features import rasterize, shapes
from rasterio.warp import transform_geom
from scipy import ndimage
from scipy.spatial import cKDTree
from shapely.geometry import mapping, shape
from shapely.ops import unary_union
from shapely.strtree import STRtree

from dispatch.services.operational_impact import cluster_components, depth_summary, population_impact
from dispatch.services.assessment import rounded_partition
from dispatch.services.operational_roads import road_groups
from dispatch.services.population import estimate_exposure


def read_settlements(path, grid, boundary):
    if not path.exists():
        return [], []
    district = shape(transform_geom("EPSG:4326", grid.crs, boundary))
    raw = json.loads(path.read_text(encoding="utf-8-sig"))["features"]
    data, geometries = [], []
    for settlement in raw:
        geometry = shape(transform_geom("EPSG:4326", grid.crs, settlement["geometry"]))
        if not district.intersects(geometry):
            continue
        properties = settlement["properties"]
        data.append({"name": properties["name"], "type": properties.get("place"),
                     "source": properties["source"], "boundary_available": geometry.geom_type != "Point",
                     "population": properties.get("population"),
                     "vulnerability": properties.get("vulnerability")})
        geometries.append(geometry)
    return data, geometries


def settlement_overlay(records, places, fragments, labels, depth, grid, population_path, radius):
    tree = STRtree(fragments)
    row, col = np.nonzero(labels)
    x, y = grid.transform * (col + 0.5, row + 0.5)
    catchments = np.zeros_like(labels)
    point_ids = np.array([index for index, place in enumerate(places, 1) if place.geom_type == "Point"])
    if point_ids.size:
        coordinates = [(places[index - 1].x, places[index - 1].y) for index in point_ids]
        distances, nearest = cKDTree(coordinates).query(np.column_stack((x, y)), distance_upper_bound=radius)
        assigned = np.isfinite(distances)
        catchments[row[assigned], col[assigned]] = point_ids[nearest[assigned]]
    polygons = [(place, index) for index, place in enumerate(places, 1) if place.geom_type != "Point"]
    if polygons:
        # Polygon coverage takes precedence over proximity and every wet cell has one owner.
        boundary_ids = rasterize(polygons, out_shape=labels.shape, transform=grid.transform, dtype="int32")
        has_polygon = (boundary_ids > 0) & (labels > 0)
        catchments[has_polygon] = boundary_ids[has_polygon]
    weights, _ = estimate_exposure(population_path, catchments, catchments > 0, depth,
                                   grid.transform, grid.crs, len(places))
    people = rounded_partition(weights)
    matches = []
    for index, (record, place) in enumerate(zip(records, places), 1):
        overlapping = tree.query(place, predicate="intersects")
        if len(overlapping) or people[index]:
            matches.append({**record, "flood_components": len(overlapping), "estimated_direct_residents": int(people[index]),
                            "geometry_geojson": transform_geom(grid.crs, "EPSG:4326", mapping(place))})
    return {"mapped": len(records), "intersections": matches,
            "status": f"Flood exposure uses settlement boundaries where provided and nearest mapped points within {radius} m elsewhere. "
                      "Point-based assignments are approximate. Settlement population totals are unavailable."}


def products(labels, depth, district, grid, config, population_path, settlements, topology):
    positive = labels > 0
    geometry = {int(key): value for value, key in shapes(labels.astype(np.int32), mask=positive, transform=grid.transform)}
    features = [{"type": "Feature", "geometry": transform_geom(grid.crs, "EPSG:4326", value),
                 "properties": {"zone_id": key}} for key, value in geometry.items()]
    fragments = [shapely.make_valid(shape(value)) for value in geometry.values()]
    mask_area = int(positive.sum()) * grid.cell_area_km2
    vector_area = sum(item.area for item in fragments) / 1_000_000
    if not np.isclose(mask_area, vector_area, atol=1e-8, rtol=0):
        raise ValueError("The flood vector and raster areas disagree.")

    impact, exclusive = population_impact(labels, depth, district, grid, population_path, config["distance_bands_m"])
    settlement_data, settlement_geometry = settlements
    if settlement_geometry:
        impact["settlements"] = settlement_overlay(settlement_data, settlement_geometry, fragments, labels, depth,
                                                   grid, population_path, config["settlement_catchment_m"])
    else:
        impact["settlements"] = {"mapped": None, "intersections": [],
                                 "status": "Named settlement geometry and reliable settlement population unavailable."}
    connectivity = road_groups(geometry, topology, config["routing"]["max_access_gap_m"])
    groups = cluster_components(geometry, exclusive, config["cluster_distance_m"],
                                [g for g in settlement_geometry if g.geom_type != "Point"], connectivity)
    depths = ndimage.find_objects(labels)
    sizes = np.bincount(labels.ravel())
    clusters = []
    for cluster_id, component_ids in enumerate(groups, 1):
        geom = unary_union([shapely.make_valid(shape(geometry[index])) for index in component_ids])
        pin = shape(transform_geom(grid.crs, "EPSG:4326", mapping(geom.representative_point())))
        served = exclusive[:, component_ids].sum(axis=1)
        cumulative = served.cumsum()
        pixels = []
        for index in component_ids:
            window = depths[index - 1]
            values = depth[window][labels[window] == index]
            pixels.append(values[values >= 0])
        summary = depth_summary(np.concatenate(pixels))
        context = [record for record, place in zip(settlement_data, settlement_geometry) if place.intersects(geom)]
        vulnerability = [row["vulnerability"] for row in context if row["vulnerability"] is not None]
        clusters.append({
            "id": cluster_id, "name": f"Relief cluster {cluster_id}",
            "component_count": len(component_ids), "geometry_geojson": transform_geom(grid.crs, "EPSG:4326", mapping(geom)),
            "centroid_latitude": pin.y, "centroid_longitude": pin.x,
            "area_km2": float(sizes[component_ids].sum() * grid.cell_area_km2),
            "population_affected": int(served[0]), "mean_depth_m": summary["mean"], "median_depth_m": summary["median"],
            "p95_depth_m": summary["p95"], "max_depth_m": None,
            "location_address": ", ".join(row["name"] for row in context[:3]) or "Operational delivery area",
            "vulnerability": max(vulnerability) if vulnerability else None,
            "population_bands": [{"radius_m": band["radius_m"], "exclusive": int(value), "cumulative": int(total)}
                                 for band, value, total in zip(impact["bands"], served, cumulative)],
        })
    if any(sum(zone["population_bands"][index]["exclusive"] for zone in clusters) != band["exclusive"]
           for index, band in enumerate(impact["bands"])):
        raise ValueError("Population bands do not reconcile to relief clusters.")
    return {"type": "FeatureCollection", "features": features}, mask_area, clusters, impact
