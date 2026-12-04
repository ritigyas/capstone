import json
from datetime import datetime

from django.core.management.base import BaseCommand
from django.utils import timezone

from dispatch.models import District, FloodEvent


class Command(BaseCommand):
    help = "Ingest a binary flood mask (raster or vectorized GeoJSON) produced by the trained U-Net/Prithvi models"

    def add_arguments(self, parser):
        parser.add_argument("--district-code", required=True)
        parser.add_argument("--source-model", required=True, choices=["unet_sar", "prithvi_optical", "fused"])
        parser.add_argument("--mask-path", required=True)
        parser.add_argument("--captured-at", required=False)
        parser.add_argument("--mean-confidence", type=float, default=0.0)
        parser.add_argument("--scene-reference", default="")

    def handle(self, *args, **options):
        district = District.objects.get(code=options["district_code"])
        mask_path = options["mask_path"]

        if mask_path.lower().endswith((".tif", ".tiff")):
            mask_geojson, extent_km2 = self._vectorize_raster(mask_path)
        else:
            with open(mask_path) as f:
                mask_geojson = json.load(f)
            extent_km2 = self._estimate_area_km2(mask_geojson)

        captured_at = (
            datetime.fromisoformat(options["captured_at"]) if options.get("captured_at") else timezone.now()
        )

        flood_event = FloodEvent.objects.create(
            district=district,
            source_model=options["source_model"],
            captured_at=captured_at,
            mask_geojson=mask_geojson,
            mean_confidence=options["mean_confidence"],
            flood_extent_km2=extent_km2,
            scene_reference=options["scene_reference"],
        )

        self.stdout.write(self.style.SUCCESS(f"Ingested FloodEvent id={flood_event.id} extent={extent_km2:.3f}km2"))

    def _vectorize_raster(self, path):
        import rasterio
        from rasterio.features import shapes
        from rasterio.warp import transform_geom
        from shapely.geometry import shape
        from shapely.ops import unary_union
        from pyproj import Geod

        with rasterio.open(path) as src:
            if src.crs is None:
                raise ValueError("Flood-mask raster must define a CRS")
            band = src.read(1)
            transform = src.transform
            crs = src.crs

        geoms = []
        for geom, value in shapes(band, mask=(band == 1), transform=transform):
            geoms.append(shape(transform_geom(crs, "EPSG:4326", geom)))

        if not geoms:
            return {"type": "FeatureCollection", "features": []}, 0.0

        merged = unary_union(geoms)
        geod = Geod(ellps="WGS84")
        extent_km2 = abs(geod.geometry_area_perimeter(merged)[0]) / 1_000_000

        features = []
        geoms_iter = merged.geoms if hasattr(merged, "geoms") else [merged]
        for g in geoms_iter:
            features.append({"type": "Feature", "properties": {}, "geometry": g.__geo_interface__})

        geojson = {"type": "FeatureCollection", "features": features, "source_crs_epsg": "EPSG:4326", "raster_source_crs": str(crs)}
        return geojson, extent_km2

    def _estimate_area_km2(self, mask_geojson):
        from shapely.geometry import shape
        from shapely.ops import unary_union
        from shapely.ops import transform as transform_geometry
        from pyproj import Geod, Transformer

        geoms = []
        source_crs = mask_geojson.get("source_crs_epsg") or mask_geojson.get("crs_epsg") or "EPSG:4326"
        if isinstance(source_crs, int):
            source_crs = f"EPSG:{source_crs}"
        to_wgs84 = Transformer.from_crs(source_crs, "EPSG:4326", always_xy=True).transform
        if mask_geojson.get("type") == "FeatureCollection":
            for f in mask_geojson["features"]:
                geoms.append(transform_geometry(to_wgs84, shape(f["geometry"])))
        elif mask_geojson.get("type") == "Feature":
            geoms.append(transform_geometry(to_wgs84, shape(mask_geojson["geometry"])))
        else:
            geoms.append(transform_geometry(to_wgs84, shape(mask_geojson)))

        if not geoms:
            return 0.0
        merged = unary_union(geoms)
        return abs(Geod(ellps="WGS84").geometry_area_perimeter(merged)[0]) / 1_000_000
