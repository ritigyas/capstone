# Precision Relief technical audit

## Pipeline and baseline

The capstone repository trains a five-level U-Net on two Sentinel-1 channels and fine-tunes a Prithvi-EO-1.0 100M encoder with a UPerNet-style head on six Sentinel-2-derived channels. PyTorch runs segmentation and sliding-window inference. GeoTIFF masks flow into the Django project's Rasterio/SciPy depth and exposure processes, SQLite cluster/event records, an OSM/NetworkX road model, OR-Tools dispatch optimization, and Leaflet. The Punjab dashboard's persisted road scenarios use a separate historical OSM extract. The database has neither operational fleet records nor the dispatch graph for the two Punjab case districts. The synthetic DEMO01 has three vehicles and 112 road edges.

The four historical model masks still exist. Each district's two raw masks have exactly the same EPSG:32644 grid, with 10 m pixels. Amritsar is 8,211 × 8,039 (rows × columns), with origin (-123310, 3570370). Gurdaspur is 9,816 × 7,572, with origin (-67810, 3639550). Both depth pairs use matching 30 m grids in the same CRS. The DEM origin (-169050, 3673140) is on the existing 30 m lattice. Neither a consistent tile-level shift nor a relative grid-origin mismatch between the two models was observed. This verifies spatial metadata equivalence. The imagery needed to inspect pixel content, polarity, striping or stitching at inference time is absent.

Baseline confirmed from the dashboard database and model artifacts:

| District | U-Net area / exposure | Prithvi area / exposure | 30 m model agreement IoU |
|---|---:|---:|---:|
| Amritsar | 87.741 km² / 79,257 | 1,861.772 km² / 1,989,471 | 0.81% |
| Gurdaspur | 151.486 km² / 74,951 | 135.425 km² / 75,129 | 1.37% |

The current validation-selected checkpoint benchmark uses 252 official training IDs, 89 validation IDs and 90 test IDs. No chip ID occurs in two split lists. At the selected thresholds U-Net flood IoU is 67.62% and Prithvi flood IoU is 76.65%. The threshold reports preserve the 0.50 baseline for both models. This proves separation by ID. Shared regional events and overlapping scene footprints require a spatial audit.

## Findings in priority order

| Priority | Evidence and affected code | Finding |
|---|---|---|
| Critical | Historical mask tags store only AREA_OR_POINT and NoData=0. Database acquisition fields are null. | Historical validity, acquisition date, applied checkpoint, preprocessing and decision threshold cannot be recovered from the supplied artifacts. Share-of-reference-water is interpretable as footprint agreement only. |
| High | Legacy Prithvi training uses the zero-based indices [1,2,3,8,10,11] on 13-band Sen1Floods11 optical chips and reads integer DN before normalization. Real chip descriptions verify B10 and B11 are the last two trained channels. | Replacing B10 with B12 or applying a reflectance divisor to this checkpoint changes its learned input distribution. The separate reflectance training path requires its own weights. No evidence ties the missing historical Punjab imagery to a specific input mistake. |
| High | Old depth service warped categories directly into uint8, used an all-observed destination unless a separate mask was supplied, and treated every valid value other than 1 as a dry seed. | Modern signed NoData and boundaries beyond source coverage can become dry shoreline. This can fabricate depths. The source footprint and validity must survive warped alignment. |
| High | Snapshot creation called `captured_at.isoformat()` on null dates in `dispatch/services/pipeline.py`. | The historical event was unsafely dereferenced during dispatch planning. |
| High | Vehicle edge weighting multiplied time by the same road speed used to derive it, and distance came from a separately optimized shortest-length path. | Road classes did not affect the modeled route selection as documented. A time-based route could be reported with distance from a different path. |
| High | The legacy solver rounded both fractional demand and fractional capacity to integer kilograms. | Rounding can admit loads larger than the rated capacity. |
| Medium | NRSC WCS layers contain 1 for mapped inundation and 0 for NoData, with no independent dry-area validity. | A full confusion matrix requires supplied dry labels and comparable observation coverage. |
| Medium | The FwDET proxy clips negative WSE-minus-terrain values to zero and uses local surface elevations from a DSM. | Zero depth is permitted inside mask-positive water. This does not establish dry terrain, and depths remain unvalidated. |
| Medium | Saved OSM extract is dated 23 November 2026. No closure list, bridge elevations, inventory confirmations or 2025 Punjab fleet records are attached. | Historical access and logistics are scenarios. Their feasibility cannot be verified for field operations. |

Additional unresolved hypotheses include optical cloud or shadow effects, incorrect units in an earlier export, SAR viewing-angle/coverage differences and domain shift. The current repository evidence cannot rank these as causes of the legacy Amritsar anomaly. The starting Django suite passed 14 tests.

## Coverage measurement added during reproduction

Projected district geometry intersected with the old depth-raster bounds gives 95.65% for Amritsar and 55.02% for Gurdaspur. On the new Gurdaspur grid the reserved NRSC map contains 64.25 km² of positives. About 39.17 km² lies within the legacy bounds. The ~25 km² outside is a confirmed extent limitation. Rasterizing the original raw-mask extent on the new grid gives 54.99% district coverage and 39.12 km² of the reference water inside it. This does not identify actual clear or valid sensor coverage within the old raster. The common grid does not recover water outside the source bounds.

The archived failed development runs show a legacy unsigned raster with an out-of-range GDAL sentinel and a missing area variable in the coverage audit. Both were corrected and the final release was rerun in a fresh directory. The historical published artifacts are separate from these staging runs.
