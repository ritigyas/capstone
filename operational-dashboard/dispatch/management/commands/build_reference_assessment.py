"""Build an operational historical reconstruction without updating research or events."""

import gzip
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import rasterio
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from scipy import ndimage

from dispatch.management.commands.build_punjab_research_release import binary, write_layer
from dispatch.models import District
from dispatch.serializers import DistrictSerializer, SABSerializer
from dispatch.services.assessment import MODELS, profile_for, quality_checks, read_config, spatial_additions
from dispatch.services.case_study_routing import build_access, district_network, screen_network
from dispatch.services.dated_fusion import dated_fusion
from dispatch.services.geospatial import Grid, reference_metrics
from dispatch.services.operational_impact import depth_summary, robust_depth, severity
from dispatch.services.operational_products import products, read_settlements
from dispatch.services.operational_roads import road_inputs, road_topology, route_matrix
from dispatch.services.relief_planning import reference_dispatch_inputs, reference_relief_summary


def raster(path, grid=None):
    with rasterio.open(path) as source:
        if grid:
            grid.require_raster(source)
        return source.read(1)


class Command(BaseCommand):
    help = "Generate reference-assessment masks, exposure, depth and OSM access for the dashboard."

    def add_arguments(self, parser):
        parser.add_argument("--output", type=Path, default=settings.BASE_DIR / "outputs/assessments/reference-v4")

    def handle(self, *args, **options):
        project = settings.BASE_DIR
        config = read_config("district_reference_profiles.json")
        operational = read_config("operational_planning.json")
        release = project / config["reference_release"]
        summaries = json.loads((release / "summary.json").read_text(encoding="utf-8"))
        registry = json.loads((release / "acquisition_registry.json").read_text(encoding="utf-8"))
        output = options["output"]
        if output.exists():
            raise CommandError("Choose a new output directory to preserve the completed assessments.")
        output.mkdir(parents=True)
        with gzip.open(project / "data/roads/punjab_osm_segments.json.gz", "rt", encoding="utf-8") as source:
            roads = json.load(source)

        for district in District.objects.filter(code__in=config["districts"]).order_by("code"):
            code = district.code
            office = district.sabs.filter(is_active=True, is_primary=True).first()
            if office is None:
                raise CommandError(f"{code} needs a recorded office for OSM access analysis.")
            profile = profile_for(code, config, registry)
            summary = summaries[code]
            qc = quality_checks(summary, profile)
            sources = release / code
            with rasterio.open(sources / "dem_aligned.tif") as source:
                dem = source.read(1)
                grid = Grid.from_raster(source)
            reference = raster(sources / "cumulative.tif", grid) == 1
            predictions = {key: raster(sources / f"{key}_raw_aligned.tif", grid) == 1 for key in MODELS}
            fusion = config["fusion"]
            scales = (-grid.transform.e, grid.transform.a)
            options_for_district = (profile["terrain_rise_limit_m"], fusion["min_support"], scales)
            boundary = district.boundary_geojson.get("geometry", district.boundary_geojson)
            boundary_mask = grid.mask(boundary)
            maps = {row["acquired_at"]: sources / row["file"] for row in registry if row["kind"] == "reference_positive_map"}
            added, model_evidence = dated_fusion(project / "data/inference" / code, grid, boundary_mask, reference, dem,
                                                 operational["probability_fusion"], profile, maps)
            write_layer(output / f"{code}_dated_additions.tif", grid, binary(added),
                        {"source": model_evidence["status"]})
            wet = reference | added
            check = summary["reference_check_date"]
            earlier_files = [row["file"] for row in registry if row["kind"] == "reference_positive_map" and row["acquired_at"] < check]
            held = next(row["file"] for row in registry if row["kind"] == "reference_positive_map" and row["acquired_at"] == check)
            earlier = np.logical_or.reduce([raster(sources / name, grid) == 1 for name in earlier_files])
            validation = raster(sources / held, grid)
            experimental = output / "experimental" / code
            experimental.mkdir(parents=True)
            baseline = binary(earlier)
            write_layer(experimental / "earlier_nrsc.tif", grid, baseline, {"comparison_date_withheld": check})
            trials = {"earlier_nrsc": reference_metrics(baseline, validation, grid)}
            for metres in sorted({90, profile["experimental_radius_m"]}):
                test = spatial_additions(earlier, predictions, dem, profile["weights"], metres, *options_for_district)
                name = f"weighted_terrain_{metres}m"
                candidate = binary(earlier | test)
                write_layer(experimental / f"{name}.tif", grid, candidate, {"comparison_date_withheld": check})
                trials[name] = reference_metrics(candidate, validation, grid)
            labels, physical_count = ndimage.label(wet)
            depth, diagnostics = robust_depth(labels, dem, boundary_mask, scales, operational["depth"])
            population_path = project / "data/population/ghsl_2025_punjab_100m.tif"
            settlements = read_settlements(project / "data/settlements/punjab_places.geojson", grid, boundary)
            directory = output / code
            directory.mkdir()
            mask = directory / "reference_mask.tif"
            write_layer(mask, grid, binary(wet), {"source": "Historical reconstruction; unknown=-1"})
            event = SimpleNamespace(depth_raster_path=mask)
            network = district_network(roads["segments"], district.boundary_geojson)
            screened = screen_network(event, network)
            topology = road_topology(network, screened[0])
            geometry, flood_area, zones, impact = products(labels, depth, boundary_mask, grid, operational,
                                                           population_path, settlements, topology)
            residents = impact["direct"]
            impact["official"] = {"people": profile["reported_affected"], "as_of": profile["bulletin_date"],
                                  "source": profile["bulletin_url"]}
            proximity = impact["bands"][-1]["cumulative"]
            if proximity > summary["exposure_people"]["district_total"]:
                raise CommandError("Selected flood exposure exceeds the district population.")
            values = depth[depth >= 0]
            depth_stats = depth_summary(values)
            write_layer(directory / "terrain_depth_proxy.tif", grid, depth, {"interpretation": "Unvalidated terrain rim proxy"}, nodata=-9999)
            depth_classes = np.full(grid.dimensions, 255, dtype=np.uint8)
            supported = depth >= 0
            depth_classes[supported] = np.select([depth[supported] < .3, depth[supported] < 1, depth[supported] <= 2], [1, 2, 3], default=4)
            write_layer(directory / "severity.tif", grid, depth_classes, {"interpretation": "1 low, 2 moderate, 3 high, 4 critical, 255 unavailable"}, nodata=255)
            access = build_access(event,
                                  [SimpleNamespace(pk=z["id"], geometry_geojson=z["geometry_geojson"]) for z in zones],
                                  office, network, roads["snapshot"], screened=screened)
            reachable = access["routes"]
            for zone in zones:
                zone["preview_route"] = reachable.get(str(zone["id"]))
            routing = operational["routing"]
            places = impact["settlements"]["intersections"]
            depots, graph, road_indices = road_inputs(network, zones, office, routing, topology, places)
            impact["settlements"]["potentially_isolated"] = sum(row["access"] == "potentially_isolated" for row in places)
            for zone in zones:
                zone["severity"] = severity(zone, operational["severity"])
                zone.pop("preview_route")
            zones.sort(key=lambda zone: (-zone["severity"]["score"], -zone["population_affected"], zone["id"]))
            candidates = [zone for zone in zones if "access_node_id" in zone][:routing["max_candidate_clusters"]]
            planning_roads = route_matrix(screened[0], graph, road_indices, depots, candidates)
            isolated = [zone for zone in zones if zone["access"] == "potentially_isolated"]
            impact["accessibility"] = {"potentially_isolated_clusters": len(isolated),
                                       "direct_residents": sum(zone["population_affected"] for zone in isolated),
                                       "nearby_residents_500m": sum(next(b["cumulative"] for b in zone["population_bands"]
                                                                          if b["radius_m"] == 500) for zone in isolated),
                                       "scope": "Loss of modeled round-trip road access within 1 km compared with the baseline network."}
            payload = {
                "assessment_mode": "reference", "simulated": False,
                "source_label": "Reference-Assisted Assessment · NRSC historical reconstruction",
                "coverage_label": f"{len(profile['observation_times'])} dated NRSC maps. Observed dry coverage unavailable.",
                "quality_label": model_evidence["status"] if not added.any() else "Quality-screened model additions included",
                "quality_checks": qc, "reference_profile": profile, "reference_release": release.name,
                "dated_model_evidence": model_evidence, "physical_component_count": physical_count,
                "inundation_provenance": {"reference_observed_pixels": int((reference & boundary_mask).sum()),
                                          "supplementary_model_pixels": int(added.sum()),
                                          "unobserved_or_uncertain_pixels": int((boundary_mask & ~wet).sum()),
                                          "confirmed_dry_pixels": None},
                "population_impact": impact, "depth_diagnostics": diagnostics, "planning_roads": planning_roads,
                "reconstruction_includes_check_date": True, "operational_independent_score": None,
                "experimental_comparisons": {"reserved_reference_time": check, "inputs": sorted(earlier_files),
                                             "scope": "Retrospective: model timestamps unavailable; comparison mask withheld", "results": trials},
                "district": DistrictSerializer(district).data, "sabs": [SABSerializer(office).data],
                "authority_address": office.contact_officer, "origin_label": office.name,
                "flood_event": {
                    "source_model": "reference", "flood_extent_km2": flood_area,
                    "depth_summary": {"depth_m": depth_stats, "supported_fraction": diagnostics["supported_share"]},
                    "mask_geojson": geometry, "data_notes": {"population": {"people": residents},
                        "assumption": "Depth reflects the local terrain estimate. Areas with insufficient support remain unknown."},
                },
                "clusters": zones, "road_access": access,
                "dispatch_inputs": {"depot_node_id": access.get("origin_node_id"),
                                    "candidate_stops": [{"zone_id": zone["id"], "road_node_id": zone["access_node_id"]}
                                                        for zone in candidates],
                                    "confirmed_closure_count": None, "fleet_verified": False,
                                    "status": "Route optimization uses assumed depot stock and fleet capacity."},
                "input_fingerprint": hashlib.sha256((release / "acquisition_registry.json").read_bytes() +
                                                    (project / "config/district_reference_profiles.json").read_bytes()).hexdigest(),
            }
            payload["relief"], zone_water = reference_relief_summary(payload)
            payload["dispatch_inputs"] = reference_dispatch_inputs(payload["dispatch_inputs"], zone_water)
            for zone in zones:
                zone["demand_water_liters"] = zone_water[zone["id"]]
            temp = output / f"{code}.tmp"
            with gzip.open(temp, "wt", encoding="utf-8", compresslevel=5) as stream:
                json.dump(payload, stream, allow_nan=False)
            temp.replace(output / f"{code}.json.gz")
            self.stdout.write(f"{code}: {payload['flood_event']['flood_extent_km2']:.2f} km2; {residents:,} direct residents; {len(zones)} mapped zones; {len(reachable)} modeled routes")
