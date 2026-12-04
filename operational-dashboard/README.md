# Precision Relief

Precision Relief is an integrated AI-assisted, reference-guided flood reconstruction and disaster response decision-support framework for population exposure assessment, relief prioritization and hazard-aware logistics optimization. The application is a historical flood assessment and planning prototype for the 2025 Punjab floods in Amritsar and Gurdaspur.

## Run the dashboard

Open PowerShell in the Django project directory. The supplied database and assessment release already contain both Punjab case studies.

```powershell
cd D:\precision_relief-2
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8190
```

Open `http://127.0.0.1:8190/command/`. For a fresh environment, use Python 3.13, run `py -3.13 -m venv .venv`, and install `requirements.txt` before migrating. The `requirements-lock.txt` file records the original mentor evaluation environment. A fresh empty database needs the Amritsar and Gurdaspur district records from the supplied case studies. The synthetic seed command is for the research demo.

The **Objective 1 · Flood Detection** tab displays the Capstone results within the same Django site. Open `http://127.0.0.1:8190/` for all three objectives. The bundled Objective 1 assets are under `dispatch/static/dispatch/objective1/`.

## Architecture and navigation

| Page | Responsibility |
|---|---|
| Flood Intelligence | District KPIs, reconstructed inundation, severity and road layers, and priority relief zones |
| Population & Risk | Deduplicated GHS-POP exposure bands, bulletin comparison, estimated depth, and settlements |
| Relief Planning | Editable population, demand, fleet and stock assumptions, plus zone-level allocation and shortages |
| Route Optimization | Same-endpoint baseline and screened approaches, plus capacity- and stock-constrained fleet dispatch |
| Validation & Sources | Dated NRSC checks, retrospective model evidence, source registry, and technical appendix |

The district selector carries through all five pages. They use the installed district-specific `reference-v4` product and display its version. Dated NRSC positive observations define the current footprint. A gated Sentinel/AI workflow can add attributable predictions once suitable dated, quality-screened probability products exist. The installed release contains zero supplementary model pixels. Original U-Net and Prithvi results are available in the technical appendix.

The same footprint feeds 30 m terrain analysis, area-weighted 100 m GHS-POP exposure, road-aware relief grouping, and OpenStreetMap road screening. Planning separates government-reported affected counts from modeled residential exposure. The allocation method apportions official totals using modeled proximity weights. Depths, road passability, fleet availability, and supplies remain scenario inputs or estimates requiring local verification. See [Assessment methodology](ASSESSMENT_RELEASE.md), [Data provenance](DATA_PROVENANCE.md), and [Validation results](VALIDATION_REPORT.md).

## Archived mentor evaluation

**Evaluation window:** 11–19 October 2026  
**Project:** Flood-aware relief dispatch planning prototype  
**Evaluation format:** Combined Third and Fourth Mentor Evaluations

This document summarizes the current work in progress, its implementation and integration status, and the experiment represented by the data stored in `db.sqlite3`. It is intended to be presented with the running code and the relevant project files to the assigned mentor.

> This evaluation described the original synthetic `Demo District`. The current database also contains the two historical Punjab case studies. The archived figures in `docs/results/` describe the synthetic experiment.

## 1. Project objective

Build a prototype that uses a flood mask and a road graph to identify affected or isolated clusters, rank relief needs, and generate capacity- and time-constrained vehicle routes from a Senior Authority Building (SAB). The intended operational flow is:

1. Ingest or build a district road graph.
2. Ingest a flood mask for a flood event.
3. Mark road edges that overlap the mask as submerged and calculate cluster priorities.
4. Compute travel-time and distance matrices over the remaining graph.
5. Use the OR-Tools vehicle-routing solver to assign eligible clusters to available vehicles.
6. Persist routes, stops, and cargo manifests for command-map/API consumption and mission-sheet generation.

## 2. Progress mapping

