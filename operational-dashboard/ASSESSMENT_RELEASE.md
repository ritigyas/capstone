# Precision Relief operational assessment

The dashboard at `/command/` opens the Integrated Flood Assessment. A single Amritsar or Gurdaspur selector carries the district through Flood Intelligence, Population & Risk, Relief Planning, Route Optimization, and Validation & Sources. Individual U-Net and Prithvi results are available from the technical appendix, and the synthetic scenario remains accessible through its research API.

All five pages consume the same versioned district product and reject a missing or incompatible release. The historical footprint includes cumulative NRSC positive observations. Separate provenance retains reference-observed water, any gated dated additions, and uncertainty where dry coverage is unavailable. The installed release contains no attributable dated additions. The transparent severity layer is reprojected from the same product for web display without altering categorical values or analysis areas.

The main spatial validation table uses the published `punjab-v3` retrospective evidence. Amritsar's assisted candidate reached 62.75% reference-map recall and 39.72% overlap, up 15.82 and 1.15 percentage points relative to earlier NRSC observations alone, with lower positive agreement precision. Gurdaspur recall improved while IoU fell. These trials withheld the comparison map as an input but lack independent acquisition dates for the archived model masks. The separate quality-screened sensitivity experiments in `reference-v4` use different candidate rules and stay in the appendix. The operational footprint includes the comparison observation and receives no held-out score. Earlier-only rolling comparisons are available on the validation page.

Route comparisons use the same origin, staging node and objective for each baseline and screened route. When the source road extract and reference mask are installed, both modeled depots and shortest-time or shortest-distance objectives are available. Hosts without the road extract expose the released office-based time scenario. Fleet dispatch uses the published flood-screened matrix and reports planning assumptions and unassigned supplies.

## Build the operational products

Run these commands from the Django project. Each rebuild uses a fresh output directory.

```powershell
.venv/Scripts/python.exe manage.py build_reference_assessment --output outputs/assessments/reference-next
.venv/Scripts/python.exe manage.py build_demo_assessment --output outputs/assessments/demo-next
$env:PRECISION_RELIEF_REFERENCE_ASSESSMENT = 'outputs/assessments/reference-next'
$env:PRECISION_RELIEF_DEMO_ASSESSMENT = 'outputs/assessments/demo-next'
.venv/Scripts/python.exe manage.py test
.venv/Scripts/python.exe manage.py runserver
```

The installed releases are `reference-v4` and `demo-v2`. The reference product contains a mask, depth raster, depth severity raster, settlement and population analyses, a flood-screened road matrix and dashboard data. Its experimental directory contains masked trials with the September 4 NRSC raster withheld. The historical reconstruction itself includes that raster and has no independent accuracy score.

If refreshing mapped settlements from the same Geofabrik snapshot used for roads, run:

```powershell
.venv/Scripts/python.exe tools/extract_punjab_settlements.py tmp/northern-zone.osm.pbf data/dem/punjab_districts.geojson data/settlements/punjab_places.geojson
```

## What the estimates mean

