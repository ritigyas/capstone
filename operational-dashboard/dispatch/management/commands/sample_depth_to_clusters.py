from django.core.management.base import BaseCommand

from dispatch.models import Cluster, FloodEvent


class Command(BaseCommand):
    help = "Sample a model-derived depth GeoTIFF at one flood event's cluster locations"

    def add_arguments(self, parser):
        parser.add_argument("--event-id", type=int, required=True)
        parser.add_argument("--depth-raster", required=True)

    def handle(self, *args, **options):
        import rasterio
        from pyproj import Transformer

        event = FloodEvent.objects.select_related("district").get(pk=options["event_id"])
        clusters = list(event.clusters.all())
        with rasterio.open(options["depth_raster"]) as src:
            if src.crs is None:
                raise ValueError("Depth raster must define a CRS")
            to_raster = Transformer.from_crs("EPSG:4326", src.crs, always_xy=True)
            samples = []
            for cluster in clusters:
                x, y = to_raster.transform(cluster.centroid_longitude, cluster.centroid_latitude)
                try:
                    value = next(src.sample([(x, y)], indexes=1, masked=True))[0]
                except (ValueError, IndexError):
                    value = None
                if value is not None and not getattr(value, "mask", False):
                    value = float(value)
                    if src.nodata is not None and value == src.nodata:
                        value = None
                else:
                    value = None
                cluster.flood_depth_m = value
                samples.append(cluster)

        Cluster.objects.bulk_update(samples, ["flood_depth_m"])
        sampled = sum(cluster.flood_depth_m is not None for cluster in samples)
        self.stdout.write(self.style.SUCCESS(
            f"Updated {sampled}/{len(samples)} clusters with sampled depth in metres; "
            f"{len(samples) - sampled} are outside valid raster coverage."
        ))
