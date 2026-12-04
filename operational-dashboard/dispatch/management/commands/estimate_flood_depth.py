from django.core.management.base import BaseCommand

from dispatch.services.depth import estimate_depth


class Command(BaseCommand):
    help = "Estimate report-defined FwDET-style depth from a model flood mask and projected DEM"

    def add_arguments(self, parser):
        parser.add_argument("--mask", required=True, help="U-Net or Prithvi binary prediction GeoTIFF")
        parser.add_argument("--dem", required=True, help="Projected DEM GeoTIFF in metres")
        parser.add_argument("--output", required=True, help="Output depth GeoTIFF path")
        parser.add_argument("--boundary", help="District-boundary GeoJSON in EPSG:4326")
        parser.add_argument("--district-name", help="Feature name to select from the boundary GeoJSON")
        parser.add_argument("--valid-mask", help="Optional binary raster (1=observed) separating valid imagery from NoData")
        parser.add_argument(
            "--assume-zero-is-dry", action="store_true",
            help="Required when zero conflates dry and nodata; record the footprint assumption in output JSON",
        )

    def handle(self, *args, **options):
        result = estimate_depth(
            options["mask"], options["dem"], options["output"],
            assume_zero_is_dry=options["assume_zero_is_dry"],
            boundary_path=options.get("boundary"), district_name=options.get("district_name"),
            valid_mask_path=options.get("valid_mask"),
        )
        self.stdout.write(self.style.SUCCESS(
            f"Estimated {result['predicted_flood_area_km2']:.2f} km2; "
            f"mean depth {result['depth_m']['mean']:.2f} m; max {result['depth_m']['max']:.2f} m"
        ))
        self.stdout.write(f"Depth: {result['depth_raster']}")
        self.stdout.write(f"Metadata: {options['output'].rsplit('.', 1)[0]}.json")