- **Population.** The procedure samples each native 100 m GHS-POP cell in 100 equal-weight subcells, clips to the district grid and assigns each sampled resident once to the closest flood component and one distance band. Distance is measured from the center of the nearest wet raster cell. The 250 m, 500 m, 1 km and 2 km totals are cumulative. The official bulletin presents government-reported impacts. The settlement layer uses named OpenStreetMap points and assigns directly exposed estimates to the closest mapped place within 1 km. These catchments are geographic screening areas. The source supplies neither village boundaries nor verified village totals.
- **Depth.** Copernicus GLO-30 elevations are generally orthometric metres relative to EGM2008. A robust local DEM residual flags isolated terrain artifacts. A component-specific, local lower-quartile rim estimates the surface where there are enough samples. Negative differences, large gaps and insufficient rim support stay unknown. Mean, median and p95 are calculated only on supported cells. These are estimates from terrain. No field water-depth measurements were available. [Copernicus DEM product handbook](https://dataspace.copernicus.eu/sites/default/files/media/files/2024-06/geo1988-copernicusdem-spe-002_producthandbook_i5.0.pdf)
- **Clusters.** The flood mask preserves each physical component for area calculation. Relief grouping joins nearby components with assigned residents and avoids merging known disconnected road groups. When a verified settlement polygon is supplied it can also connect components. Priority combines population, supported p95 depth, area, road access, isolation and vulnerability when available. Each term is normalized and missing terms are omitted and reweighted. The sensitivity interval varies each available weight by ±25%. We lack a verified vulnerability layer for these districts.
- **Roads.** Screening removes road segments that intersect the flood footprint. It compares baseline and screened round-trip reachability within a 1 km approach distance. These are modeled impacts on an in-district road extract. The road measures cannot establish actual closures or exclude cross-district detours. [Geofabrik Northern Zone](https://download.geofabrik.de/asia/india/northern-zone/index.html)
- **Demand and dispatch.** Choose direct exposure, broader proximity, the government count or the synthetic population. Official counts enter planning as district totals and are allocated to zones by proximity weights. The support levels use 25%, 50% and 100% of the selected population. The proximity basis uses 500 m at every support level. Daily supply quantities scale over 1, 3 or 7 days. Household and medical/shelter kit allowances, cargo weights, depot stocks and fleet are configurable assumptions. The optimizer enforces per-truck capacity, per-depot commodity stock, flood-screened paths and an eight-hour round trip. It considers up to 20 reachable priority clusters and reports all omitted or unassigned quantities. Its output is a plan. [Sphere Handbook](https://spherestandards.org/handbook/)

## Dated model inference

The trained checkpoint files and inference CLI are in the companion capstone workspace. The installed U-Net uses Sentinel-1 VV/VH in dB with clipped values and the training normalization. Both classifiers emit two logits and inference applies a two-class softmax using channel 1 for flood. The optical checkpoint is a legacy raw-DN model using B02, B03, B04, B8A, B10 and B11. It requires its original channel convention. To use scaled reflectance with B12 instead of B10, train and validate the reflectance profile and supply its matching checkpoint. Optical event inference must have an aligned cloud and shadow mask. The recorded threshold is used only with its matching checkpoint. The model reruns and training-chip diagnostic are stored in `outputs/research/inference-audit-v1`.

Run the companion `code/scripts/inference.py` with the matching checkpoint, `--input`, `--metadata`, and for optical imagery `--scl`. The observation JSON records acquisition time with timezone, sensor, district code, product ID, processing version and phase. Use the emitted probability raster with explicit NoData and inference JSON. Add both files under `data/inference/<district-code>/` and register them in `manifest.json`:

```json
{
  "unet_sar": {"probability": "radar_flood_prob.tif", "metadata": "radar_inference.json"},
  "prithvi_optical": {"probability": "optical_flood_prob.tif", "metadata": "optical_inference.json"}
}
```

The fusion checks acquisition proximity to the reference, valid district coverage, positive footprint overlap, excessive extent, checkpoint identity and optical cloud/shadow screening. Valid probabilities vote with district sensor weights. Nearby additions need terrain support. Additions farther from mapped flooding need corroboration by both temporally comparable sensors. The actual 2025 district scenes are absent from the workspaces. The historical raw masks cannot supply attributable probabilities, so no dated model pixels were added in this release.

## Pages and endpoints

- `/command/`, `/command/population/`, `/command/relief/`, `/command/route-optimization/`, `/command/validation/`
- `GET /api/integrated-assessment/<id>/map/` and `GET /api/integrated-assessment/<id>/severity.png`
- The Validation & Sources technical appendix links to the retained comparison, accuracy and research pages.
- `/command/population/`, `/command/relief/`, `/command/route-optimization/`
- `GET /api/operations/<id>/population/`
- `GET /api/operations/<id>/relief/?scenario=low&days=1` uses the official reported population by default. Pass `basis=direct` for the number residing inside the mapped flood footprint.
- `GET /api/operations/<id>/routes/?basis=broader&scenario=moderate&days=3`

The common population comparison is residents inside the chosen flood footprint or within 500 m of it, clipped to the district. Rebuild the raw model counts with `.venv/Scripts/python.exe manage.py build_raw_proximity` after changing the historical raw event footprints. The proximity planning basis always uses 500 m. Low, moderate and high change the share of residents supported.

Select the simulated basis from the command planning pages. Synthetic results are kept out of the research and production operations APIs.

