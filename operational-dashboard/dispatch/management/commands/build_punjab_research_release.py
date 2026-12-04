"""Build a versioned district research release without changing the command-map baseline."""

import csv
import gzip
import hashlib
import json
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import rasterio
from affine import Affine
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from pyproj import CRS
from rasterio.warp import transform_geom
from rasterio.enums import Resampling
from scipy import ndimage
from shapely.geometry import box, shape

from dispatch.management.commands.prepare_punjab_event_assessment import distance_to
from dispatch.models import District
from dispatch.report_pages import comparison_inputs
from dispatch.services.depth import estimate_depth
from dispatch.services.geospatial import Grid, UNKNOWN, aligned, reference_metrics, require_flood_classes
from dispatch.services.population import estimate_exposure

MODELS = {"unet_sar": "UNet_S1", "prithvi_optical": "Prithvi_S2"}
DISTRICTS = ("ASR2025", "GSP2025")
NRSC_SENSOR = {
    "pb_2025_31_08_06": ("RISAT-1A MRS", "2025/FL/PB/4/31082025"),
    "pb_2025_31_08_18": ("RISAT-1A MRS", "2025/FL/PB/05/31082025"),
    "pb_2025_04_09_06": ("Sentinel-1A", "2025/FL/PB/07/04092025"),
}