| Planned objective / artifact | Current implementation | Evidence in this workspace | Evaluation status |
|---|---|---|---|
| Model districts, flood events, roads, relief clusters, SABs, vehicles, inventory, runs, routes, and stops | Django models and initial migration | `dispatch/models.py`; `dispatch/migrations/0001_initial.py` | Implemented in software; currently demonstrated with synthetic records |
| Build and persist a district road graph | OSMnx graph-build service and management command | `dispatch/services/road_graph.py`; `dispatch/management/commands/build_road_graph.py` | Code path implemented; current database instead uses the seeded synthetic grid |
| Ingest a flood mask | GeoJSON ingestion and optional raster vectorization | `dispatch/management/commands/ingest_flood_mask.py` | Code path implemented; current event is generated synthetic GeoJSON |
| Prune submerged edges and identify isolated nodes | Buffered line–mask intersection and graph reachability from active SABs | `dispatch/services/pruning.py` | Demonstrated in the seeded run: 12 edges pruned and 1 islanded node recorded |
| Rank clusters by need and isolation | Configurable weighted normalized score | `dispatch/services/priority.py`; `precision_relief/settings.py` | Scores are stored for all six demo clusters |
| Produce routes under time and capacity constraints | Shortest-path matrices plus OR-Tools VRP | `dispatch/services/distance_matrix.py`; `dispatch/services/vrp_solver.py` | Matched synthetic pair saved; both modes cover 1 of 5 active clusters; four capacity omissions are explained |
| Expose dispatch state and generate mission-sheet payloads | Django REST Framework endpoints, JSON mission-sheet service, and locally served command dashboard | `dispatch/views.py`; `dispatch/urls.py`; `dispatch/services/mission_sheet.py`; `templates/dispatch/integrated.html` | Archived prototype demonstrated with synthetic dispatch data |
| Integrate physical hardware or field equipment | No hardware interface or device integration found in the repository | No hardware code, device logs, or hardware artifacts found | Not demonstrated; vehicles and supplies are database models only |
| Compare against baseline / field outcomes | Matched flood-pruned/unpruned comparison command, run snapshots, and per-cluster solver diagnostics added | New matched synthetic comparison archived in `docs/results/dispatch_comparison_demo.json` | Software comparison demonstrated on synthetic data; real-district and field outcomes remain unavailable |

### Implementation updates after the evaluation report

The local, non-deployed prototype now includes a browser-based command dashboard served by Django, plus `routing_mode`, configuration snapshots, and per-cluster assignment diagnostics on each dispatch run. A matched comparison command runs the flood-pruned graph and an unpruned baseline using the same flood event and frozen priority scores. Route starts and ends follow each vehicle's assigned SAB; configured vehicle speeds affect travel-time matrices; and OSM one-way edges remain directional. Raster masks are transformed to WGS84 on ingestion, flood areas use geodesic area, and edge-buffer overlap is calculated in a local metric CRS. These are implementation updates only; they do not turn the synthetic database into real-world validation evidence. Dashboard deployment and operational use remain deferred.

### Current stage

The project is at a **software prototype / partial-integration stage**. The data models, flood-aware graph processing, priority scoring, route optimization, persistence, API layer, and local command dashboard are present. A seeded end-to-end run and a matched synthetic baseline comparison exist in SQLite. The available evidence does not establish a connected hardware system, live satellite/OSM ingestion, deployed operations, or field-validated routes.

## 3. Component integration

| Component | Integration in the current prototype | Evidence / limitation |
|---|---|---|
| Django application + SQLite | Models and services persist demo inputs and dispatch outputs | `db.sqlite3` contains one district, one event, one run, one route, and one stop |
| Road network | Road nodes and edges are loaded into NetworkX; OSMnx import path is provided | Demonstrated data is a generated 8×8 grid, not downloaded OSM data |
| Flood input | Flood-event model accepts GeoJSON; ingestion command can vectorize a raster mask | Demo event uses a synthetic polygon; no real SAR/optical model is included in the workspace |
| Routing | NetworkX shortest paths feed OR-Tools with multi-depot starts, per-vehicle speeds, capacity, a configured time window, and cluster omission diagnostics | Latest synthetic pair covers 1 of 5 active clusters in both modes; the other 4 exceed every individual vehicle capacity |
| API / mission output | DRF exposes dispatch and command-map endpoints; mission service creates JSON; dashboard reads the command-map API | Local dashboard source is present; no hosted client or generated mission-sheet PDF was found |
| Hardware | No sensor, GPS, radio, vehicle controller, or field device adapter | No physical integration claim is supported by the current artifacts |

