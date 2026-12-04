# Punjab flood case-study dashboard

Open [the command dashboard](http://127.0.0.1:8002/command/) and select Amritsar or Gurdaspur and either flood model. The interactive map uses the locally served Leaflet library, district geometry and local OpenStreetMap road vectors. It works without a connection to a tile provider. The reference dashboard displays both model outputs against the dated district bulletin and links the underlying evidence. The [reference CSV](../data/punjab_2025_reference.csv) is the source of truth for the published figures shown there.

## Rebuild data and run

The application uses the four supplied 30 m FwDET rasters in `outputs/depth_estimates`. From the project root:

```powershell
.venv/Scripts/python.exe manage.py migrate
.venv/Scripts/python.exe manage.py load_punjab_case_studies
.venv/Scripts/python.exe manage.py estimate_population_exposure
.venv/Scripts/python.exe manage.py prepare_case_study_routes
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8002
```

The estimated population and the routing results are stored against each flood event in SQLite. Re-run both enrichment commands after reloading the case studies. If the local source files need to be recreated:

```powershell
.venv/Scripts/python.exe tools/prepare_ghsl_population.py PATH_TO_GHSL_TILE_ZIP
.venv/Scripts/python.exe -m pip install osmium==4.3.2
.venv/Scripts/python.exe tools/extract_punjab_roads.py PATH_TO_OSM_PBF
```

- Population input uses the [JRC GHS-POP R2023A 2025 population projection](https://human-settlement.emergency.copernicus.eu/ghs_pop2023.php), [Mollweide 100 m tile R6_C25](https://jeodpp.jrc.ec.europa.eu/ftp/jrc-opendata/GHSL/GHS_POP_GLOBE_R2023A/GHS_POP_E2025_GLOBE_R2023A_54009_100/V1-0/tiles/GHS_POP_E2025_GLOBE_R2023A_54009_100_V1_0_R6_C25.zip).
- Road input uses [Geofabrik Northern Zone, 23 November 2026 snapshot](https://download.geofabrik.de/asia/india/northern-zone/northern-zone-261123.osm.pbf), with data from [OpenStreetMap contributors under the ODbL](https://www.openstreetmap.org/copyright).

## Interpret the results

- Exposure allocates the population of each 100 m GHSL cell by its modeled flood fraction. The calculation uses 10 m subcell sampling in the equal-area GHSL grid. District totals use all wet cells, including fragments below the cluster display minimum of 20 connected pixels.
- Both models use the same district exposure method. The comparison retains each full footprint and shows how extent and exposure change when the analysis includes only modeled depths of at least 0.30 m. This fixed depth screen is a sensitivity check. The bulletin counts district-wide people affected over multiple weeks, including impacts beyond inundation at a person's residence. The supplied rasters lack acquisition timestamps and encode dry pixels and missing observations as the same value. Evaluating model accuracy would require independent flood observations aligned to the modeled scene and equivalent exposure definitions.
- Routing uses mapped public motor-vehicle roads clipped to the district and respects mapped one-way directions. Road segments intersecting any modeled flood cell are removed before routing. The dashboard compares fastest modeled paths to the same road access point, up to 1 km from the selected zone. The road sequence begins at the nearest mapped node within 250 m of the district office. Estimated timings use road-class speeds. Turn relations, bridge elevations, traffic and official closures are outside the simulation. The 2026 road network supports a retrospective scenario for the 2025 event.
- The NRSC/ISRO flood map covers parts of both districts and provides an independent qualitative reference. The cited 2023 Punjab study supports the remote-sensing methodology and concerns a different flood.

## Model evaluation view

The [model evaluation panel](http://127.0.0.1:8002/command/#model-evaluation) compares GHSL exposure with two dated Punjab bulletins. The signed gap uses modeled residents minus reported people affected. The percentage uses the reported count as denominator. The 0.30 m screen measures sensitivity with the same population grid. The spatial diagnostics describe the shared 30 m FwDET grid and use each model's entire mapped footprint, including small zones. The model-to-model IoU indicates spatial agreement. Punjab segmentation accuracy requires independent, time-matched flood labels and an observation validity mask.

Refresh spatial diagnostics after changing the depth rasters. The optional holdout input imports the separate, labeled Sen1Floods11 benchmark from the capstone evaluation.

```powershell
.venv/Scripts/python.exe manage.py prepare_punjab_evaluation --holdout 'C:/Users/ritig/Desktop/capstone/outputs/publication_results/matched_test_summary.json'
```

## NRSC event assessment

The [event assessment](http://127.0.0.1:8002/command/#event-assessment) uses nine public NRSC / ISRO Bhuvan WCS snapshots from 31 August through 17 September 2025. Binary value 1 is the published inundation footprint. Value 0 is NoData. The workflow aligns the positive footprints to the existing 30 m grid and clips to each district. Date unions count repeat observations of a location once.

The reference-assisted footprint keeps the published inundation and adds model-predicted pixels within 90 m (three analysis pixels) of it. The reserved 4 September comparison uses only the earlier NRSC maps when building the reference-assisted footprint. Because the supplied model rasters lack acquisition dates and the reference lacks known dry coverage, reported IoU measures overlap between mapped positive footprints. The event-wide estimates include the reserved date.

The 100, 250 and 500 m scenarios count residents near the published footprint using the same area-weighted GHSL population grid. The 500 m option displays the broadest of the three scenarios by default. Proximity indicates potential neighborhood disruption. Bulletin totals were used for comparison after estimation.

To rebuild from the nine source rasters in `data/nrsc`:

```powershell
.venv/Scripts/python.exe manage.py prepare_punjab_event_assessment
```

The published rasters can be requested from the [NRSC Bhuvan WCS](https://bhuvan-gp1.nrsc.gov.in/bhuvan/wcs?service=WCS&version=1.0.0&request=DescribeCoverage&coverage=flood:pb_2025_04_09_06) using `GetCoverage`, `coverage=flood:<filename-without-extension>`, `crs=EPSG:4326`, `bbox=74.47,31.46,75.62,32.23`, `format=GeoTIFF`, and the source raster width and height. Satellite inundation data courtesy of the National Remote Sensing Centre, ISRO, Government of India.

## Validation-selected thresholds and image preprocessing

The threshold study uses 89 validation chips for selection and 90 separate 224 × 224 test chips for evaluation. U-Net selected 0.50. Prithvi selected 0.65, increasing held-out flood IoU from 75.52% to 76.65% and reducing false-positive pixels from 98,671 to 64,719. Recall decreased from 89.38% to 85.88%. The recorded threshold is applied automatically to the exact bundled checkpoint, checked by SHA-256. An explicit `--threshold` overrides it.

The saved Prithvi checkpoint uses the legacy raw-DN band profile from training. The inference CLI now checks band names, preserves the scene grid, assigns -1 to missing pixels, accepts a same-grid `--valid_mask`, and blends overlapping predictions. The corrected reflectance training path uses B02/B03/B04/B8A/B11/B12, divides training DN by 10,000 and ignores missing input pixels. It keeps its checkpoints in a separate folder and records the profile for inference. That training path has no new accuracy score.

From the capstone root, reproduce the threshold study or start reflectance training on a CUDA-capable machine:

```powershell
python Testing_code_of_unet_prithvi/calibrate_flood_thresholds.py --model prithvi
python Testing_code_of_unet_prithvi/calibrate_flood_thresholds.py --model unet
python code/scripts/train_prithvi.py --config code/configs/prithvi_sen2_flood.yaml --reflectance --device cuda
```

## Dashboard pages and API

- [Situation](http://127.0.0.1:8002/command/) shows the map, priority zones, and road access.
- [Model comparison](http://127.0.0.1:8002/command/comparison/) compares residents exposed with the selected relief bulletin and shows residents near satellite-mapped water.
- [Model accuracy](http://127.0.0.1:8002/command/accuracy/) explains labeled test performance and the local satellite-map check.
- [Reference sources](http://127.0.0.1:8002/command/references/) lists dated reports and satellite maps.

The report pages accept a `district` query parameter with the numeric district ID. The comparison page also accepts `date` and `distance` values. Read-only JSON is available at `GET /api/model-comparison/<district_id>/` and `GET /api/model-accuracy/<district_id>/`. These responses omit map geometries. The existing command map endpoint supports `view=operations` for a map-only payload that excludes the report tables.
