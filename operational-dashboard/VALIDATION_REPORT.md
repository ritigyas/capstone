# Precision Relief validation report

## 1. Labeled benchmark

| Model and threshold | Flood IoU | Precision | Recall | F1 | False-positive pixels |
|---|---:|---:|---:|---:|---:|
| U-Net, before and after 0.50 | 67.62% | 83.43% | 78.12% | 80.69% | 83,420 |
| Prithvi, baseline 0.50 | 75.52% | 82.96% | 89.38% | 86.05% | 98,671 |
| Prithvi, validation selected 0.65 | 76.65% | 87.70% | 85.88% | 86.78% | 64,719 |

The re-run threshold sweep used 89 validation chips. A fresh 90-chip test run reproduced the complete recorded confusion matrices for both thresholds and both checkpoints. Validation Brier score and 20-bin ECE were 0.0702 and 0.1600 for U-Net, and 0.0297 and 0.0394 for Prithvi. Threshold tuning changes the decision boundary. These diagnostics describe the existing probabilities. Validated calibration of Punjab probabilities remains open. Tests of the benchmark split found zero duplicate IDs and zero overlapping bounding boxes for matched 224 px crops. The audit does not establish independence at source scene or event level, and does not test overlap from random training crops of other dimensions.

[Validation threshold and PR curves](outputs/research/benchmark-v2/validation_thresholds.png) · [Split footprint audit](outputs/research/benchmark-v2/split_footprint_audit.json)

## 2. External Punjab reference-water agreement

Results on the full district, on a common 30 m grid, against the 4 September 06:00 IST NRSC footprint. Entries show reference-water recovery and positive-footprint IoU. There is no denominator for confirmed dry coverage, so TP/TN/FP/FN, fully supervised IoU, and overall accuracy are unavailable for this comparison.

| Method | Amritsar recovery / IoU | Gurdaspur recovery / IoU |
|---|---:|---:|
| U-Net historical mask | 8.16% / 3.97% | 14.33% / 4.49% |
| Prithvi historical mask | 85.88% / 3.55% | 19.30% / 6.66% |
| Union | 88.31% / 3.51% | 28.82% / 5.68% |
| Intersection | 5.74% / 5.02% | 4.80% / 4.75% |
| Earlier NRSC only | 46.93% / 38.57% | 56.89% / 41.34% |
| Earlier NRSC + nearby model water | 62.75% / 39.72% | 61.23% / 40.54% |

The earlier-map variants use only observations before the check timestamp. The 90 m neighborhood is three analysis pixels, fixed across districts. The acquisition dates of the historical ML masks are unknown. Fusion with those masks is a retrospective ablation and cannot certify temporal independence. The earlier-NRSC-only candidate supports a check with a strict date cut. The release also records rolling checks for all available later dates. It compares raw union and intersection and preserves unfavorable results. Probability-weighted/quality-aware benchmarking requires aligned, independently dated probabilities from both sensors.

The new calculation includes the whole administrative boundary. On the new 30 m grid, the legacy raw raster bounds cover 95.62% of Amritsar and 54.99% of Gurdaspur. Gurdaspur has 64.25 km² of NRSC reference positives, and only 39.12 km² falls inside the old raw raster bounds. A change in agreement from the old dashboard is therefore a change in evaluation support as well as resampling. The large Amritsar discrepancy survives alignment.

## 3. Area and population scenarios

| District and method | Dashboard baseline area / residents | New grid area / residents |
|---|---:|---:|
| Amritsar U-Net | 87.741 km² / 79,257 | 87.342 km² / 79,806 |
| Amritsar Prithvi | 1,861.772 km² / 1,989,471 | 1,846.143 km² / 1,989,097 |
| Gurdaspur U-Net | 151.486 km² / 74,951 | 149.999 km² / 74,765 |
| Gurdaspur Prithvi | 135.425 km² / 75,129 | 134.299 km² / 75,090 |

| District | District modeled residents | Direct NRSC | Within 100 m | Within 250 m | Within 500 m | Within 1,000 m | Reported affected |
|---|---:|---:|---:|---:|---:|---:|---:|
| Amritsar | 2,944,447 | 6,882 | 29,043 | 68,557 | 113,379 | 169,284 | 136,105 |
| Gurdaspur | 1,827,553 | 3,049 | 16,759 | 54,140 | 114,644 | 191,484 | 145,000 |

The district total bounds each scenario. Population fractions are assigned once per common cell combination. Near-water estimates indicate possible disruption. No buffer was tuned to a bulletin. The cumulative footprint is 99.78 km² in Amritsar and 91.59 km² in Gurdaspur. The maximum single-date extents are 76.67 and 64.25 km². Positives appearing on at least two dates total 63.34 and 45.61 km². This establishes repetition, while continuity and recession require valid negative-area observations.

## 4. Depth and logistics

On the new grid Amritsar Prithvi has 1,098,755 zero-depth proxy pixels, including 1,098,167 clipped negative WSE differences. This directly explains nearly all of those zero values in the corrected run. Its 95th-percentile distance to a dry shoreline seed is about 779 m. Amritsar U-Net is about 3.03 km at this percentile. The shoreline distance is an uncertainty diagnostic. Without measured depths, neither run yields a depth accuracy score, and legacy zero-as-dry remains an explicit assumption for these depth proxies.

In the synthetic five-cluster dispatch, flood-pruned routes traveled 26.4 km in 3,168 s versus 22.0 km in 2,640 s without simulated pruning. Each planner served 756 of 6,548 kg and one of five clusters. The shortest-time objective matched the priority objective in this small test. These figures describe the demonstration network. [Dispatch comparison](outputs/research/punjab-v2-validated/dispatch_comparison.json)

## 5. Limitations and research next steps

Retain earlier NRSC alone as the temporally defensible baseline. Its performance in Gurdaspur is higher than the assisted candidate. Treat the Amritsar assisted result as a candidate for a future date-controlled evaluation. Recover the original Sentinel exports or document new scene IDs, acquisition dates, orbit and coverage. Use a labeled reference with an explicit observed-dry class and test across independent districts or dates. Add field or gauge-linked depth and road observations before interpreting route and water planning scenarios as operational. No model architecture or training corpus was changed in these experiments.

[Experiment results CSV](outputs/research/punjab-v3/EXPERIMENT_RESULTS.csv) · [Amritsar maps](outputs/research/punjab-v3/ASR2025/nrsc_comparison.png) · [Gurdaspur maps](outputs/research/punjab-v3/GSP2025/nrsc_comparison.png)
