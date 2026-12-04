from django.core.management.base import BaseCommand

from dispatch.models import District, FloodEvent
from dispatch.services.pipeline import run_dispatch_cycle


class Command(BaseCommand):
    help = "Run pruning -> priority scoring -> priority-weighted VRP -> route persistence for a flood event"

    def add_arguments(self, parser):
        parser.add_argument("--district-code", required=True)
        parser.add_argument("--flood-event-id", required=True, type=int)
        parser.add_argument("--routing-mode", choices=["flood_pruned", "unpruned"], default="flood_pruned")

    def handle(self, *args, **options):
        district = District.objects.get(code=options["district_code"])
        flood_event = FloodEvent.objects.get(id=options["flood_event_id"], district=district)
        dispatch_run = run_dispatch_cycle(district.id, flood_event.id, routing_mode=options["routing_mode"])
        self.stdout.write(
            self.style.SUCCESS(
                f"DispatchRun {dispatch_run.id} status={dispatch_run.status} "
                f"covered={dispatch_run.clusters_covered} unreachable={dispatch_run.clusters_unreachable} "
                f"mode={dispatch_run.routing_mode} pruned_edges={dispatch_run.pruned_edge_count} "
                f"islanded_nodes={dispatch_run.islanded_node_count}"
            )
        )
