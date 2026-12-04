import json
from pathlib import Path

import numpy as np
import rasterio
from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import transaction
from rasterio.features import shapes
from rasterio.warp import transform_geom
from scipy import ndimage
from shapely.geometry import shape, mapping
from shapely.ops import unary_union

from dispatch.models import District, FloodEvent, Cluster, SeniorAuthorityBuilding


class Command(BaseCommand):
    help = "Load the measured Amritsar and Gurdaspur U-Net/Prithvi depth results for the dashboard"

    def add_arguments(self, parser):
        parser.add_argument("--source", default=r"C:\Users\ritig\Desktop\capstone\punjab_results")
        parser.add_argument("--min-cluster-pixels", type=int, default=20)

    def handle(self, *args, **opts):
        root = Path(settings.BASE_DIR)
        source = Path(opts["source"])
        boundary_path = root / "data" / "dem" / "punjab_districts.geojson"
        boundary_doc = json.loads(boundary_path.read_text(encoding="utf-8"))
        features = boundary_doc.get("features", [])
        bounds = {str(f.get("properties", {}).get("name", f.get("properties", {}).get("district", ""))).lower(): f for f in features}
        configs = [
            ("Amritsar", "ASR2025", "unet_sar", "UNet", "Amritsar_UNet_FwDET"),
            ("Amritsar", "ASR2025", "prithvi_optical", "Prithvi", "Amritsar_Prithvi_FwDET"),
            ("Gurdaspur", "GSP2025", "unet_sar", "UNet", "Gurdaspur_UNet_FwDET"),
            ("Gurdaspur", "GSP2025", "prithvi_optical", "Prithvi", "Gurdaspur_Prithvi_FwDET"),
        ]
        offices = {
            "Amritsar": (31.6435625, 74.8565781, "Deputy Commissioner Office, District Administrative Complex, Amritsar, Punjab 143001"),
            "Gurdaspur": (32.044, 75.4076, "Office of Deputy Commissioner, District Administrative Complex, Gurdaspur, Punjab 143521"),
        }
        for name, code, model, short, stem in configs:
            feat = next((f for key, f in bounds.items() if name.lower() in key), None)
            if feat is None:
                raise ValueError(f"Could not find {name} in {boundary_path}")
            district, _ = District.objects.update_or_create(code=code, defaults={
                "name": name, "state": "Punjab", "boundary_geojson": feat["geometry"],
                "census_population": 0,
            })
            lat, lon, address = offices[name]
            sab, _ = SeniorAuthorityBuilding.objects.update_or_create(
                district=district, name="Deputy Commissioner Office",
                defaults={"latitude": lat, "longitude": lon, "is_primary": True, "is_active": True},
            )
            raster_path = root / "outputs" / "depth_estimates" / f"{stem}_depth.tif"
            summary_path = root / "outputs" / "depth_estimates" / f"{stem}_depth.json"
            severity_path = root / "outputs" / "depth_estimates" / f"{stem}_depth_severity.tif"
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
            with rasterio.open(raster_path) as src:
                depth = src.read(1)
                valid = np.isfinite(depth) & (depth != src.nodata) & (depth >= 0)
                transform, crs = src.transform, src.crs
                dst_crs = "EPSG:4326"
                pixarea = abs(transform.a * transform.e)
                labels, nlabels = ndimage.label(valid, structure=np.ones((3, 3), dtype=np.uint8))
                counts = np.bincount(labels.ravel(), minlength=nlabels + 1)
                valid_labels = [i for i in range(1, nlabels + 1) if counts[i] >= opts["min_cluster_pixels"]]
                # Keep polygons for substantial connected flood components; simplify to keep the API payload small.
                cluster_features, cluster_rows = [], []
                components = {label: [] for label in valid_labels}
                selected = np.isin(labels, valid_labels)
                for geom, value in shapes(labels.astype(np.int32), mask=selected, transform=transform):
                    if value in components:
                        components[value].append(shape(transform_geom(crs, dst_crs, geom)))
                for label in valid_labels:
                    component = labels == label
                    if not components[label]:
                        continue
                    geom = unary_union(components[label]).simplify(0.00035, preserve_topology=True)
                    if geom.is_empty:
                        continue
                    ys, xs = np.where(component)
                    cy, cx = float(ys.mean()), float(xs.mean())
                    x, y = rasterio.transform.xy(transform, cy, cx)
                    from rasterio.warp import transform as transform_xy
                    lonlat = transform_xy(crs, dst_crs, [x], [y])
                    centroid_lon, centroid_lat = lonlat[0][0], lonlat[1][0]
                    depths = depth[component]
                    idx = len(cluster_rows) + 1
                    area = counts[label] * pixarea / 1_000_000
                    mean_depth = float(np.mean(depths))
                    max_depth = float(np.max(depths))
                    cluster_rows.append((idx, centroid_lat, centroid_lon, int(counts[label]), area, mean_depth, max_depth, mapping(geom)))
                    cluster_features.append({"type": "Feature", "properties": {"component": idx}, "geometry": mapping(geom)})

                # Rasterio vectorization preserves actual model mask/depth footprint (not random or hand-drawn geometry).
                mask_features = []
                for geom, value in shapes(valid.astype(np.uint8), mask=valid, transform=transform):
                    if value:
                        g = shape(transform_geom(crs, dst_crs, geom)).simplify(0.0005, preserve_topology=True)
                        if not g.is_empty:
                            mask_features.append({"type": "Feature", "properties": {}, "geometry": mapping(g)})

            event, _ = FloodEvent.objects.update_or_create(
                district=district, source_model=model, scene_reference=f"Punjab case-study · {short} prediction",
                defaults={
                    "captured_at": None,
                    "mask_geojson": {"type": "FeatureCollection", "features": mask_features},
                    "mean_confidence": 0.0,
                    "flood_extent_km2": summary["predicted_flood_area_km2"],
                    "depth_raster_path": str(raster_path),
                    "depth_summary": summary,
                    "data_notes": {
                        "source": summary.get("source_mask"),
                        "depth_method": summary.get("method"),
                        "assumption": summary.get("validity_assumption"),
                        "observation_date": "Not included in the supplied prediction metadata",
                        "cluster_filter": f"8-connected components >= {opts['min_cluster_pixels']} 30 m pixels",
                        "population": "Unavailable: no georeferenced population layer was provided",
                        "routing": "Requires OSM road graph and flood-depth road-overlap analysis",
                    },
                    "severity_geojson": {"type": "FeatureCollection", "features": cluster_features},
                },
            )
            with transaction.atomic():
                Cluster.objects.filter(flood_event=event).delete()
                for idx, lat, lon, pixels, area, mean_depth, max_depth, geom in cluster_rows:
                    # Coordinates are explicitly presented as flood-zone map pins, never as invented street addresses.
                    Cluster.objects.create(
                        district=district, flood_event=event, name=f"Flood zone {idx:02d}",
                        centroid_latitude=lat, centroid_longitude=lon, population_affected=0,
                        geometry_geojson=geom, area_km2=area, mean_depth_m=mean_depth,
                        max_depth_m=max_depth, flood_depth_m=mean_depth,
                        location_address=f"Flood-zone map pin · {lat:.5f}, {lon:.5f}",
                    )
            # Keep the official office address in dashboard metadata and not in an invented cluster address.
            sab.contact_officer = address
            sab.save(update_fields=["contact_officer"])
            self.stdout.write(self.style.SUCCESS(
                f"{name} {short}: {len(cluster_rows)} connected zones; {len(mask_features)} mask polygons; "
                f"{summary['predicted_flood_area_km2']:.3f} km2; mean depth {summary['depth_m']['mean']:.3f} m"
            ))