## 4. Implementation details

### Flood-aware dispatch pipeline

The main orchestration entry point is `dispatch/services/pipeline.py::run_dispatch_cycle`:

`prune_district_graph` → `compute_islanded_nodes` → `recompute_cluster_priorities` → `build_time_distance_matrix` → `solve_priority_weighted_vrp` → persist `DispatchRun`, `Route`, and `RouteStop` records.

The road graph service makes persisted edges traversable in both directions. The pruning service buffers each edge geometry using the configured tolerance and calculates its overlap with the event mask; edges at or above the overlap threshold are excluded from the live graph. Reachability is computed from active SAB road nodes. Cluster priority is based on min–max normalized population, measured flood depth in metres, rate of rise, and isolation values. A missing depth value contributes zero to the depth-priority term.

### Report-based flood depth

The depth placeholder has been replaced with a nullable `flood_depth_m` field. Synthetic demo records leave it unset, and the dashboard labels it “Depth not calculated.” The district case-study workflow now estimates FwDET-style depth from U-Net or Prithvi flood masks and Copernicus terrain, using the report's (D(p)=\max(0,\mathrm{WSE}(p)-Z(p))) equation and its 0.3 m, 1.0 m, and 2.0 m severity thresholds. See [the method, run command, four district outputs, and limitations](docs/depth_estimation_method.md). These are terrain-derived model estimates; they are not hydraulic simulation or validated observations.

### Settings recorded in the implementation

| Setting | Current value |
|---|---:|
| Priority weight — affected population | 0.35 |
| Priority weight — flood depth (metres, normalized within event) | 0.20 |
| Priority weight — rate of rise | 0.15 |
| Priority weight — isolation | 0.30 |
| Edge buffer tolerance | 6 m |
| Submerged-edge overlap threshold | 0.30 |
| Routing time limit | 20 s |
| Configured golden-hour constraint | 48 h (172,800 s) |
| Demo vehicle capacity | 800 kg per vehicle |

The solver’s routing objective multiplies travel time by an inverse destination-priority factor, while separate dimensions constrain travel time and vehicle cargo weight. Unassigned locations are permitted with a penalty. The code currently uses the same road-graph travel-time weights for routing; the per-vehicle speed defaults in settings are not visibly applied in the matrix-building path, so vehicle-specific travel speeds should be verified before making operational travel-time claims.

## 5. Experimental setup and data settings

The results below are read from the local SQLite database at the time this report was prepared. The repository’s `seed_demo_district` command generates an 8×8 synthetic road grid, one SAB, three vehicles, one synthetic flood polygon, and six deterministic demo clusters. Their flood depth is intentionally unset until a terrain-backed estimate is provided. The stored event is labeled `fused` and has a confidence value of 0.91, but this is seeded metadata and **not** a model inference result.

| Experiment input | Stored demo value |
|---|---:|
| District | Demo District (`DEMO01`, synthetic) |
| Road graph | 64 nodes; 112 stored edges |
| Flood event | 1 synthetic GeoJSON event; `demo-synthetic-scene` |
| Flood extent metadata | 4.2 km² (seeded value) |
| Mean confidence metadata | 0.91 (seeded value) |
| Relief clusters | 6 |
| Active vehicles | 3 (two boats, one truck; 800 kg capacity each) |
| Persisted dispatch runs at original report snapshot | 1 (`routed`) |
| Evaluation-period runs | Not established; stored run timestamp predates the evaluation window |

The original persisted run is dated **2 August 2026**, before the scheduled evaluation window. It is retained as the historical report snapshot, not as work performed during 11–19 October. New paired synthetic runs from **24 November 2026** are documented below.

