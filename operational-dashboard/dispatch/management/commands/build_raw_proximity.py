"""Generate 500 m population counts for the historical raw footprints served by Command."""

import json

from django.conf import settings
from django.core.management.base import BaseCommand
import numpy as np
import rasterio
from rasterio.features import rasterize
from rasterio.warp import transform_geom

from dispatch.models import FloodEvent
from dispatch.report_pages import DISTRICT_CODES, MODEL_NAMES
from dispatch.services.assessment import read_config
from dispatch.services.geospatial import Grid
from dispatch.services.operational_impact import population_impact
from dispatch.services.population_comparison import DISTANCE_M, band_total


def geometries(geojson):
    if geojson["type"] == "FeatureCollection":
        return [row["geometry"] for row in geojson["features"] if row["geometry"]]
    return [geojson.get("geometry", geojson)]


class Command(BaseCommand):
    help = "Generate comparable 500 m residential population estimates for raw district maps."

    def handle(self, *args, **options):
        project = settings.BASE_DIR
        release = project / read_config("district_reference_profiles.json")["reference_release"]
        population = project / "data/population/ghsl_2025_punjab_100m.tif"
        output = project / "outputs/assessments/raw-proximity-v1.json"
        profiles = {}
        events = FloodEvent.objects.filter(district__code__in=DISTRICT_CODES, source_model__in=MODEL_NAMES)
        for event in events.select_related("district").order_by("pk"):
            district = event.district
            with rasterio.open(release / district.code / "dem_aligned.tif") as source:
                grid = Grid.from_raster(source)
            boundary = grid.mask(district.boundary_geojson.get("geometry", district.boundary_geojson))
            shapes = [transform_geom("EPSG:4326", grid.crs, geometry) for geometry in geometries(event.mask_geojson)]
            if not shapes:
                continue
            wet = (rasterize(shapes, out_shape=grid.dimensions, transform=grid.transform) > 0) & boundary
            clusters = list(event.clusters.order_by("pk").values_list("pk", "geometry_geojson"))
            marked = [(transform_geom("EPSG:4326", grid.crs, geometry), index)
                      for index, (_, geojson) in enumerate(clusters, 1)
                      if geojson for geometry in geometries(geojson)]
            labels = (rasterize(marked, out_shape=grid.dimensions, transform=grid.transform, dtype="int32")
                      if marked else np.zeros(grid.dimensions, dtype=np.int32))
            labels = np.where(wet, np.where(labels > 0, labels, len(clusters) + 1), 0)
            impact, people = population_impact(labels, np.zeros(grid.dimensions, dtype=np.uint8), boundary,
                                               grid, population, [DISTANCE_M])
            total = band_total(impact["bands"])
            counts = {key: int(people[:, index].sum()) if index < people.shape[1] else 0
                      for index, (key, _) in enumerate(clusters, 1)}
            profiles[event.pk] = {"district": district.code, "model": event.source_model, "residents": total,
                                  "clusters": counts, "unassigned_residents": total - sum(counts.values())}
            self.stdout.write(f"{district.code} {event.source_model}: {total:,} residents in or near flooding")
        temporary = output.with_suffix(".tmp")
        temporary.write_text(json.dumps(profiles, indent=2) + "\n", encoding="utf-8")
        temporary.replace(output)
