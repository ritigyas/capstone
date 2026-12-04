# Integrated Flood Assessment handoff

## What changed

- The five operational pages use the same released district products. The district selector travels with each navigation link. Missing assessment data produces an unavailable state.
- The overview combines dynamic district KPIs, Leaflet layers, a searchable priority list, and links into relief routing. The default basemap uses bundled district road geometry. An online street basemap is optional.
- Population & Risk exposes the existing distance bands with a selectable threshold, the official bulletin comparison, terrain-derived severity, and settlement exposure and access.
- Relief Planning accepts assistance coverage, planning days, consumption, truck capacity, fleet size and depot stock. Water, other supplies, and allocations use the same deduplicated planning population. Official district totals are distributed with modeled proximity weights.
- Route Optimization compares the same endpoints and objective before and after flood screening. The stock-constrained fleet plan uses the released screened road matrix and identifies unassigned supplies.
- Validation & Sources documents the data lineage, chronological reference checks, spatial comparison and modeled limitations. The technical appendix links to the existing model accuracy, raw comparisons and research pages. The public dashboard no longer offers model, demo, union, intersection, or sensor-weighting selectors.

## Release verification

| District | Reconstructed inundation | Exposure inside or within 500 m | Bulletin affected | Relief zones | Potentially isolated zones |
| --- | ---: | ---: | ---: | ---: | ---: |
| Amritsar | 99.8 km² | 113,379 | 136,105 | 121 | 64 |
| Gurdaspur | 91.6 km² | 114,643 | 145,000 | 166 | 11 |

Amritsar's default water scenario serves 34,026 people at 15 L per person per day, yielding 510,390 L per day. The installed Gurdaspur assessment reports 114,643, while the older research summary reports 114,644. The dashboard displays the installed operational product.

For Amritsar, the retrospective comparison shows 15.82 percentage points higher recall, 1.15 points higher IoU, and approximately 16.41 points lower reference-map precision. Gurdaspur recall rises while its IoU falls. These are reference-positive comparisons. The alternative quality-screened trials stay in the technical appendix. No archived model water is included in the installed operational footprint.

For an example time-optimized approach, the Amritsar zone 15 route from the Deputy Commissioner Office is 2.31 km shorter after screening and takes 11 more modeled minutes. Choosing distance as the objective keeps the optimal distance unchanged for that pair. The team can demonstrate the different objectives using identical endpoints.

## Files

**Added**

- `dispatch/integrated_views.py`
- `dispatch/services/integrated_assessment.py`
- `dispatch/static/dispatch/integrated.css`
- `dispatch/static/dispatch/integrated_map.js`
- `dispatch/tests/test_integrated_dashboard.py`
- `templates/dispatch/integrated.html`
- `templates/dispatch/integrated_flood.html`
- `templates/dispatch/integrated_population.html`
- `templates/dispatch/integrated_relief.html`
- `templates/dispatch/integrated_routes.html`
- `templates/dispatch/integrated_validation.html`
- `templates/dispatch/agreement_table.html`
- `docs/INTEGRATED_DASHBOARD_HANDOFF.md`
- `tmp/check_integrated_browser.mjs` (local browser smoke test)

**Modified**

- `precision_relief/urls.py`
- `dispatch/assessment_views.py`
- `dispatch/operations_views.py`
- `dispatch/research_pages.py`
- `dispatch/views.py`
- `dispatch/management/commands/build_reference_assessment.py`
- `dispatch/services/assessment.py`
- `dispatch/services/operational_products.py`
- `dispatch/services/relief_planning.py`
- `dispatch/tests/test_objectives.py`
- `dispatch/tests/test_report_pages.py`
- `templates/dispatch/report_nav.html`
- `README.md`
- `ASSESSMENT_RELEASE.md`

**Removed from the frontend**

- `templates/dispatch/command_dashboard.html`
- `templates/dispatch/operations.html`
- `dispatch/static/dispatch/command_dashboard.js`
- `dispatch/static/dispatch/optimization_map.js`

Model code, checkpoints, training and validation records, input rasters, assessment products, and demo datasets remain available. Historical command-map data can be requested explicitly by model or by `view=research`. Punjab resource-gap requests now default to the planning result and its commodity names. The legacy inventory report remains available with `view=research`.

## Run locally

```powershell
cd D:\precision_relief-2
.venv\Scripts\python.exe manage.py migrate
.venv\Scripts\python.exe manage.py check
.venv\Scripts\python.exe manage.py runserver 127.0.0.1:8190
```

Open `http://127.0.0.1:8190/command/`. Use the supplied Punjab assessment release and database. The first full route comparison in a district loads that district's road graph. If the road extract is excluded from a hosted bundle, only the released office-based travel-time approach is available. Field verification is required for terrain-derived depth, road passability, travel speeds and modeled fleet assumptions. Settlement locations are approximated by points in the installed release.

## Five-minute demonstration

| Time | Demonstrate |
| --- | --- |
| 0:00–1:00 | Open Amritsar in Flood Intelligence. Review the five KPIs, toggle flood severity and road disruptions, and filter to critical zones. |
| 1:00–2:00 | Open Population & Risk. Compare the 500 m estimate with the official count, change the distance band, and expand the settlement table. |
| 2:00–3:00 | Open Relief Planning. Show 34,026 beneficiaries and 510,390 L per day, then change coverage or stock and compare the allocations. |
| 3:00–4:00 | Calculate the zone 15 route from the Deputy Commissioner Office, compare the two objectives, then open the fleet dispatch plan. |
| 4:00–5:00 | Switch to Gurdaspur. Open Validation & Sources and contrast the historical footprint with the retrospective comparison. Point out the limits and the retained model benchmark in the appendix. |

