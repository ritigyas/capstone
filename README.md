# 📊 Flood Detection with Prithvi‑style 7‑Channel Stack

---

## Overview

### Deploy the Objective 1 dashboard

The Vercel project root is `dashboard/`. It contains the static dashboard and the precomputed Punjab flood images. The Python training and inference code, model checkpoints, and research outputs are used locally.

From PowerShell:

```powershell
Set-Location 'C:\Users\ritig\Desktop\capstone\dashboard'
npx.cmd --yes vercel@latest login
npx.cmd --yes vercel@latest link
npx.cmd --yes vercel@latest deploy --prod
```

In Windows Command Prompt, replace the first line with:

```bat
cd /d "C:\Users\ritig\Desktop\capstone\dashboard"
```

Let `vercel login` finish before running `link`. The first `npx` run may take time to download the CLI.

Link a Vercel project dedicated to Objective 1. If importing the Capstone repository through the Vercel dashboard, use `dashboard` as the Root Directory and **Other** as the Framework Preset. The root URL shows the dashboard. Switch between Amritsar and Gurdaspur to verify both sets of images load.

This repository contains a lightweight workflow for **testing flood‑detection models** on the **Amritsar** and **Gurdaspur** districts of Punjab (June 2025 flood).  The core idea is to build a **7‑channel image** that combines:

For interpretation of the saved U-Net/Sentinel-1 and Prithvi/Sentinel-2 Punjab prediction masks, see the [Amritsar and Gurdaspur evaluation guide](punjab_results/README_evaluation.md). It documents the available result images, mask agreement, and the additional reference data needed for validated accuracy metrics.

| Channel | Source | Description |
|---------|--------|-------------|
| **VV**  | Sentinel‑1 SAR | Co‑polarised backscatter – sensitive to water surface roughness |
| **VH**  | Sentinel‑1 SAR | Cross‑polarised backscatter – helps reduce speckle and vegetation clutter |
| **B3**  | Sentinel‑2 (Green) | Visible green band – useful for vegetation index calculations |
| **B4**  | Sentinel‑2 (Red)   | Visible red band – classic for NDVI & water‑masking |
| **B8**  | Sentinel‑2 (NIR)   | Near‑infrared – strong response over water and vegetation |
| **B11** | Sentinel‑2 (SWIR)  | Short‑wave infrared – highlights moist soils and flood‑water boundaries |
| **DEM** | SRTM 30 m | Elevation – provides terrain context for flood propagation |

The stacked image (`prithvi_test_stack`) is exported as a **GeoTIFF** and can be fed directly to any deep‑learning model that expects a multi‑spectral tensor (e.g., a CNN, transformer‑based model such as the Prithvi architecture).

---

## Data Sources & Acquisition
| Dataset | Earth Engine Collection ID | Typical Scale | Remarks |
|---------|---------------------------|--------------|--------|
| Sentinel‑1 GRD | `COPERNICUS/S1_GRD` | 30 m | Filtered for `VV` & `VH` polarisation, IW mode |
| Sentinel‑2 SR Harmonized | `COPERNICUS/S2_SR_HARMONIZED` | 10 m (resampled to 30 m) | Cloud‑cover < 30 % filter |
| SRTM DEM | `USGS/SRTMGL1_003` | 30 m | Clip to the region of interest |

The **region of interest (ROI)** is defined with a simple rectangle covering both districts:
```python
punjab_roi = ee.Geometry.Rectangle([74.80, 31.50, 75.60, 32.30])
```
The flood‑period dates used for the example are **2025‑08‑26** to **2025‑09‑10** (the model can be reused for any date range).

---

## Pre‑processing Steps (handled in `testing_punjab.py`)
1. **Initialize Earth Engine** (`ee.Initialize()`).
2. **Query** each collection within the ROI and date range.
3. **Apply simple filters** (polarisation, cloud‑percentage, instrument mode).
4. **Median‑reduce** the collections to obtain a single cloud‑free image per sensor.
5. **Select the relevant bands** and **clip** everything to the ROI.
6. **Stack** the 7 bands with `ee.Image.cat()`.
7. **Export** the stacked image to Google Drive using `ee.batch.Export.image.toDrive`.

---

## Running the Export Script
```powershell
python testing_punjab.py
```
After the script prints *“Export task started…”*, open the **Tasks** tab in the Earth Engine Code Editor (or watch the console) to monitor progress.  The output file will appear in the **`EarthEngineExports`** folder of your Google Drive.

---

## Inspecting the Exported GeoTIFF
A helper script **`open_tifs.py`** (created in this repo) lets you quickly view metadata and optionally plot a single band.

```powershell
# Install dependencies (once)
pip install rasterio matplotlib

# Example usage – print metadata only
python open_tifs.py path/to/prithvi_test_stack.tif

# Example usage – visualise band 1 (VV) in a window
python open_tifs.py path/to/prithvi_test_stack.tif --band 1 --show
```
The script prints CRS, bounds, resolution, dimensions, and band count, then uses `matplotlib` for quick visual checks.

---

## Model Input Requirements
| Requirement | Detail |
|-------------|--------|
| **File type** | GeoTIFF (or Cloud‑Optimized GeoTIFF) with 7 bands in the order: `VV`, `VH`, `B3`, `B4`, `B8`, `B11`, `DEM` |
| **Spatial resolution** | 30 m (all bands are resampled to the same resolution) |
| **Projection** | EPSG:32644 (UTM zone 44N) – matches the ROI definition; other EPSG can be used but the model expects consistent pixel grids |
| **Pixel value scaling** | Sentinel‑1 backscatter is already in linear units; Sentinel‑2 bands are in **reflectance × 10 000** (standard EE scaling).  Normalise to `[0, 1]` in your model preprocessing pipeline. |
| **Batch size** | Depends on GPU memory; a typical patch size is `256 × 256` pixels (7 × 256 × 256 tensor). |

---

## Quick‑Start Checklist
1. **Install Python dependencies**:
   ```powershell
   pip install earthengine-api rasterio matplotlib
   ```
2. **Authenticate Earth Engine** (first time only):
   ```powershell
   earthengine authenticate
   ```
3. **Run the export**: `python testing_punjab.py`.
4. **Download the `.tif`** from Google Drive to `c:\Users\ritig\Desktop\capstone\`.
5. **Inspect** with `open_tifs.py`.
6. **Feed the TIFF** to your flood‑detection model (e.g., load with `rasterio.read()` → normalize → torch tensor).

---

## License & Credits
- **Google Earth Engine** – public data collections are licensed under their respective terms.
- **Sentinel‑1 & Sentinel‑2** – ESA Copernicus program.
- **SRTM DEM** – USGS.
- This repo is provided **as‑is** for academic and research use.

---

*Happy modelling!*