def write_json(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    temp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    temp.replace(path)


def provenance(path, **extra):
    with path.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    row = {"file": path.name, "bytes": path.stat().st_size, "sha256": digest, **extra}
    if path.suffix == ".tif":
        with rasterio.open(path) as source:
            row.update(crs=str(source.crs), transform=list(source.transform)[:6],
                       bounds=list(source.bounds), resolution=list(source.res), width=source.width,
                       height=source.height, nodata=source.nodata, band_count=source.count)
    return row


def write_layer(path, grid, data, tags, nodata=UNKNOWN):
    grid.require(data)
    with rasterio.open(path, "w", driver="GTiff", width=grid.width, height=grid.height, count=1,
                       crs=grid.crs, transform=grid.transform, dtype=data.dtype,
                       nodata=nodata, tiled=True, compress="deflate") as target:
        target.write(data, 1)
        target.update_tags(**tags)
        factors = [factor for factor in (2, 4, 8) if min(grid.dimensions) >= factor * 32]
        if factors:
            target.build_overviews(factors, Resampling.nearest)


def binary(wet, observed=None):
    if observed is None:
        return np.where(wet, 1, UNKNOWN).astype(np.int16)
    return np.where(observed, wet, UNKNOWN).astype(np.int16)


def overlap_layer(first, truth, inside):
    return np.where(inside, (first == 1) + 2 * (truth == 1), 255).astype(np.uint8)


class Command(BaseCommand):
    help = "Generate the versioned alignment, validation, exposure and provenance artifacts"

    def add_arguments(self, parser):
        parser.add_argument("--raw-masks", type=Path, required=True)
        parser.add_argument("--output", type=Path, required=True)
        parser.add_argument("--config", type=Path, default=settings.BASE_DIR / "data/punjab_research_config.json")

    def handle(self, *args, **options):
        root = Path(settings.BASE_DIR)
        config = json.loads(options["config"].read_text(encoding="utf-8-sig"))
        paths = {key: root / name for key, name in config["datasets"].items()}
        scenes = sorted(
            ((datetime.strptime(path.stem, "pb_%Y_%d_%m_%H").replace(tzinfo=ZoneInfo("Asia/Kolkata")), path)
             for path in paths["nrsc"].glob("pb_2025_*.tif")),
        )
        check = datetime.fromisoformat(config["analysis_date"])
        if not any(date == check for date, _ in scenes) or not any(date < check for date, _ in scenes):
            raise CommandError("The requested check date and at least one earlier source scene are required.")
        districts = list(District.objects.filter(code__in=DISTRICTS))
        if len(districts) != len(DISTRICTS):
            raise CommandError("Load the Amritsar and Gurdaspur case studies before preparing the research release.")
        for district in districts:
            for stem in MODELS.values():
                if not (options["raw_masks"] / f"{district.name}_{stem}_prediction.tif").is_file():
                    raise CommandError(f"Missing historical {district.name} {stem} mask.")
        output = options["output"]
        if output.exists():
            raise CommandError("Choose a fresh output directory to preserve prior releases.")
        output.mkdir(parents=True)
        write_json(output / "configuration.json", config)
        with gzip.open(paths["roads"], "rt", encoding="utf-8") as source:
            roads = json.load(source)
        registry = [
            provenance(paths["boundary"], kind="district_boundary", crs="EPSG:4326"),
            provenance(paths["dem"], kind="terrain", units="m", vertical_datum="EGM2008", product="Copernicus GLO-30 DSM"),
            provenance(paths["population"], kind="residential_population", epoch=2025, units="people per native cell",
                       product="JRC GHS-POP R2023A 2025 projection"),
            provenance(paths["roads"], kind="roads", crs="EPSG:4326",
                       snapshot=roads["snapshot"], product=roads["source"]),
        ]
        del roads
        registry.extend(provenance(path, kind="reference_positive_map", acquired_at=date.isoformat(),
                                   phase="event", valid_dry_available=False, sensor=NRSC_SENSOR.get(path.stem, (None, None))[0],
                                   map_id=NRSC_SENSOR.get(path.stem, (None, None))[1], product_id=path.stem,
                                   processing="Published NRSC Bhuvan WCS raster")
                        for date, path in scenes)
        summaries = {}
        results = []
        for district in districts:
            summary, rows = self.district_run(district, options["raw_masks"], paths,
                                              scenes, check, config, output, registry)
            summaries[district.code] = summary
            results.extend(rows)
        for path in sorted((root / "data/model_calibration").glob("*.json")):
            model = json.loads(path.read_text(encoding="utf-8"))
            for phase in ("baseline", "selected"):
                for metric in ("flood_iou", "flood_f1", "flood_recall", "flood_precision", "FP"):
                    results.append({"scope": "Sen1Floods11", "method": f"{model['model']}_{phase}",
                                    "date": "", "metric": metric, "value": model[f"test_{phase}"][metric]})
        write_json(output / "acquisition_registry.json", registry)
        with (output / "EXPERIMENT_RESULTS.csv").open("w", encoding="utf-8", newline="") as stream:
            sink = csv.DictWriter(stream, fieldnames=["scope", "method", "date", "metric", "value"])
            sink.writeheader()
            sink.writerows(results)
        write_json(output / "summary.json", summaries)

    def district_run(self, district, raw, paths, scenes, check, config, output, registry):
        directory = output / district.code
        directory.mkdir()
        crs = CRS.from_user_input(config["crs"])
        resolution = config["resolution_m"]
        x, y = config["lattice_origin_m"]
        geometry = district.boundary_geojson.get("geometry", district.boundary_geojson)
        bounds = shape(transform_geom("EPSG:4326", crs, geometry)).bounds
        grid = Grid.around(bounds, crs, Affine(resolution, 0, x, 0, -resolution, y))
        inside = grid.mask(geometry)
        sampling = (-grid.transform.e, grid.transform.a)
        unknown = np.full(grid.dimensions, UNKNOWN, dtype=np.int16)
        counts = np.zeros(grid.dimensions, dtype=np.int16)
        earlier = np.zeros(grid.dimensions, dtype=bool)
        peak, peak_area, peak_date = unknown, -1, None
        held, temporal_checks = None, {}
        for date, path in scenes:
            with rasterio.open(path) as source:
                mapped = aligned(source, grid, categorical=True, dst_nodata=UNKNOWN)
            require_flood_classes(mapped)
            mapped[~inside] = UNKNOWN
            wet = mapped == 1
            counts += wet
            if earlier.any():
                temporal_checks[date.isoformat()] = reference_metrics(binary(earlier), mapped, grid)
            if date == check:
                held = mapped
                prior = earlier.copy()
            area = int(wet.sum())
            if area > peak_area:
                peak, peak_area, peak_date = mapped, area, date.isoformat()
            write_layer(directory / f"{path.stem}.tif", grid, mapped,
                        {"acquired_at": date.isoformat(), "units": "positive flood footprint; -1 unknown"})
            earlier |= wet

        observed = counts > 0
        write_layer(directory / "maximum_single_date.tif", grid, peak, {"acquired_at": peak_date})
        write_layer(directory / "cumulative.tif", grid, binary(observed), {"meaning": "union of dated NRSC positives"})
        write_layer(directory / "repeat_inundation.tif", grid, binary(counts >= 2),
                    {"meaning": "at least two positive observations; continuity between dates is unknown"})
        write_layer(directory / "positive_observation_count.tif", grid, np.where(counts > 0, counts, UNKNOWN),
                    {"meaning": "count of positive observations"})
        write_layer(directory / "recession.tif", grid, unknown,
                    {"meaning": "unknown throughout; no observed dry data for a verified wet-to-dry transition"})

        dem_path = directory / "dem_aligned.tif"
        with rasterio.open(paths["dem"]) as source:
            dem = aligned(source, grid)
        dem[~inside] = -9999
        write_layer(dem_path, grid, dem, {"units": "m", "vertical_datum": "EGM2008"}, nodata=-9999)
        predictions = {}
        coverage = {}
        depths = {}
        for model, stem in MODELS.items():
            path = raw / f"{district.name}_{stem}_prediction.tif"
            registry.append(provenance(path, kind="legacy_model_mask", district=district.code, source_model=model,
                                       sensor="Sentinel-1" if model == "unet_sar" else "Sentinel-2",
                                       acquired_at=None, checkpoint=None, phase=None, processing=None,
                                       cloud_coverage=None, validity="legacy zero conflates dry and NoData"))
            with rasterio.open(path) as source:
                raw_classes = aligned(source, grid, categorical=True, dst_nodata=UNKNOWN)
                footprint = grid.mask(box(*source.bounds).__geo_interface__, source.crs) & inside
            coverage[model] = {
                "district_raster_extent_share": float(footprint.sum() / inside.sum()),
                "reference_water_inside_raster_extent_km2": float(np.count_nonzero(footprint & (held == 1)) * grid.cell_area_km2),
                "comparable_observation_coverage": None,
            }
            require_flood_classes(raw_classes)
            wet = (raw_classes == 1) & inside
            provisional = aligned_legacy_depth_input(path, grid, inside)
            depth_input = directory / f"{model}_depth_input.tif"
            write_layer(depth_input, grid, provisional, {"validity": "legacy zero assumed dry inside source raster"})
            depths[model] = estimate_depth(depth_input, dem_path, directory / f"{model}_depth_proxy.tif",
                                           assume_zero_is_dry=True)
            predictions[model] = binary(wet)
            write_layer(directory / f"{model}_raw_aligned.tif", grid, predictions[model],
                        {"meaning": "aligned historical positives; uninferred validity left unknown"})

        unet, prithvi = (predictions[model] == 1 for model in MODELS)
        union = unet | prithvi
        both = unet & prithvi
        assisted = prior | (union & (distance_to(prior, sampling) <= config["model_support_distance_m"]))
        candidates = {**predictions, "union": binary(union), "intersection": binary(both),
                      "earlier_nrsc": binary(prior), "earlier_nrsc_assisted": binary(assisted)}
        evaluations = {name: reference_metrics(mask, held, grid) for name, mask in candidates.items()}
        for name, mask in candidates.items():
            if name not in predictions:
                write_layer(directory / f"{name}.tif", grid, mask, {"check_date": check.isoformat()})
            write_layer(directory / f"{name}_vs_nrsc.tif", grid, overlap_layer(mask, held, inside),
                        {"codes": "0 neither positive; 1 model/earlier-map only; 2 reference only; 3 shared; 255 outside district"},
                        nodata=255)
        evidence = np.where(prior, 2, np.where(assisted, 1, UNKNOWN)).astype(np.int16)
        write_layer(directory / "evidence_levels_at_check.tif", grid, evidence,
                    {"codes": "2 earlier NRSC positive; 1 nearby model addition; -1 uncertain/unobserved"})

        distance = distance_to(observed, sampling)
        buffers = {str(m): inside & (distance <= m) for m in config["proximity_m"]}
        masks = {"district_total": inside, "nrsc_inundation": observed, **buffers, **{name: (mask == 1) for name, mask in predictions.items()}}
        exposure = population_partitions(masks, grid, paths["population"])
        references, previous = comparison_inputs(district)
        bulletin = next((int(row["value"]) for row in references if row["role"] == "benchmark"
                         and row["as_of"] == config["reported_bulletin_date"]), None)
        summary = {
            "grid": {"crs": str(grid.crs), "transform": list(grid.transform)[:6],
                     "shape": grid.dimensions, "pixel_area_km2": grid.cell_area_km2},
            "benchmark_date": config["reported_bulletin_date"], "reported_affected": bulletin,
            "reference_check_date": check.isoformat(), "positive_footprint_agreement": evaluations,
            "rolling_nrsc_only_checks": temporal_checks,
            "legacy_raster_extent": coverage,
            "exposure_people": exposure, "legacy_dashboard_baseline": previous,
            "depth_proxies": depths,
            "temporal": {"maximum_date": peak_date, "maximum_km2": peak_area * grid.cell_area_km2,
                         "cumulative_km2": int(observed.sum()) * grid.cell_area_km2,
                         "repeated_km2": int((counts >= 2).sum()) * grid.cell_area_km2,
                         "recession_km2": None},
        }
        rows = []
        for method, metrics in evaluations.items():
            rows.extend({"scope": district.code, "date": check.isoformat(), "method": method,
                         "metric": key, "value": value}
                        for key, value in metrics.items() if value is not None)
        for method, metrics in coverage.items():
            rows.extend({"scope": district.code, "date": check.isoformat(), "method": method,
                         "metric": metric, "value": value}
                        for metric, value in metrics.items() if value is not None)
        for key, value in exposure.items():
            rows.append({"scope": district.code, "date": "", "method": key, "metric": "residents", "value": value})
        for entry in previous:
            for key, value in {"prediction_km2": entry["area_km2"],
                               "residents": (entry["population"] or {}).get("people")}.items():
                rows.append({"scope": district.code, "date": "", "method": f"baseline_{entry['model']}", "metric": key, "value": value})
        self.stdout.write(f"{district.name}: {len(scenes)} NRSC observations, {exposure['district_total']:,} allocated residents")
        return summary, rows


def aligned_legacy_depth_input(path, grid, inside):
    with rasterio.open(path) as source:
        mask = aligned(source, grid, categorical=True, zero_is_dry=True, dst_nodata=UNKNOWN)
    require_flood_classes(mask)
    mask[~inside] = UNKNOWN
    return mask


def population_partitions(masks, grid, path):
    # A GHSL subcell contributes once to an exclusive bit pattern, even where
    # several proximity/model scenarios overlap. Sum the matching patterns.
    flags = np.zeros(grid.dimensions, dtype=np.int32)
    for bit, mask in enumerate(masks.values()):
        flags[mask] |= 1 << bit
    population, _ = estimate_exposure(path, flags, flags > 0, np.zeros(grid.dimensions, np.int8),
                                      grid.transform, grid.crs, (1 << len(masks)) - 1)
    values = {name: round(float(population[(np.arange(population.size) & (1 << bit)) != 0].sum()))
              for bit, name in enumerate(masks)}
    if any(amount > values["district_total"] for amount in values.values()):
        raise CommandError("An exposure scenario exceeds the district population.")
    return values
