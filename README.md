# Precision Relief

Precision Relief is a historical flood assessment and relief-planning prototype for the **2025 Punjab floods in Amritsar and Gurdaspur, India**. It combines satellite flood mapping research with an interactive Django dashboard for assessing exposure, prioritizing relief zones, and planning deliveries.

## Project objectives

1. **Detect flooding from satellite imagery.** Train U-Net with Sentinel-1 radar imagery and NASA–IBM Prithvi with Sentinel-2 optical imagery. Evaluate both models on the same 90 labeled Sen1Floods11 test chips. Retain the archived Punjab masks, diagnostic figures, and connected flood patches. The Objective 1 dashboard displays saved scene results for both districts.
2. **Estimate residential population exposure.** Align mapped inundation and district boundaries with the 2025 GHS-POP population grid. Estimate residents inside or near inundation, including within 500 m. Present these estimates alongside the government-reported affected population, which measures broader reported impacts.
3. **Estimate severity and rank relief zones.** Use Copernicus DEM elevations to estimate flood depth where terrain support is sufficient. Group nearby flooded patches into relief zones and rank them using available population, depth, area, and road access factors. Flag potential isolation where screening removes modeled round-trip road access. Include vulnerability when verified data are available.
4. **Integrate assessment and optimize relief delivery.** Display flood intelligence, population risk, relief requirements, routes, and validation in a Django dashboard. Compare baseline and flood-screened approaches on a directed OpenStreetMap network. Use OR-Tools to plan multi-vehicle deliveries within payload, depot stock, and trip-duration constraints, and report unassigned demand.

The dashboard’s installed **reference-v4** footprint combines nine dated NRSC inundation observations and contains **zero supplementary model pixels**. The archived model predictions are research outputs. Residential exposure, terrain-based depth, and road conditions are modeled estimates for historical planning.

## Run the integrated dashboard

Use Python 3.13. Start in the repository root. On macOS or Linux, replace `py -3.13` with `python3.13` and `.\.venv\Scripts\python.exe` with `./.venv/bin/python`.

```powershell
cd operational-dashboard
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe manage.py migrate
.\.venv\Scripts\python.exe manage.py loaddata punjab_public_demo
.\.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8190
```

Use the fixture with a fresh database. It supplies the two study districts, public office locations, and archived model event records for the comparison pages. The assessment releases supply district metrics, relief zones, and fleet matrices.

| Page | Local route |
| --- | --- |
| Objective 1: Satellite flood detection | [Open](http://127.0.0.1:8190/command/objective-1/) |
| Flood Intelligence | [Open](http://127.0.0.1:8190/command/) |
| Population & Risk | [Open](http://127.0.0.1:8190/command/population/) |
| Relief Planning | [Open](http://127.0.0.1:8190/command/relief/) |
| Route Optimization | [Open](http://127.0.0.1:8190/command/route-optimization/) |
| Validation & Sources | [Open](http://127.0.0.1:8190/command/validation/) |
| Model Comparison | [Open](http://127.0.0.1:8190/command/comparison/) |

To serve the standalone Objective 1 viewer, run `python -m http.server 8080 --directory dashboard` from the repository root and open [localhost:8080](http://127.0.0.1:8080/). For a static Vercel deployment, use `dashboard` as the root directory and **Other** as the framework preset.

## Repository layout

| Path | Contents |
| --- | --- |
| [code/](code/) | Model definitions, preprocessing, training, and inference |
| [Testing_code_of_unet_prithvi/](Testing_code_of_unet_prithvi/) | Benchmark, calibration, Punjab comparison, and figure-generation scripts |
| [dashboard/](dashboard/) | Standalone Objective 1 viewer and saved scene visuals |
| [data/splits/](data/splits/) | Sen1Floods11 benchmark split lists |
| [punjab_results/](punjab_results/) | Historical district prediction rasters, overlays, and evaluation notes |
| [outputs/](outputs/) | Selected benchmark metrics, model histories, and publication figures |
| [operational-dashboard/](operational-dashboard/) | Django app, API, templates, tests, study fixture, and versioned assessment products |

## Data and reproducibility

The dashboard runs with the bundled assessment products. Training from scratch requires Sen1Floods11 imagery and labels. Rerunning model inference requires separately supplied checkpoints. Rebuilding the underlying research release requires the full-resolution source DEM mosaic and raw NRSC WCS exports. The aligned district rasters used by the operational assessment builder are bundled. For methods and source details, see the [data provenance](operational-dashboard/DATA_PROVENANCE.md), [assessment release](operational-dashboard/ASSESSMENT_RELEASE.md), and [validation report](operational-dashboard/VALIDATION_REPORT.md).

Satellite inundation data courtesy of the National Remote Sensing Centre, ISRO, Government of India. Road and settlement data © [OpenStreetMap contributors](https://www.openstreetmap.org/copyright), via Geofabrik.
