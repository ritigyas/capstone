"""Build an evidence-constrained event footprint and GHSL impact estimates."""

import gzip
import json
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from rasterio.features import geometry_mask, shapes
from rasterio.warp import Resampling, reproject, transform_geom
from scipy.ndimage import distance_transform_edt
from shapely.geometry import mapping, shape

from dispatch.models import District
from dispatch.services.population import estimate_exposure

SOURCE = "https://bhuvan-app1.nrsc.gov.in/disaster/usrtasks/flood/flood.php?uname=empty"
HELD_OUT = "pb_2025_04_09_06"
SUPPORT_M = 90
MODELS = ("unet_sar", "prithvi_optical")


def distance_to(mask, sampling):
    return distance_transform_edt(~mask, sampling=sampling) if mask.any() else np.full(mask.shape, np.inf)


def evidence_assisted(observed, predictions, sampling):
    return observed | (predictions & (distance_to(observed, sampling) <= SUPPORT_M))


def overlap(prediction, reference):
    shared = int(np.count_nonzero(prediction & reference))
    positive = int(np.count_nonzero(reference))
    union = int(np.count_nonzero(prediction | reference))
    return {"mapped_flood_recovered": shared / positive if positive else None,
            "positive_iou": shared / union if union else None}


def polygons(mask, transform, crs):
    geometries = [
        mapping(shape(geometry).simplify(8, preserve_topology=True))
        for geometry, _ in shapes(mask.astype("uint8"), mask=mask, transform=transform)
    ]
    return {"type": "FeatureCollection", "features": [
        {"type": "Feature", "properties": {}, "geometry": transform_geom(crs, "EPSG:4326", item, precision=6)}
        for item in geometries
    ]}


class Command(BaseCommand):
    help = "Generate Punjab flood extent and population estimates from published NRSC snapshots"

    def handle(self, *args, **options):
        root = Path(settings.BASE_DIR)
        sources = sorted((root / "data/nrsc").glob("pb_2025_*.tif"))
        dates = {item: datetime.strptime(item.stem, "pb_%Y_%d_%m_%H") for item in sources}
        if not any(item.stem == HELD_OUT for item in sources) or len(sources) < 3:
            raise CommandError("Supply at least three published NRSC snapshots including 4 September.")
        reserved = next(dates[item] for item in sources if item.stem == HELD_OUT)
        if not any(date < reserved for date in dates.values()):
            raise CommandError("Supply at least one snapshot before 4 September for the temporal check.")

        grid_path = root / "data/population/ghsl_2025_punjab_100m.tif"
        output = root / "data/event_assessment"
        output.mkdir(exist_ok=True)
        for district in District.objects.filter(code__in=["ASR2025", "GSP2025"]):
            self.assess(district, dates, reserved, grid_path, output)

    def assess(self, district, dates, reserved, grid_path, output):
        predictions = {}
        grid = None
        for model in MODELS:
            event = district.flood_events.filter(source_model=model).exclude(depth_raster_path="").order_by("-ingested_at").first()
            if event is None:
                raise CommandError(f"No depth raster for {district.name} {model}.")
            with rasterio.open(event.depth_raster_path) as raster:
                current = (raster.transform, raster.crs, raster.shape)
                if grid is not None and grid != current:
                    raise CommandError(f"{district.name} model rasters must share a projected grid.")
                grid = current
                depth = raster.read(1, masked=True).filled(-1)
                predictions[model] = np.isfinite(depth) & (depth >= 0)
        transform, crs, dimensions = grid
        if crs is None or not crs.is_projected or crs.linear_units != "metre" or transform.b or transform.d:
            raise CommandError("The case-study grid must have unrotated metre units.")
        sampling = (abs(transform.e), abs(transform.a))
        cell_area = sampling[0] * sampling[1] / 1_000_000
        boundary = district.boundary_geojson.get("geometry", district.boundary_geojson)
        projected = transform_geom("EPSG:4326", crs, boundary)
        inside = geometry_mask([projected], dimensions, transform, invert=True)

        observed = np.zeros(dimensions, dtype=bool)
        early = observed.copy()
        before_holdout = observed.copy()
        observations = []
        for path, date in sorted(dates.items(), key=lambda item: item[1]):
            with rasterio.open(path) as source:
                values = source.read(1, masked=True).filled(0)
                if source.crs is None or np.any((values != 0) & (values != 1)):
                    raise CommandError(f"Unexpected NRSC raster classes or CRS in {path.name}.")
                aligned = np.zeros(dimensions, dtype="uint8")
                reproject(values, aligned, src_transform=source.transform, src_crs=source.crs,
                          dst_transform=transform, dst_crs=crs, src_nodata=0, dst_nodata=0,
                          resampling=Resampling.nearest)
            wet = (aligned == 1) & inside
            if date < reserved:
                early |= wet
            if date == reserved:
                before_holdout = wet
            observed |= wet
            observations.append({"layer": path.stem, "date": date.isoformat(timespec="minutes"),
                                 "area_km2": round(np.count_nonzero(wet) * cell_area, 2)})
        proposal = np.logical_or.reduce(list(predictions.values())) & inside
        assisted = evidence_assisted(observed, proposal, sampling)
        prior_assisted = evidence_assisted(early, proposal, sampling)
        distance = distance_to(observed, sampling)
        zones = np.select(
            [observed, assisted, distance <= 100, distance <= 250, distance <= 500],
            [1, 2, 3, 4, 5],
            default=0,
        )
        zones[~inside] = 0
        residents, _ = estimate_exposure(grid_path, zones, zones > 0, np.zeros(dimensions, dtype="uint8"), transform, crs, 5)

        result = {
            "source_url": SOURCE,
            "support_metres": SUPPORT_M,
            "scenes": observations,
            "observed_area_km2": round(np.count_nonzero(observed) * cell_area, 2),
            "assisted_area_km2": round(np.count_nonzero(assisted) * cell_area, 2),
            "direct": round(float(residents[1])),
            "assisted": round(float(residents[1:3].sum())),
            "nearby": {str(m): round(float(residents[1:n].sum())) for m, n in [(100, 4), (250, 5), (500, 6)]},
            "holdout": {"date": reserved.isoformat(timespec="minutes"),
                        "area_km2": round(np.count_nonzero(before_holdout) * cell_area, 2),
                        "models": {key: overlap(mask, before_holdout) for key, mask in {
                            **predictions, "prior_nrsc": early, "assisted_prior": prior_assisted,
                        }.items()}},
            "observed_geojson": polygons(observed, transform, crs),
            "additions_geojson": polygons(assisted & ~observed, transform, crs),
        }
        path = output / f"{district.code}.json.gz"
        temp = path.with_suffix(".tmp")
        with gzip.open(temp, "wt", encoding="utf-8") as stream:
            json.dump(result, stream, separators=(",", ":"))
        temp.replace(path)
        summary = {key: value for key, value in result.items() if not key.endswith("_geojson") and key != "scenes"}
        self.stdout.write(f"{district.name}: {json.dumps(summary)}")