## 6. Results and observations

| Metric | Stored result | Interpretation |
|---|---:|---|
| Run status | `routed` | Pipeline reached its route-persistence completion state |
| Flood-pruned edges | 12 | Edges marked submerged in this synthetic mask run |
| Islanded road nodes | 1 | Nodes not reachable from any active SAB after pruning |
| Eligible clusters | 5 of 6 | One cluster was `normal` and not an active routing candidate |
| Clusters covered | 1 | One of the five active candidates appears in the saved route |
| Clusters not assigned | 4 | Run record labels these as `clusters_unreachable`; operationally, this means unassigned by this run and does not alone prove physical inaccessibility |
| Routes / stops persisted | 1 / 1 | One vehicle route containing one stop |
| Route distance | 13,200 m (13.2 km) | Stored distance for the saved route |
| Route travel time | 1,584 s (26.4 min) | Stored model travel time; not observed field travel time |
| Stop ETA | 1,584 s (26.4 min) | Saved arrival estimate for the single stop |
| Solver wall time | 0.005521 s | Time recorded around the solver call in this run; hardware/runtime-specific and not a benchmark |
| Saved stop | Cluster-5, priority 0.390693 | Highest priority among the six stored cluster scores; it was assigned |

### Observations

- Flood-mask overlap changes graph availability in the demo: the run records 12 pruned edges and one islanded node.
- Cluster-5 has the highest stored priority score (0.390693) and is the sole saved stop. The scores are normalized demo outputs, not calibrated risk probabilities.
- In the original saved run, four active candidates were left unassigned. The new run diagnostics in the November comparison identify the cause for each candidate.
- The configured 48-hour limit is a model constraint. Meeting it in a synthetic computation does not validate a real rescue “golden hour” response target.
- The November comparison is a synthetic baseline result only. Field travel time, delivery confirmation, and ground-truth flood status remain unavailable; no real-world improvement percentage is claimed.

### New matched synthetic comparison (24 November 2026)

The new comparison command was run on the existing `DEMO01` synthetic grid and event. It reused the flood-pruned priority scores for both runs, so graph availability was the comparison variable.

| Mode | Pruned edges | Islanded nodes | Clusters covered / active | Route distance | Modeled route time |
|---|---:|---:|---:|---:|---:|
| Flood-pruned | 12 | 1 | 1 / 5 | 26.4 km | 52.8 min |
| Unpruned baseline | 0 | 0 | 1 / 5 | 22.0 km | 44.0 min |

Four clusters were omitted in both runs because each cluster's total modeled demand exceeded the 800 kg capacity of every individual vehicle. The flood-pruned route is 20% longer and slower in this synthetic grid while covering the same single cluster. This is a routing trade-off in the seeded network, not evidence of real-world safety, effectiveness, or travel time. Full run inputs, outputs, and diagnostics are saved in `docs/results/dispatch_comparison_demo.json` (run IDs 4 and 5).

The local dashboard and API were exercised with Django's test client. The regression suite passed 5 cases covering dashboard/API response, one-way road direction, repeatable metric pruning, raster reprojection/geodesic area, and multi-depot vehicle selection. `manage.py check`, `makemigrations --check --dry-run`, and `pip check` also passed.

### Comparative analysis status

`run_dispatch_comparison` runs the same event, depots, vehicles, demands, and settings in two modes: (A) flood-pruned graph and (B) unpruned graph. It freezes priority scores from the first run so graph availability is the comparison variable, and reports assigned clusters, distance/time, priority coverage, solver omissions, and run IDs. The synthetic result is archived; repeat on a real or public district input before drawing wider conclusions. Field route verification remains future work.

## 7. Result figures

These figures are generated from the stored synthetic demo database values. They are explanatory result diagrams, not photographs, screenshots of a live dashboard, or geographic maps.

### Synthetic road graph and flood/pruning result

![Schematic of the seeded 8 by 8 road grid, synthetic flood polygon, and persisted cluster/depot locations](docs/results/synthetic-network.svg)

