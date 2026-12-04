import json
from pathlib import Path

from django.core.management.base import BaseCommand

from dispatch.models import District, FloodEvent
from dispatch.services.pipeline import run_dispatch_cycle


class Command(BaseCommand):
    help = "Run matched flood-pruned and unpruned-baseline dispatch cycles for one event"

    def add_arguments(self, parser):
        parser.add_argument("--district-code", required=True)
        parser.add_argument("--flood-event-id", required=True, type=int)
        parser.add_argument("--compare-objectives", action="store_true")
        parser.add_argument("--require-inventory", action="store_true")
        parser.add_argument("--output", help="Optional path for the comparison JSON artifact")

    def handle(self, *args, **options):
        district = District.objects.get(code=options["district_code"])
        event = FloodEvent.objects.get(id=options["flood_event_id"], district=district)
        results = []
        experiments = [("flood_pruned", "priority"), ("unpruned", "priority")]
        if options["compare_objectives"]:
            experiments.append(("flood_pruned", "shortest_time"))
        for index, (mode, objective) in enumerate(experiments):
            run = run_dispatch_cycle(
                district.id,
                event.id,
                routing_mode=mode,
                recompute_priorities=(index == 0), objective=objective,
                require_inventory=options["require_inventory"],
            )
            route_rows = list(run.routes.values("total_distance_m", "total_time_s", "total_priority_covered"))
            snapshot = run.configuration_snapshot
            requested = sum(row["demand_kg"] for row in snapshot.get("candidate_clusters", []))
            loads = snapshot.get("route_feasibility", [])
            assigned = sum(row["load_kg"] for row in loads)
            results.append({
                "objective": objective,
                "demand_kg": requested,
                "assigned_kg": assigned,
                "unserved_kg": max(requested - assigned, 0),
                "assigned_fraction": assigned / requested if requested else None,
                "vehicle_loads": loads,
                "solver_wall_time_s": run.solver_wall_time_s,
                "all_routes_feasible_in_model": not run.routes.filter(is_feasible=False).exists(),
                "run_id": run.id,
                "created_at": run.created_at.isoformat(),
                "routing_mode": run.routing_mode,
                "status": run.status,
                "pruned_edges": run.pruned_edge_count,
                "islanded_nodes": run.islanded_node_count,
                "clusters_covered": run.clusters_covered,
                "clusters_unassigned": run.clusters_unreachable,
                "total_distance_m": run.total_distance_m,
                "total_time_s": sum(route["total_time_s"] for route in route_rows),
                "total_priority_covered": sum(route["total_priority_covered"] for route in route_rows),
                "routes": route_rows,
                "cluster_assignment_diagnostics": run.cluster_assignment_diagnostics,
                "configuration_snapshot": run.configuration_snapshot,
            })
        report = {
            "district": district.code,
            "flood_event_id": event.id,
            "comparison_note": "All variants reuse the first run demand and priority scores. The unpruned baseline varies graph availability. The optional shortest-time baseline varies the objective on the same pruned graph.",
            "runs": results,
        }
        rendered = json.dumps(report, indent=2)
        if options.get("output"):
            output_path = Path(options["output"])
            output_path.parent.mkdir(parents=True, exist_ok=True)
            output_path.write_text(rendered + "\n", encoding="utf-8")
            self.stdout.write(self.style.SUCCESS(f"Saved comparison JSON to {output_path}"))
        self.stdout.write(rendered)
