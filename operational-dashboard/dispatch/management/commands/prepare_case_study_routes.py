import gzip
import json
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from dispatch.models import FloodEvent
from dispatch.services.case_study_routing import build_access, district_network


class Command(BaseCommand):
    help = "Prepare baseline and flood-screened district routes for the Punjab dashboard"

    def add_arguments(self, parser):
        parser.add_argument("--roads", type=Path, default=settings.BASE_DIR / "data/roads/punjab_osm_segments.json.gz")

    def handle(self, *args, **opts):
        if not opts["roads"].is_file():
            raise CommandError("Extract the Punjab OSM roads before preparing routes.")
        with gzip.open(opts["roads"], "rt", encoding="utf-8") as roads:
            document = json.load(roads)
        events = FloodEvent.objects.filter(district__code__in=["ASR2025", "GSP2025"]).exclude(depth_raster_path="").select_related("district").order_by("district_id")
        district_id = None
        for event in events:
            if event.district_id != district_id:
                district_id = event.district_id
                network = district_network(document["segments"], event.district.boundary_geojson)
                office = event.district.sabs.filter(is_active=True, is_primary=True).first()
                if office is None:
                    raise CommandError(f"{event.district.name} has no active primary office.")
            result = build_access(event, event.clusters.all(), office, network, document["snapshot"])
            with transaction.atomic():
                record = FloodEvent.objects.select_for_update().only("data_notes").get(pk=event.pk)
                record.data_notes = {**record.data_notes, "road_access": result}
                record.save(update_fields=["data_notes"])
            self.stdout.write(f"{event.district.name} {event.source_model}: {len(result['routes'])} routes, {result['blocked_count']:,} screened road segments")