### Stored priority scores and assignment status

![Bar chart of the six stored cluster priority scores; only Cluster-5 is saved as routed](docs/results/cluster-priorities.svg)

### Persisted dispatch-run summary

![Summary graphic showing pruned edges, islanded nodes, coverage, route distance and modeled time](docs/results/dispatch-run-summary.svg)

## 8. Reproduction

From the project root, install dependencies and create a local synthetic demo:

```powershell
python -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements-lock.txt
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py seed_demo_district
.venv\Scripts\python.exe manage.py run_dispatch_cycle --district-code DEMO01 --flood-event-id <event-id>
```

`requirements.txt` lists compatible version ranges; `requirements-lock.txt` records the exact environment used for the verified run (Python 3.13.5).

The seed command prints the flood-event ID. Use that ID in the dispatch command. Seeding creates synthetic records; it does not download a real road graph, run a flood-segmentation model, connect hardware, or validate field conditions. To use actual inputs, configure a real district and road graph, then ingest a georeferenced GeoJSON or supported raster flood mask with documented provenance and coordinate reference system.

For a matched flood-pruned versus unpruned graph comparison, with priority scores held fixed after the pruned run:

```powershell
.venv\Scripts\python.exe manage.py run_dispatch_comparison --district-code DEMO01 --flood-event-id <event-id> --output docs/results/dispatch_comparison_demo.json
```

Each saved run records its graph mode and a cluster-ID keyed diagnostic explaining why an unassigned cluster had no road node, no active depot/vehicle, insufficient capacity, no round-trip reachability, a round trip beyond the configured time limit, or was left out by solver trade-offs. The legacy `clusters_unreachable` field is the count of unassigned candidates; it does not mean all of them are physically unreachable.

The API routes are mounted below `/api/`:

- `POST /api/road-graph/sync/` — build and persist an OSMnx graph for a district.
- `POST /api/dispatch/trigger/` — execute pruning, scoring, routing, and persistence; request body requires `district_id` and `flood_event_id`.
- `GET /api/command-map/<district_id>/` — retrieve district, SAB, cluster, edge, and latest-run payload.
- `GET /command/<district_id>/` — locally served command dashboard for that district.
- `GET /api/resource-gap/<district_id>/` — compare recorded cluster demand with SAB inventory.
- `POST /api/routes/<route_id>/mission-sheet/` — create and return a mission-sheet JSON payload.

For local review only, start Django's development server and open the dashboard for the seeded district:

```powershell
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8000
```

Open `http://127.0.0.1:8000/command/1/` after the demo district exists. This command runs the archived mentor demo locally.

### Deploying Objectives 2 and 3 to Vercel

Deploy this directory as its own Vercel project with the **Django** framework preset and the project root set to this directory. Django serves the five dashboard pages at `/command/`. Vercel collects the static files from the Django app. The upload includes the versioned Punjab assessment, the road extract used for route comparisons, and the summary and overlays used by the research appendix. Raw inputs, older runs, scratch files, and the SQLite database stay local.

Run these commands in PowerShell. The existing `.vercel` link names the `precision-relief` project. Confirm the account and team when linking.

