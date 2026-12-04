import json
from pathlib import Path

import numpy as np
import rasterio
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from scipy import ndimage

from dispatch.models import FloodEvent
from dispatch.services.evaluation import REPORT_PATH

DISTRICTS = ("ASR2025", "GSP2025")
MODELS = {"unet_sar": "unet_224", "prithvi_optical": "prithvi_224"}


class Command(BaseCommand):
    help = "Measure overlap and footprint differences for the Punjab dashboard"

    def add_arguments(self, parser):
        parser.add_argument("--holdout", type=Path, help="Capstone matched_test_summary.json")

    def handle(self, *args, **opts):
        output = settings.BASE_DIR / REPORT_PATH
        report = {"districts": {}}
        if opts["holdout"]:
            data = json.loads(opts["holdout"].read_text(encoding="utf-8-sig"))
            report["held_out"] = {
                "chips": data["chips"],
                "valid_pixels": data["valid_pixels_per_model"],
                "models": {
                    model: {key: data[source][key] for key in (
                        "flood_iou", "flood_f1", "flood_precision", "flood_recall", "overall_accuracy"
                    )}
                    for model, source in MODELS.items()
                },
            }
        elif output.is_file():
            report["held_out"] = json.loads(output.read_text(encoding="utf-8")).get("held_out")

        for district in DISTRICTS:
            masks, summaries, grid = [], {}, None
            for model in MODELS:
                event = FloodEvent.objects.filter(
                    district__code=district, source_model=model,
                ).exclude(depth_raster_path="").order_by("-ingested_at").first()
                if event is None:
                    raise CommandError(f"Missing raster for {district} {model}")
                with rasterio.open(event.depth_raster_path) as source:
                    current_grid = source.crs, source.transform, source.shape
                    if grid is not None and current_grid != grid:
                        raise CommandError(f"The two depth rasters for {district} do not share the same grid.")
                    grid = current_grid
                    cell_area = abs(source.transform.determinant) / 1_000_000
                    depth = source.read(1, masked=True).filled(-1)
                wet = np.isfinite(depth) & (depth >= 0)
                labels, count = ndimage.label(wet, structure=np.ones((3, 3), dtype=np.uint8))
                counts = np.bincount(labels.ravel(), minlength=count + 1)[1:]
                summaries[model] = {
                    "largest_zone_km2": float(counts.max(initial=0) * cell_area),
                    "zero_depth_km2": float(np.count_nonzero(wet & (depth == 0)) * cell_area),
                }
                masks.append(wet)
            shared = np.count_nonzero(masks[0] & masks[1])
            union = np.count_nonzero(masks[0] | masks[1])
            report["districts"][district] = {
                "shared_km2": shared * cell_area,
                "union_km2": union * cell_area,
                "model_iou": shared / union if union else None,
                "models": summaries,
            }
            self.stdout.write(f"{district}: {shared * cell_area:.2f} km2 shared / {union * cell_area:.2f} km2 union")

        temp = output.with_suffix(".tmp")
        temp.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        temp.replace(output)
