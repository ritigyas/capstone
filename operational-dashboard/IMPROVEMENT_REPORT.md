# Precision Relief improvements and reproduction

## Changes

- `dispatch/services/geospatial.py` centralizes the metre grid, affine-origin snapping, raster alignment, categorical class validation, area, and common-observation scoring. `build_punjab_research_release.py` and `data/punjab_research_config.json` run both districts on a new UTM 43N grid. The web project's original database and dashboard raster artifacts remain the baseline.
- The research release writes georeferenced original mask alignments, a per-date NRSC footprint, maximum single-date extent, cumulative and repeated positives, a recession layer encoded unknown, and agreement overlays. Positive-map and fully supervised scoring have distinct interfaces. `tools/validate_matched_scene.py` requires acquisition times and explicit dry-class assurance for supervised scoring.
- The capstone inference CLI checks trained band order, accepts explicit SAR units, applies the optional same-grid optical scene classification and validity masks, blends overlapping tiles, and exports a probability raster with separate NoData. Its sidecar records source metadata, band statistics, acquisition, model checkpoint fingerprint, counts, probability histogram, cloud/shadow fraction when supplied, and optional permanent-water overlap. The legacy checkpoint keeps its training input profile. `--reflectance` trains a separately tagged optical model on the correctly ordered reflectance bands. This report presents no new training result.
- The capstone calibration and split-audit scripts export validation-only sensitivity curves and inspect benchmark crop overlap. Historical checkpoints, calibration baselines, and unfavorable geographic results remain available. `tools/fuse_aligned_probabilities.py` supports future matching probability rasters and uses SAR where optical coverage is unavailable. The historical release can only score binary-mask and earlier-reference ablations.
- Population uses one area-weighted allocation to exclusive raster categories. Added a district total check and 100, 250, 500 and 1,000 m exposure scenarios. Depth now distinguishes observed dry land from NoData, preserves the original DEM grid, exports shoreline-seed distance, and records negative clipping. For the historical depth rerun, zero-as-dry is a labeled legacy assumption inside the source extent.
- Routing now calculates travel time and distance over the same road-class and vehicle-speed-limited path. Cargo is checked in grams with demand rounded up and capacity rounded down. Historical acquisition can remain unknown. The new read-only relief page separates modeled access, unknown closure status, and household-water sensitivity scenarios. It does not place orders or modify dispatch quantities. [Sphere WASH handbook](https://spherestandards.org/handbook/)
- Separate model comparison, benchmark accuracy, research validation, planning and reference interfaces use the processed results. Research anomaly flags are visible when mask-positive area or residential exposure exceeds half the district. They retain the actual estimates. The research release is selected by a versioned path. The checkpoint threshold is applied only to the verified checkpoint hash. Research and planning endpoints are read-only.

## Reproduce the offline release

Use the existing Python environment with Rasterio, SciPy, Django, NetworkX and OR-Tools from the Precision Relief project. Use the capstone Python environment for PyTorch and plotting. All paths below are examples for this workspace. Choose a fresh output directory for every release.

```powershell
# D:\precision_relief-2
.venv/Scripts/python.exe manage.py test
.venv/Scripts/python.exe manage.py build_punjab_research_release --raw-masks 'C:/Users/ritig/Desktop/capstone/punjab_results/01_Raw_Prediction_GeoTIFF' --output outputs/research/punjab-repeat
python tools/plot_research_diagnostics.py --release outputs/research/punjab-repeat --benchmark outputs/research/benchmark-v2
$env:PRECISION_RELIEF_RESEARCH_RELEASE=(Resolve-Path outputs/research/punjab-repeat).Path
.venv/Scripts/python.exe manage.py runserver 127.0.0.1:8002 --noreload
```

```powershell
# C:\Users\ritig\Desktop\capstone
python -m unittest discover -s Testing_code_of_unet_prithvi -p test_scene_inference.py
python Testing_code_of_unet_prithvi/audit_split_footprints.py --output D:/precision_relief-2/outputs/research/benchmark-repeat/split_footprint_audit.json
python Testing_code_of_unet_prithvi/calibrate_flood_thresholds.py --model unet --threads 4 --output D:/precision_relief-2/outputs/research/benchmark-repeat
python Testing_code_of_unet_prithvi/calibrate_flood_thresholds.py --model prithvi --threads 4 --output D:/precision_relief-2/outputs/research/benchmark-repeat
```

For routing, copy the SQLite file first so the demonstration dispatch never changes the original records.

```powershell
# In a separate PowerShell session under D:\precision_relief-2
Copy-Item db.sqlite3 outputs/research/punjab-repeat/demo_dispatch.sqlite3
$env:PRECISION_RELIEF_DB=(Resolve-Path outputs/research/punjab-repeat/demo_dispatch.sqlite3).Path
.venv/Scripts/python.exe manage.py run_dispatch_comparison --district-code DEMO01 --flood-event-id 1 --compare-objectives --output outputs/research/punjab-repeat/dispatch_comparison.json
```

## Missing Punjab imagery and exact next run

Recover the original georeferenced imagery and clear-sky/observed masks, or acquire documented new scene products. Include acquisition timestamp with UTC offset, sensor, district, product ID, processing version and phase in a JSON sidecar. For SAR retain VV then VH, use the original calibrated terrain-corrected products, and record dB or linear units. For the legacy Prithvi checkpoint the input must match the six trained channels and RAW DN profile. A reflectance-trained checkpoint uses B02/B03/B04/B8A/B11/B12, with a matching projected SCL raster and explicit optical scaling when required.

```powershell
python code/scripts/inference.py --model unet --checkpoint outputs/unet_logs/best_model.pth --input PATH_TO_S1.tif --valid_mask PATH_TO_OBSERVATIONS.tif --sar-units db --metadata PATH_TO_S1.json --output outputs/punjab-new/sar
python code/scripts/inference.py --model prithvi --checkpoint PATH_TO_VERIFIED_OPTICAL_CHECKPOINT.pth --input PATH_TO_S2.tif --scl PATH_TO_ALIGNED_SCL.tif --metadata PATH_TO_S2.json --output outputs/punjab-new/optical
```

Use the raw probability outputs and provenance for alignment and quality-aware fusion. Pass `--confirmed-dry` to `tools/validate_matched_scene.py` only when a separate reference actually labels observed dry pixels. Use a dated 0/1/-1 reference, the district DEM grid, and both confirmed ISO acquisition timestamps. The tool can also produce a positive-footprint comparison without the supervised flag.

Real-world performance remains limited by the absent imagery and weak coverage of the historical masks, incomplete dry-area reference coverage, and absent field observations. The original Punjab prediction masks were reprojected and audited. New neural-network inference was verified on available benchmark chips, not on reconstructed Punjab originals. No GPU training was launched. [Audit](AUDIT_REPORT.md) · [Validation](VALIDATION_REPORT.md) · [Data provenance](DATA_PROVENANCE.md)


## Inventory-aware dispatch check

Use `--require-inventory` with the dispatch comparison, or the JSON boolean `require_inventory` on the existing dispatch endpoint, to constrain food packets, medical kits, life jackets and water to the combined stock used by all vehicles from each depot. This mode uses a snapshot and leaves stock records untouched. The recorded demonstration cargo coefficients are historical scenario inputs. A vehicle-specific manifest and package weights are needed for operational use. Boat requests are listed separately from the loaded commodities. The strict inventory demo still assigned 756 kg. [Inventory-constrained demo results](outputs/research/punjab-v2-validated/dispatch_inventory_comparison.json)

## Verification outputs

[Re-executed benchmark reports](outputs/research/benchmark-v3) retain the independent test comparisons, and [example probability rasters](outputs/research/benchmark-v2/scene-probabilities) verify fresh inference from both existing checkpoints on available benchmark imagery. The [external validation example](outputs/research/external-validation-example/metrics.json) intentionally leaves supervised accuracy fields empty because the original scene time and confirmed dry coverage are absent.
