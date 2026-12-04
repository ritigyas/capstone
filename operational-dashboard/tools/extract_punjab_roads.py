"""Extract directed, public motor-vehicle road segments from a Geofabrik OSM PBF."""

import argparse
import gzip
import json
from pathlib import Path

import osmium

ROOT = Path(__file__).resolve().parents[1]
ROAD_CLASSES = {
    "motorway", "trunk", "primary", "secondary", "tertiary", "residential",
    "unclassified", "living_street", "service", "road",
}
RESTRICTED = {"no", "private", "agricultural", "forestry", "customers", "delivery", "destination"}
BOUNDS = (74.42, 31.20, 75.90, 32.60)


def in_region(coordinate):
    x, y = coordinate
    west, south, east, north = BOUNDS
    return west <= x <= east and south <= y <= north


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pbf", type=Path)
    args = parser.parse_args()
    output = ROOT / "data/roads/punjab_osm_segments.json.gz"
    processor = osmium.FileProcessor(args.pbf).with_locations().with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
    segments = []
    for way in processor:
        highway = way.tags.get("highway", "")
        access = next((way.tags[key] for key in ("motorcar", "motor_vehicle", "vehicle", "access") if key in way.tags), "")
        if highway.removesuffix("_link") not in ROAD_CLASSES or access in RESTRICTED or way.tags.get("area") == "yes":
            continue
        if highway == "service" and way.tags.get("service") in {"driveway", "parking_aisle", "drive-through"}:
            continue
        nodes = [(node.ref, (node.lon, node.lat)) if node.location.valid() else (None, None) for node in way.nodes]
        if not any(point and in_region(point) for _, point in nodes):
            continue
        oneway = way.tags.get("oneway:motorcar", way.tags.get("oneway", "")).lower()
        direction = -1 if oneway in {"-1", "reverse"} else int(
            oneway in {"yes", "true", "1"}
            or (not oneway and (highway in {"motorway", "motorway_link"} or way.tags.get("junction") in {"roundabout", "circular"}))
        )
        name = way.tags.get("name:en", way.tags.get("name", way.tags.get("ref", "")))
        for (u, a), (v, b) in zip(nodes, nodes[1:]):
            if a and b and u != v and a != b and (in_region(a) or in_region(b)):
                segments.append((u, v, a, b, highway, direction, name))
    if not segments:
        raise ValueError("The PBF contains no motor roads in the Punjab case-study bounds")
    with osmium.io.Reader(str(args.pbf)) as reader:
        timestamp = reader.header().get("osmosis_replication_timestamp")
    output.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(output, "wt", compresslevel=6, encoding="utf-8") as destination:
        json.dump({"source": "Geofabrik Northern Zone / OpenStreetMap", "snapshot": timestamp, "segments": segments}, destination, ensure_ascii=False, separators=(",", ":"))
    print(f"{output} ({len(segments):,} segments, {timestamp})")


if __name__ == "__main__":
    main()
