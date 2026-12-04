"""Commodity planning and a stock-constrained multi-depot dispatch scenario."""

import math

import numpy as np

from dispatch.services.assessment import read_config, rounded_partition
from dispatch.services.population_comparison import DISTANCE_M
from dispatch.services.vrp_solver import solve_priority_weighted_vrp

BASES = {"direct": "Residents inside the footprint", "broader": "Residents in or near flooding (500 m)",
         "official": "Official reported affected population", "simulated": "Simulated planning population"}
DEFAULT_BASIS = "official"


def commodity_manifest(beneficiaries, days, config):
    households = math.ceil(beneficiaries / config["household_size"])
    manifest = {}
    for code, item in config["commodities"].items():
        if "per_person_day" in item:
            value = round(beneficiaries * days * item["per_person_day"])
        elif "per_household" in item:
            value = households * item["per_household"]
        else:
            value = math.ceil(beneficiaries / item["people_per_kit"])
        manifest[code] = value
    return manifest


def demand_plan(product, basis, scenario, days, *, support_share=None, rates=None, medical_people_per_kit=None):
    config = read_config("operational_planning.json")
    assumptions = config["scenarios"][scenario]
    support_share = assumptions["support_share"] if support_share is None else support_share
    for code, rate in (rates or {}).items():
        config["commodities"][code]["per_person_day"] = rate
    if medical_people_per_kit is not None:
        config["commodities"]["medical_kits"]["people_per_kit"] = medical_people_per_kit
    if basis == "simulated":
        if not product["simulated"]:
            raise ValueError("The simulation population is only available from the demonstration assessment.")
        population = product["flood_event"]["data_notes"]["population"]["people"]
        weights = [zone["population_affected"] for zone in product["clusters"]]
    else:
        impact = product["population_impact"]
        radius = DISTANCE_M if basis == "broader" else assumptions["distance_m"]
        if basis == "direct":
            population = impact["direct"]
            weights = [zone["population_affected"] for zone in product["clusters"]]
        else:
            matched = next((b["cumulative"] for b in impact["bands"] if b["radius_m"] == radius), None)
            if matched is None:
                raise ValueError("Regenerate population bands for the configured planning distance.")
            weights = [next(b["cumulative"] for b in zone["population_bands"] if b["radius_m"] == radius)
                       for zone in product["clusters"]]
            population = impact["official"]["people"] if basis == "official" else matched
    count = round(population * support_share)
    shares = np.asarray(weights, dtype=float)
    allocations = rounded_partition(shares * (count / shares.sum())) if shares.any() else np.zeros(len(shares), dtype=int)
    allocated = int(allocations.sum())
    allocations_by_cluster = {zone["id"]: int(value) for zone, value in zip(product["clusters"], allocations)}

    demand = commodity_manifest(count, days, config)
    manifests = {key: {} for key in allocations_by_cluster}
    # Divide district totals once. Rounding a kit independently in every zone would inflate demand.
    for item, value in demand.items():
        units = rounded_partition(allocations * (value / count)) if count else allocations
        for key, units_for_zone in zip(manifests, units):
            manifests[key][item] = int(units_for_zone)

    return {"population_basis": basis, "basis_label": BASES[basis], "basis_population": population,
            "scenario": scenario, "days": days, "beneficiaries": count, "allocated_beneficiaries": allocated,
            "support_share": support_share,
            "cluster_beneficiaries": allocations_by_cluster,
            "distance_m": DISTANCE_M if basis == "broader" else assumptions["distance_m"],
            "commodities": demand, "cluster_commodities": manifests, "commodity_specs": config["commodities"],
            "household_size": config["household_size"],
            "spatial_allocation": ("Official district beneficiaries are apportioned using modeled proximity as a planning proxy."
                                   if basis == "official" else "Zone demand follows the selected population basis.")}


def reference_relief_summary(product):
    plan = demand_plan(product, DEFAULT_BASIS, "low", 1)
    water_items = ("drinking_water_l", "household_water_l")
    summary = {"water_litres": sum(plan["commodities"][key] for key in water_items),
               "window_days": plan["days"], "basis_population": plan["basis_population"],
               "population_basis": plan["population_basis"], "beneficiaries": plan["beneficiaries"],
               "support_share": plan["support_share"], "kind": plan["basis_label"]}
    zone_water = {key: sum(manifest[item] for item in water_items)
                  for key, manifest in plan["cluster_commodities"].items()}
    return summary, zone_water


def reference_dispatch_inputs(inputs, zone_water):
    return {**inputs, "candidate_stops": [
        {**stop, "water_litres": zone_water[stop["zone_id"]]} for stop in inputs["candidate_stops"]]}


