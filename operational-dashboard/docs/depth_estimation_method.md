# District flood depth estimation

This implements the continuous depth method specified in the Precision Relief report. It derives depth from the saved U-Net or Prithvi flood segmentation mask and terrain; it does not generate random depth values or claim a hydrodynamic simulation.

## Method

For each predicted flooded pixel (p), estimate a local water surface elevation (WSE) from the elevation of the nearest dry pixel immediately outside the predicted wet boundary. SciPy's Euclidean distance transform transfers that boundary elevation into the wet region. Then calculate:

\[
D(p)=\max(0,\operatorname{WSE}(p)-Z(p))
\]

where (Z(p)) is the DEM elevation. The implementation uses the report's severity thresholds:

| Raster code | Depth |
|---|---:|
| 0 | Dry / non-flood |
| 1 | Low, < 0.3 m |
| 2 | Moderate, 0.3–<1.0 m |
| 3 | High, 1.0–2.0 m |
| 4 | Critical, >2.0 m |
| 255 | NoData |

Depth is produced on a 30 m projected grid in EPSG:32644. Model masks are reprojected to that grid using nearest-neighbor sampling. Elevation is from Copernicus DEM GLO-30 (DSM) tiles for 74–76°E and 31–33°N, mosaicked and bilinearly reprojected. The district polygon masks all calculations and is sourced from the India Administrative Boundaries 2024 district layer ([service](https://livingatlas.esri.in/server/rest/services/IAB2024/India_Administrative_Boundaries_2024/MapServer/2)). Local boundary features are in `data/dem/punjab_districts.geojson`.

## Run

The four checked-in case-study outputs were generated from the existing Punjab model prediction rasters. To reproduce one:

```powershell
python manage.py estimate_flood_depth `
  --mask "C:\Users\ritig\Desktop\capstone\punjab_results\01_Raw_Prediction_GeoTIFF\Amritsar_UNet_S1_prediction.tif" `
  --dem data\dem\copernicus_glo30_utm44n_30m.tif `
  --boundary data\dem\punjab_districts.geojson `
  --district-name Amritsar `
  --output outputs\depth_estimates\Amritsar_UNet_FwDET_depth.tif `
  --assume-zero-is-dry
```

The explicit `--assume-zero-is-dry` flag is required because the bundled predictions use zero for both dry class and NoData. The prediction files do not include separate valid-observation masks. When a separate binary observation mask is available, pass `--valid-mask path/to/valid_mask.tif` instead; it must use 1 for observed pixels. The output JSON records which validity path was used. Outputs are a depth GeoTIFF in metres, a severity GeoTIFF, and a JSON summary.

To pass raster depth into the dispatch priority model, create/ingest the matching flood event and its clusters, then sample the depth raster at the cluster centroids:

```powershell
python manage.py sample_depth_to_clusters --event-id 12 --depth-raster outputs\depth_estimates\Amritsar_UNet_FwDET_depth.tif
```

Only clusters with valid raster samples receive a `flood_depth_m`; unobserved/out-of-raster locations remain unset. The next dispatch cycle normalizes measured depth values with the other cluster-priority inputs.

## Test results

These are model-mask-conditioned estimates for the stored scenes, clipped to the district boundaries. Area and depth summaries inherit the all-zero-is-dry assumption and are not validated flood-area or operational depth observations.

| District | Segmentation model | Mask-positive area (km²)* | Median depth (m) | Mean depth (m) | 95th percentile (m) | Maximum (m) |
|---|---|---:|---:|---:|---:|---:|
| Amritsar | U-Net / Sentinel-1 | 87.741 | 0.119 | 0.621 | 2.724 | 15.658 |
| Amritsar | Prithvi / Sentinel-2 | 1,861.772 | 0.000 | 0.284 | 1.321 | 15.627 |
| Gurdaspur | U-Net / Sentinel-1 | 151.486 | 0.091 | 0.472 | 1.982 | 8.729 |
| Gurdaspur | Prithvi / Sentinel-2 | 135.425 | 0.000 | 0.250 | 1.204 | 8.212 |

\*Mask-positive area is the number of model pixels classified as flood inside the district polygon times the 30 m grid cell area. Because dry and NoData share value zero, treat this as a provisional raster statistic, not observed coverage.

The extreme maxima and the large Amritsar Prithvi mask area are reasons for additional review. The EDT WSE estimate does not enforce channel connectivity, a water-level gauge, hydraulic continuity, or local flood plausibility. Copernicus GLO-30 is a surface model and can include vegetation/buildings. The results are suitable for method demonstration and GIS inspection; they are not calibrated life-safety measurements. The project should regenerate the source masks with a separate valid-data raster and validate them against a time-matched flood reference before relying on district statistics.

## Output files

- `outputs/depth_estimates/Amritsar_UNet_FwDET_depth.tif`
- `outputs/depth_estimates/Amritsar_UNet_FwDET_depth_severity.tif`
- `outputs/depth_estimates/Amritsar_Prithvi_FwDET_depth.tif`
- `outputs/depth_estimates/Amritsar_Prithvi_FwDET_depth_severity.tif`
- `outputs/depth_estimates/Gurdaspur_UNet_FwDET_depth.tif`
- `outputs/depth_estimates/Gurdaspur_UNet_FwDET_depth_severity.tif`
- `outputs/depth_estimates/Gurdaspur_Prithvi_FwDET_depth.tif`
- `outputs/depth_estimates/Gurdaspur_Prithvi_FwDET_depth_severity.tif`

Each depth GeoTIFF has a corresponding `.json` file with the equation, source paths, assumption, pixel size, severity counts, and summary statistics.