```powershell
Set-Location 'D:\precision_relief-2'
npx.cmd --yes vercel@latest login
npx.cmd --yes vercel@latest link
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

In Windows Command Prompt, use `cd /d "D:\precision_relief-2"` for the first line. The login, link, and dependency installation commands also work there. Use PowerShell 7 for the database migration and import block below.

For a fresh setup, create the environment first with `py -3.13 -m venv .venv`. Provision a fresh PostgreSQL database with TLS, then add these values to the linked project's **Production** environment. Enable **Automatically expose System Environment Variables** for the deployment hostnames.

```powershell
.\.venv\Scripts\python.exe -c "from django.core.management.utils import get_random_secret_key; print(get_random_secret_key())"
npx.cmd --yes vercel@latest env add PRECISION_RELIEF_SECRET_KEY production --type secret
npx.cmd --yes vercel@latest env add DATABASE_URL production --type secret
npx.cmd --yes vercel@latest env add VERCEL_SUPPORT_LARGE_FUNCTIONS production
```

Paste the generated secret into the first prompt, the PostgreSQL URL into the second, and `1` into the third. If a variable already exists, check its value in the Vercel dashboard and update it there if needed. Vercel's large-function support requires Fluid compute. For custom hostnames, set `PRECISION_RELIEF_ALLOWED_HOSTS` to a comma-separated list of hostnames without schemes.

For the first deployment, load the supplied case studies into the **new** PostgreSQL database. The export contains the `dispatch` app's data, including both districts, and omits Django users and sessions. Review it before publishing if your local database has personal or private records. This step is for an empty destination. Run only migrations for subsequent releases.

```powershell
$fixture = Join-Path ([System.IO.Path]::GetTempPath()) ("precision-relief-" + [guid]::NewGuid() + ".json")
Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
.\.venv\Scripts\python.exe -X utf8 manage.py dumpdata dispatch --output $fixture
if ($LASTEXITCODE -ne 0) { throw 'SQLite export failed' }

$env:DATABASE_URL = Read-Host 'Paste the PostgreSQL connection URL' -MaskInput
try {
    .\.venv\Scripts\python.exe manage.py migrate --noinput
    if ($LASTEXITCODE -ne 0) { throw 'PostgreSQL migration failed' }
    .\.venv\Scripts\python.exe -X utf8 manage.py loaddata $fixture
    if ($LASTEXITCODE -ne 0) { throw 'Dispatch data import failed' }
} finally {
    Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue
}
Remove-Item -LiteralPath $fixture

npx.cmd --yes vercel@latest deploy --prod --logs
```

Open the deployment URL at `/command/`. Select both districts and check **Population & Risk**, **Relief Planning**, and **Route Optimization**. Verify the road comparisons and the research overlays under **Validation & Sources**. To deploy a preview, configure the same variables for Preview using a separate PostgreSQL database, initialize that database, and run `npx.cmd --yes vercel@latest deploy --logs`.

## 9. Documentation to bring to the mentor

- This README and the source files listed in the progress mapping.
- A live walkthrough or recorded output from a newly run demo, if available.
- Actual input flood-mask provenance, source imagery/model details, CRS, and confidence-calibration evidence, if real data has since been added.
- Hardware/software architecture, interface specifications, and connection logs if hardware integration has since been completed.
- Reproducible baseline and current-mode run outputs, performance measurements, and field observations when available.
- Result images in `docs/results/`; replace or supplement the synthetic diagrams with dated, labeled screenshots and field photographs when real experiments are conducted.

## 10. Limitations and remaining non-deployment work

1. Supply a documented real or publicly reproducible district dataset, with usage permission, CRS, and source metadata; the checked-in data remain synthetic.
2. Exercise raster-to-WGS84 and metric edge-overlap processing against independently known geospatial examples and representative district data.
3. Run and archive the matched baseline comparison on a real or public district graph; compare reachability, assignments, route time/distance, and priority coverage.
4. Confirm demand weights, per-vehicle speeds, capacities, service/loading time, and route constraints with operational assumptions. Current speed values are configured estimates, not observed travel speeds.
5. Add waterway or boat-transfer network data before making multimodal boat/road route claims. The current routing graph is road-only; boat speed on it is a configurable model assumption.
6. Add rainfall/discharge forecast feeds and inundation prediction only when reproducible data sources and model inputs are available.
7. Validate route passability, priority weights, mission content, and system usefulness with disaster-management stakeholders or field exercises. Do not claim operational validation from the synthetic demo.

The archived mentor evaluation deferred dashboard deployment, live GPS telemetry, offline mobile tools, satellite streaming, and field-device integration.

---

**Evaluation note:** This report describes repository and database evidence available for the scheduled combined Third and Fourth Mentor Evaluations (11–19 October 2026). Update it with mentor feedback and newly collected evidence after the presentation.
