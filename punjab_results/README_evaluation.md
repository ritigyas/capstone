# Punjab flood-mask evaluation: Amritsar and Gurdaspur

This guide explains how to inspect and evaluate the saved flood predictions for the 2025 Punjab case study. The predictions are external inference outputs; they are not part of the labeled Sen1Floods11 held-out test set.

## Models and outputs

Two separately trained model paths are available:

| Model output | Model and sensor | Prediction mask |
|---|---|---|
| U-Net | U-Net segmentation model, Sentinel-1 VV/VH SAR | `01_Raw_Prediction_GeoTIFF/<district>_UNet_S1_prediction.tif` |
| Prithvi | Prithvi encoder with a UPerNet-style head, six selected Sentinel-2 bands | `01_Raw_Prediction_GeoTIFF/<district>_Prithvi_S2_prediction.tif` |

The two models receive different sensor inputs and were trained with different configurations. Their predictions are useful to compare as two operational pipelines, but this comparison does not isolate architecture alone.

Each PNG below shows the input visualization, the model's predicted binary flood mask, and a flood overlay. The red/dark mask color is a display choice; inspect the raster values and legend before using the output in GIS or analysis.

### Amritsar

**U-Net with Sentinel-1**

![Amritsar U-Net Sentinel-1 input, prediction, and overlay](03_PNG_Visualizations/Amritsar_UNet_S1_Result.png)

**Prithvi with Sentinel-2**

![Amritsar Prithvi Sentinel-2 input, prediction, and overlay](03_PNG_Visualizations/Amritsar_Prithvi_S2_Result.png)

### Gurdaspur

**U-Net with Sentinel-1**

![Gurdaspur U-Net Sentinel-1 input, prediction, and overlay](03_PNG_Visualizations/Gurdaspur_UNet_S1_Result.png)

**Prithvi with Sentinel-2**

![Gurdaspur Prithvi Sentinel-2 input, prediction, and overlay](03_PNG_Visualizations/Gurdaspur_Prithvi_S2_Result.png)

### Cross-model spatial agreement

This generated panel places each model's mask on the shared stored grid and highlights overlap and disagreement. It is an inter-model comparison, not an accuracy plot.

![Amritsar and Gurdaspur model masks and spatial agreement](../outputs/publication_results/punjab_prediction_agreement.png)

The recorded mask-to-mask IoU is 0.0327 (3.27%) for Amritsar and 0.0211 (2.11%) for Gurdaspur. This shows that the two model outputs differ substantially on these grids. It cannot determine which model is correct because neither output is a reference label.

## How to evaluate the images correctly

### 1. Confirm that the rasters are aligned

Before computing overlap, check that the U-Net mask, Prithvi mask, source imagery, and any reference label use the same coordinate reference system, dimensions, pixel transform, resolution, and extent. The two saved model masks for each district are on the same stored grid. Do not compare masks from different grids without first resampling them to a documented common grid; use nearest-neighbor resampling for categorical masks.

The prediction masks are 10 m rasters in EPSG:32644. Their geotransforms and dimensions are recorded in the GeoTIFF metadata. The source imagery used to create the existing PNGs is not bundled in this result folder, so the PNG panels are useful for visual review but are not a substitute for checking the source raster metadata.

### 2. Separate valid coverage from dry land

A valid-data mask must distinguish observed pixels from unobserved or out-of-scene pixels. The current prediction GeoTIFFs use nodata value `0`, while `0` is also the non-flood class. This encoding makes those two conditions indistinguishable in the prediction raster alone. Therefore:

- Do not interpret all-grid class proportions as flood area over valid coverage.
- Do not use the stored masks alone to recover Sentinel-2 valid-footprint percentages.
- Do not treat black/border regions in the image panels as reliable dry-land decisions until the valid-data mask is checked.
- Recover or regenerate a separate valid-data raster from the input imagery and preserve it alongside the prediction mask before calculating area or accuracy.

The older `test_results.txt` lists Prithvi percentages on a “valid Sentinel-2 footprint” basis. That footprint cannot be verified from these prediction masks because of the nodata/class collision. Do not report those percentages as validated results without the original valid-data mask and calculation record.

### 3. Obtain an independent reference for accuracy

A quantitative accuracy evaluation requires a pixel-aligned reference flood/non-flood label for the same district, event date, and spatial support. The project includes an NRSC/ISRO PDF map for the 31 August 2025 event. It is useful to confirm the event and broad regional flood corridor and to guide qualitative plausibility review. It is not a georeferenced pixel label aligned to these model rasters, so it cannot support pixelwise confusion counts or IoU/F1 calculations.

If a suitable reference raster becomes available, document its source, acquisition date, flood definition, projection, resolution, and any manual interpretation process. Reproject and align it to the model grid, create a separate valid-pixel mask, and exclude invalid pixels from every metric. Use the same valid pixels for both model outputs.

### 4. Report class-sensitive metrics

For an independent aligned reference, build one confusion matrix per district and model and report raw pixel counts (TN, FP, FN, TP) together with:

- Flood intersection-over-union (IoU) and F1/Dice score.
- Flood precision and recall, so false alarms and missed floods are visible.
- Non-flood specificity and overall accuracy, with care because dry pixels may dominate.
- Number of evaluated pixels, valid coverage, reference flood area, and predicted flood area.
- Results separately for Amritsar and Gurdaspur; do not pool districts without also showing the separate values.

State the probability threshold used to create the binary masks. If the threshold is tuned, tune it on validation data only, then freeze it before evaluating the independent reference.

### 5. Use visual review as a diagnostic, not as accuracy

For each district, inspect the input, model mask, and overlay at the same scale. Check whether predicted regions follow plausible water/flood corridors, whether the mask contains scene-edge artifacts, and whether the two models disagree in particular locations. Record example locations for follow-up against a reference label or expert interpretation. Visual resemblance to rivers or to the NRSC map is a useful review cue, but it does not replace pixel-aligned validation.

## Reproduce the available analysis

From the capstone project root, rerun the audit figure and mask-agreement summary using the saved rasters and existing evaluation artifacts:

```powershell
python Testing_code_of_unet_prithvi/generate_publication_results.py
```

The script regenerates publication figures and writes the Punjab grid-agreement summary to:

- `outputs/publication_results/punjab_prediction_agreement.png`
- `outputs/publication_results/punjab_mask_agreement.csv`
- `outputs/publication_results/punjab_mask_agreement.json`

It does not train either model, create a reference label, or calculate accuracy against NRSC. The saved Punjab prediction masks are already available under `01_Raw_Prediction_GeoTIFF/`; view them in QGIS together with the corresponding overlay GeoTIFFs in `02_Viewable_Flood_Overlay_GeoTIFF/`.

## Current conclusion

The available Punjab files support external visual inspection and a same-grid comparison of U-Net and Prithvi masks. They do not support a validated accuracy claim or reliable flood-area percentage over valid imagery coverage. To complete that evaluation, add a separate valid-data mask and an independent, time-matched, pixel-aligned reference raster, then compute district-wise metrics on the common valid footprint.
