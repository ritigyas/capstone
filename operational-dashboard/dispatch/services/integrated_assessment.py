"""Read the installed assessment and derive operational map and route views."""

from functools import lru_cache
import gzip
import json
from pathlib import Path
from types import SimpleNamespace
import warnings

from django.conf import settings
import networkx as nx
import numpy as np
import rasterio
from rasterio.errors import NotGeoreferencedWarning
from rasterio.io import MemoryFile
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform_bounds

from dispatch.services.assessment import load_reference
from dispatch.services.case_study_routing import district_network, path_details, path_to, screen_network

DEPTH_CLASSES = (
    (1, "Low", "Below 0.3 m", (102, 210, 232, 220)),
    (2, "Moderate", "0.3 to <1 m", (45, 153, 209, 225)),
    (3, "High", "1 to 2 m", (114, 91, 205, 230)),
    (4, "Severe", "Above 2 m", (169, 49, 111, 235)),
    (255, "Unknown", "Insufficient depth support", (108, 125, 143, 200)),
)
ACCESS_LABELS = {
    "connected": "Modeled access available", "detour": "Modeled detour",
    "potentially_isolated": "Potentially isolated", "unknown": "Access undetermined",
}
ROUTE_OBJECTIVES = {"time": "Shortest modeled travel time", "distance": "Shortest road distance"}


def assessment_for(code):
    try:
        product = load_reference(code)
    except (OSError, ValueError, EOFError):
        return None
    if (product and product.get("assessment_mode") == "reference" and not product.get("simulated")
            and product.get("district", {}).get("code") == code):
        return product
    return None


def version(product):
    return f"{Path(settings.PRECISION_RELIEF_REFERENCE_ASSESSMENT).name} · {product['input_fingerprint'][:10]}"


def zone_exposure(zone, radius=500):
    return next((band["cumulative"] for band in zone["population_bands"] if band["radius_m"] == radius), None)


def raster_paths(code):
    root = Path(settings.PRECISION_RELIEF_REFERENCE_ASSESSMENT) / code
    return root / "reference_mask.tif", root / "severity.tif"


def raster_cache_key(paths):
    return tuple((path, path.stat().st_mtime_ns) for path in paths)


@lru_cache(maxsize=4)
def depth_distribution(key):
    (mask, _), (severity, _) = key
    with rasterio.open(mask) as footprint, rasterio.open(severity) as raster:
        if (footprint.crs, footprint.transform, footprint.shape) != (raster.crs, raster.transform, raster.shape):
            raise ValueError("Assessment severity and footprint grids differ.")
        wet = footprint.read(1) == 1
        values = raster.read(1)[wet]
        pixel_km2 = abs(raster.transform.determinant) / 1_000_000
    counts = {code: int(np.count_nonzero(values == code)) for code, *_ in DEPTH_CLASSES}
    counts[255] += int(values.size) - sum(counts.values())
    return [
        {"name": name, "range": label, "area": counts[code] * pixel_km2,
         "share": 100 * counts[code] / max(1, values.size),
         "color": "#%02x%02x%02x" % color[:3]}
        for code, name, label, color in DEPTH_CLASSES
    ]


@lru_cache(maxsize=4)
def severity_image(key):
    (mask, _), (severity, _) = key
    with rasterio.open(mask) as footprint, rasterio.open(severity) as raster:
        if (footprint.crs, footprint.transform, footprint.shape) != (raster.crs, raster.transform, raster.shape):
            raise ValueError("Assessment severity and footprint grids differ.")
        image = raster.read(1)
        image[footprint.read(1) != 1] = 0
        affine, width, height = calculate_default_transform(
            raster.crs, "EPSG:3857", raster.width, raster.height, *raster.bounds,
        )
        web = np.zeros((height, width), dtype=np.uint8)
        reproject(image, web, src_transform=raster.transform, src_crs=raster.crs,
                  dst_transform=affine, dst_crs="EPSG:3857", resampling=Resampling.nearest)
    palette = np.zeros((256, 4), dtype=np.uint8)
    for code, _, _, color in DEPTH_CLASSES:
        palette[code] = color
    rgba = np.moveaxis(palette[web], -1, 0)
    # Leaflet receives the georeferencing separately as EPSG:4326 bounds.
    with MemoryFile() as buffer, warnings.catch_warnings():
        warnings.simplefilter("ignore", NotGeoreferencedWarning)
        with buffer.open(driver="PNG", width=width, height=height, count=4, dtype="uint8") as png:
            png.write(rgba)
        contents = buffer.read()
    west, south, east, north = transform_bounds("EPSG:3857", "EPSG:4326", *array_bounds(height, width, affine))
    return contents, [[south, west], [north, east]]


@lru_cache(maxsize=1)
def approach_graph(key, boundary_json, snapshot):
    (source, _), (mask, _) = key
    with gzip.open(source, "rt", encoding="utf-8") as stream:
        roads = json.load(stream)
    if roads["snapshot"] != snapshot:
        raise OSError("The road extract does not match the installed assessment.")
    network = district_network(roads["segments"], json.loads(boundary_json))
    full = network[0]
    screened, _ = screen_network(SimpleNamespace(depth_raster_path=mask), network)
    return full, screened


def compare_approach(product, depot, zone, objective):
    if not zone.get("access_node_id"):
        return None
    origin, destination = depot["node"], zone["access_node_id"]
    if origin == destination:
        return None
    code = product["district"]["code"]
    mask, _ = raster_paths(code)
    roads = settings.BASE_DIR / "data/roads/punjab_osm_segments.json.gz"
    full, screened = approach_graph(raster_cache_key((roads, mask)), json.dumps(product["district"]["boundary_geojson"]),
                                    product["road_access"]["snapshot"])
    weight = "length" if objective == "distance" else "seconds"
    if origin not in full or destination not in full or not screened.out_degree(destination):
        return None

    def route(graph):
        nodes = nx.shortest_path(graph, origin, destination, weight=weight)
        return path_details(graph, nodes)

    try:
        baseline, recommended = route(full), route(screened)
    except nx.NetworkXNoPath:
        return None
    return {
        "baseline": baseline, "recommended": recommended,
        "distance_change": round(recommended["distance_km"] - baseline["distance_km"], 2),
        "minutes_change": round(recommended["minutes"] - baseline["minutes"], 1),
        "staging": list(full.nodes[destination]["coordinate"]),
        "destination": [zone["centroid_longitude"], zone["centroid_latitude"]],
        "origin": depot["coordinate"],
        "access_gap_m": zone.get("access_gap_m"),
        "status": "Modeled detour" if baseline["geometry"] != recommended["geometry"] else "Modeled road access available",
    }


def stored_approach(product, depot, zone, objective):
    """Use the released office approach on hosts without the optional road extract."""
    saved = product["road_access"]["routes"].get(str(zone["id"]))
    if objective != "time" or depot["node"] != product["road_access"]["origin_node_id"] or not saved:
        return None
    recommended = saved["route"]
    baseline = saved["baseline"] or recommended
    return {
        "baseline": baseline, "recommended": recommended,
        "distance_change": round(recommended["distance_km"] - baseline["distance_km"], 2),
        "minutes_change": round(recommended["minutes"] - baseline["minutes"], 1),
        "origin": recommended["geometry"]["coordinates"][0],
        "staging": recommended["geometry"]["coordinates"][-1],
        "destination": [zone["centroid_longitude"], zone["centroid_latitude"]],
        "access_gap_m": saved["access_gap_m"],
        "status": "Modeled detour" if saved["baseline"] else "Modeled road access available",
    }

