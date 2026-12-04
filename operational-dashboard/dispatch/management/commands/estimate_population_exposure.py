from pathlib import Path

import numpy as np
import rasterio
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from scipy import ndimage

from dispatch.models import Cluster, FloodEvent
from dispatch.services.population import GHSL_SOURCE, SCREEN_DEPTH_M, estimate_exposure


class Command(BaseCommand):
    help = "Apply the 2025 GHSL population grid to the four Punjab case-study results"

    def add_arguments(self, parser):
        parser.add_argument("--grid", type=Path, default=settings.BASE_DIR / "data/population/ghsl_2025_punjab_100m.tif")
        parser.add_argument("--min-cluster-pixels", type=int, default=20)

    def handle(self, *args, **opts):
        events = FloodEvent.objects.filter(district__code__in=["ASR2025", "GSP2025"]).exclude(depth_raster_path="").select_related("district")
        for event in events:
            with rasterio.open(event.depth_raster_path) as src:
                depth = src.read(1, masked=True).filled(-1)
                wet = np.isfinite(depth) & (depth >= 0)
                labels, count = ndimage.label(wet, structure=np.ones((3, 3), dtype=np.uint8))
                sizes = np.bincount(labels.ravel(), minlength=count + 1)
                retained = np.flatnonzero(sizes[1:] >= opts["min_cluster_pixels"]) + 1
                try:
                    population, screened = estimate_exposure(
                        opts["grid"], labels, wet, depth, src.transform, src.crs, count,
                    )
                except (ValueError, rasterio.errors.RasterioError) as exc:
                    raise CommandError(str(exc)) from exc
                cell_area = abs(src.transform.a * src.transform.e) / 1_000_000

            with transaction.atomic():
                clusters = list(event.clusters.order_by("id"))
                if len(clusters) != len(retained) or any(
                    cluster.name != f"Flood zone {index:02d}"
                    or not np.isclose(cluster.area_km2, sizes[label] * cell_area)
                    for index, (cluster, label) in enumerate(zip(clusters, retained), start=1)
                ):
                    raise CommandError(f"Event {event.pk} clusters differ from the raster labels. Check the cluster pixel threshold.")
                for cluster, label in zip(clusters, retained):
                    cluster.population_affected = round(float(population[label]))
                Cluster.objects.bulk_update(clusters, ["population_affected"])
                result = {
                    "dataset": "JRC GHS-POP R2023A, 2025 projection",
                    "source": GHSL_SOURCE,
                    "cell_size_m": 100,
                    "people": round(float(population.sum())),
                    "screen_depth_m": SCREEN_DEPTH_M,
                    "screened_people": round(float(screened.sum())),
                    "screened_area_km2": round(float(np.count_nonzero(wet & (depth >= SCREEN_DEPTH_M)) * cell_area), 3),
                    "method": "Area-weighted residential exposure on the full model footprint using 10 m subcell sampling. The 0.30 m screen tests sensitivity to shallow modeled water.",
                }
                record = FloodEvent.objects.select_for_update().only("data_notes").get(pk=event.pk)
                record.data_notes = {**record.data_notes, "population": result}
                record.save(update_fields=["data_notes"])
            self.stdout.write(f"{event.district.name} {event.source_model}: {result['people']:,} residents inside the footprint, {result['screened_people']:,} at 0.30 m or deeper")
