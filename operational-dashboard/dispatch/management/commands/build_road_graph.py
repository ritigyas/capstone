from django.core.management.base import BaseCommand

from dispatch.models import District
from dispatch.services.road_graph import build_and_persist_district_graph


class Command(BaseCommand):
    help = "Build and persist the OSMnx drivable road graph for a district"

    def add_arguments(self, parser):
        parser.add_argument("--district-code", required=True)

    def handle(self, *args, **options):
        district = District.objects.get(code=options["district_code"])
        result = build_and_persist_district_graph(district)
        self.stdout.write(self.style.SUCCESS(f"nodes={result['node_count']} edges={result['edge_count']}"))
