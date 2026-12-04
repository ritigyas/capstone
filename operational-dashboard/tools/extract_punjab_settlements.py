"""Extract named OSM places from the same Geofabrik snapshot used for roads."""

import argparse
import json
from pathlib import Path

import osmium
import shapely
from shapely.geometry import Point, shape
from shapely.ops import unary_union

PLACE_TYPES = {"city", "town", "village", "hamlet", "isolated_dwelling"}
CODES = {"Amritsar", "Gurdaspur"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("pbf", type=Path)
    parser.add_argument("boundary", type=Path)
    parser.add_argument("output", type=Path)
    args = parser.parse_args()
    collection = json.loads(args.boundary.read_text(encoding="utf-8-sig"))
    boundaries = [shape(row["geometry"]) for row in collection["features"]
                  if CODES.intersection(row["properties"].values())]
    district = unary_union(boundaries)
    shapely.prepare(district)
    features = []
    processor = (osmium.FileProcessor(args.pbf, osmium.osm.NODE)
                 .with_filter(osmium.filter.KeyFilter("place")))
    for node in processor:
        tags = node.tags
        if tags.get("place") not in PLACE_TYPES or not tags.get("name") or not node.location.valid():
            continue
        coordinate = [node.location.lon, node.location.lat]
        if not district.covers(Point(coordinate)):
            continue
        features.append({"type": "Feature", "geometry": {"type": "Point", "coordinates": coordinate},
                         "properties": {"name": tags["name"], "place": tags["place"], "osm_id": int(node.id),
                                        "source": "OpenStreetMap contributors via Geofabrik Northern Zone"}})
    if not features:
        raise ValueError("No named OSM places found within the selected district boundaries.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps({"type": "FeatureCollection", "features": features}, ensure_ascii=False),
                           encoding="utf-8")
    print(f"Extracted {len(features)} mapped settlement points.")


if __name__ == "__main__":
    main()