def dispatch_plan(product, plan, *, resources=None):
    defaults = read_config("operational_planning.json")["routing"]
    config = {**defaults, **product.get("planning_resources", {}), **(resources or {})}
    matrix = product["planning_roads"]
    fleet = [{"id": f"Depot {index + 1}, vehicle {vehicle + 1}", "depot_id": index, "capacity_kg": config["vehicle_capacity_kg"]}
             for index in range(len(matrix["depots"])) for vehicle in range(config["vehicles_per_depot"])]
    inventory = {index: config["stock_per_depot"] for index in range(len(matrix["depots"]))}
    depot_count = len(matrix["depots"])
    selected = {zone["id"]: zone for zone in product["clusters"]}
    visit_indices = list(range(depot_count))
    stops = []
    priorities = []
    masses = []
    mass_per_unit = {key: spec["kg_per_unit"] for key, spec in plan["commodity_specs"].items()}
    capacity = config["vehicle_capacity_kg"]
    for index, zone_id in enumerate(matrix["cluster_ids"], depot_count):
        order = plan["cluster_commodities"][zone_id]
        total_mass = sum(value * mass_per_unit[key] for key, value in order.items())
        if not total_mass:
            continue
        # Limit candidate drops per zone to fleet size. The unplanned balance remains in unserved demand.
        split = max(1, math.ceil(total_mass / (capacity * 0.95)))
        for load in range(min(split, len(fleet))):
            part = {key: value // split + int(load < value % split) for key, value in order.items()}
            if any(part.values()):
                visit_indices.append(index)
                stops.append(part)
                priorities.append(max(0.05, selected[zone_id]["severity"]["score"]))
                masses.append(sum(value * mass_per_unit[key] for key, value in part.items()))
    travel = {key: [[matrix[key][row][col] for col in visit_indices] for row in visit_indices]
              for key in ("seconds", "metres")}
    inputs = {"nodes": visit_indices, "num_depots": depot_count, "distance_matrix": travel["metres"],
              "vehicle_time_matrices": [travel["seconds"]] * len(fleet),
              "vehicle_start_indices": [vehicle["depot_id"] for vehicle in fleet]}
    result = solve_priority_weighted_vrp(inputs, fleet, masses, priorities, config["shift_hours"] * 3600,
                                        depot_inventory=inventory, commodities=stops,
                                        stop_penalties=[int(1e8 + 1e9 * priority) for priority in priorities],
                                        search_seconds=config["solver_seconds"]) if fleet and stops else {"routes": []}
    served = dict.fromkeys(plan["commodities"], 0)
    assigned = {key: dict.fromkeys(served, 0) for key in selected}
    latest_delivery = 0
    for route in result["routes"]:
        origin = route["vehicle"]["depot_id"]
        last = origin
        path = []
        for stop in route["stops"]:
            index = stop["node_array_index"]
            destination = visit_indices[index]
            cargo = stops[index - depot_count]
            stop["cluster_id"] = matrix["cluster_ids"][destination - depot_count]
            stop["commodities"] = cargo
            latest_delivery = max(latest_delivery, stop["eta_seconds"])
            for key, value in cargo.items():
                served[key] += value
                assigned[stop["cluster_id"]][key] += value
            path.extend(matrix["paths"].get(f"{last}:{destination}", []))
            last = destination
        path.extend(matrix["paths"].get(f"{last}:{origin}", []))
        route["geometry"] = {"type": "LineString", "coordinates": path}
    unserved_clusters = []
    for zone_id, order in plan["cluster_commodities"].items():
        shortage = {key: amount - assigned[zone_id][key] for key, amount in order.items()}
        if any(shortage.values()):
            zone = selected[zone_id]
            reason = ("Capacity, stock or travel constraints" if zone_id in matrix["cluster_ids"]
                      else "Below routing candidate limit" if zone.get("access_node_id")
                      else "No eligible road approach")
            unserved_clusters.append({"id": zone_id, "name": zone["name"], "reason": reason, "commodities": shortage})
    return {**result, "assumed_resources": True, "depots": matrix["depots"], "vehicle_count": len(result["routes"]),
            "distance_km": round(sum(route["total_distance_m"] for route in result["routes"]) / 1000, 2),
            "vehicle_hours": round(sum(route["total_time_s"] for route in result["routes"]) / 3600, 2),
            "latest_delivery_minutes": round(latest_delivery / 60, 1),
            "served": served, "unserved": {key: plan["commodities"][key] - value for key, value in served.items()},
            "unserved_clusters": unserved_clusters, "candidate_clusters": len(matrix["cluster_ids"]),
            "fleet": fleet, "stock_per_depot": config["stock_per_depot"], "assigned": assigned}
