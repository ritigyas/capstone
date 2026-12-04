"""District exposure, robust terrain depth and relief cluster scoring."""

import math

import numpy as np
from scipy import ndimage
from shapely.geometry import shape
from shapely.strtree import STRtree

from dispatch.services.assessment import rounded_partition
from dispatch.services.population import estimate_exposure


def depth_summary(values):
    if not values.size:
        return {"mean": None, "median": None, "p95": None}
    return dict(zip(("mean", "median", "p95"), map(float, (values.mean(), *np.percentile(values, [50, 95])))))


def robust_depth(labels, dem, district, sampling, config):
    """Compare each pixel to a local low-quartile rim within its flood component."""
    wet = labels > 0
    valid = district & np.isfinite(dem) & (dem != -9999)
    surface = np.where(valid, dem, np.nan)
    # Replace missing values only for the local terrain residual diagnostic.
    _, nearest_valid = ndimage.distance_transform_edt(~valid, return_indices=True)
    local_median = ndimage.median_filter(surface[tuple(nearest_valid)], size=3)
    residual = np.abs(surface - local_median)
    deviations = residual[valid]
    typical = float(np.median(deviations)) if deviations.size else 0
    mad = float(np.median(np.abs(deviations - typical))) if deviations.size else 0
    limit = max(config["terrain_min_residual_m"], typical + config["terrain_outlier_sigma"] * 1.4826 * mad)
    outlier = valid & (residual > limit)
    usable = valid & ~outlier

    depth = np.full(labels.shape, -9999, dtype=np.float32)
    halo = int(math.ceil(config["window_m"] / min(sampling))) + 1
    size = 2 * int(math.floor(config["window_m"] / max(sampling))) + 1
    minimum = config["min_rim_cells"]
    step = max(1, size // 2)
    for index, component_slice in enumerate(ndimage.find_objects(labels), 1):
        window = tuple(slice(max(0, axis.start - halo), min(length, axis.stop + halo))
                       for axis, length in zip(component_slice, labels.shape))
        component = labels[window] == index
        rim = ndimage.binary_dilation(component) & ~wet[window] & usable[window]
        if rim.sum() < minimum:
            continue
        distances = ndimage.distance_transform_edt(~rim, sampling=sampling)
        candidates = component & usable[window] & (distances <= config["rim_support_m"])
        view = depth[window]
        heights = dem[window]
        rows, cols = np.nonzero(candidates)
        bounds = np.unique(np.stack((rows // step, cols // step), axis=1), axis=0)
        for row_bin, col_bin in bounds:
            row, col = row_bin * step, col_bin * step
            target = np.s_[row:row + step, col:col + step]
            sample = np.s_[max(0, row - step):row + 2 * step, max(0, col - step):col + 2 * step]
            rim_values = heights[sample][rim[sample]]
            if rim_values.size >= minimum:
                level = np.percentile(rim_values, config["rim_percentile"])
                cell_depth = level - heights[target]
                supported = candidates[target] & (cell_depth >= 0)
                view[target][supported] = cell_depth[supported]
    result = {
        "vertical_units": "metres, EGM2008 orthometric",
        "terrain_local_residual_limit_m": limit,
        "flood_pixels_flagged_as_local_dem_outliers": int((outlier & wet).sum()),
        "district_dem_residual_p95_m": float(np.percentile(deviations, 95)) if deviations.size else None,
        "supported_share": float((depth >= 0).sum() / max(1, wet.sum())),
        "method": "Component-specific local lower-quartile rim; DEM artifacts and unresolved surfaces remain unknown.",
    }
    return depth, result


def population_impact(labels, depths, district, grid, population_path, bands):
    """Assign every sampled resident to one nearest component and distance band."""
    wet = labels > 0
    distance, nearest = ndimage.distance_transform_edt(~wet, sampling=(-grid.transform.e, grid.transform.a),
                                                       return_indices=True)
    component_count = int(labels.max())
    owners = labels[tuple(nearest)]
    bands_index = np.searchsorted(bands, distance, side="left") + 1
    bands_index[wet] = 0
    stride = component_count + 1
    combined = owners + stride * bands_index
    extent = district & (distance <= bands[-1]) & (owners > 0)
    weights, _ = estimate_exposure(population_path, combined, extent, depths, grid.transform, grid.crs,
                                   stride * len(bands) + component_count)
    counts = weights.reshape(len(bands) + 1, stride)
    people = np.stack([rounded_partition(band) for band in counts])
    exclusive = people.sum(axis=1).tolist()
    rows = [{"radius_m": 0, "exclusive": exclusive[0], "cumulative": exclusive[0]}]
    for radius, value in zip(bands, exclusive[1:]):
        rows.append({"radius_m": radius, "exclusive": value, "cumulative": rows[-1]["cumulative"] + value})
    return {"bands": rows, "direct": exclusive[0], "source": "GHS-POP 2025, 100 m grid"}, people


def cluster_components(geometries, people, distance, settlements=(), road_groups=None):
    """Group nearby occupied components; a common settlement can also join components."""
    candidates = [key for key in sorted(geometries) if people[:, key].sum()]
    if not candidates:
        return []
    polys = [shape(geometries[index]) for index in candidates]
    tree = STRtree(polys)
    parents = list(range(len(polys)))
    road_groups = road_groups or {}

    def root(index):
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def join(first, second):
        first, second = root(first), root(second)
        a, b = (road_groups.get(candidates[item]) for item in (first, second))
        if a is None:
            parents[first] = second
        elif b is None or a == b:
            parents[second] = first

    for index, polygon in enumerate(polys):
        for other in tree.query(polygon, predicate="dwithin", distance=distance):
            if other < index:
                join(index, int(other))
    for settlement in settlements:
        matches = tree.query(settlement, predicate="intersects")
        if len(matches):
            for other in matches[1:]:
                join(int(matches[0]), int(other))

    groups = {}
    for index, key in enumerate(candidates):
        groups.setdefault(root(index), []).append(key)
    return list(groups.values())


def severity(cluster, config):
    anchors = config["anchors"]
    features = {
        "population": min(cluster["population_affected"] / anchors["population"], 1),
        "depth": min(cluster["p95_depth_m"] / anchors["depth"], 1) if cluster["p95_depth_m"] is not None else None,
        "area": min(cluster["area_km2"] / anchors["area"], 1),
        "vulnerability": cluster.get("vulnerability"),
        "access": {"connected": 0, "detour": 0.5, "potentially_isolated": 1}.get(cluster.get("access")),
        "isolation": (float(cluster["access"] == "potentially_isolated")
                      if cluster.get("access") in {"connected", "detour", "potentially_isolated"} else None),
    }

    def weighted(weights):
        used = {key: weight for key, weight in weights.items() if features[key] is not None}
        return sum(features[key] * weight for key, weight in used.items()) / sum(used.values())

    weights = config["weights"]
    score = weighted(weights)
    priority = next((name for name, threshold in config["thresholds"].items() if score >= threshold), "low")
    sensitivity = [weighted({**weights, key: weights[key] * factor})
                   for key in weights if features[key] is not None for factor in (0.75, 1.25)]
    return {"score": round(score, 4), "priority": priority, "features": features,
            "sensitivity": [round(min(sensitivity), 4), round(max(sensitivity), 4)]}
