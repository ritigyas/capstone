

import os
import argparse
import subprocess
import urllib.request
from pathlib import Path


GCS_BUCKET = "gs://sen1floods11"


CATALOG = {
    "sen1": "v1.1/data/flood_events/HandLabeled/S1Hand",
    "sen2": "v1.1/data/flood_events/HandLabeled/S2Hand",
    "labels": "v1.1/data/flood_events/HandLabeled/LabelHand",
    "sen1_weak": "v1.1/data/flood_events/WeaklyLabeled/S1Weak",
    "sen2_weak": "v1.1/data/flood_events/WeaklyLabeled/S2Weak",
    "labels_weak": "v1.1/data/flood_events/WeaklyLabeled/S1OtsuLabelWeak",
}

# change this
SPLIT_URLS = {
    "flood_train_data.csv": (
        "https://raw.githubusercontent.com/cloudtostreet/Sen1Floods11/"
        "master/splits/flood_train_data.csv"
    ),
    "flood_valid_data.csv": (
        "https://raw.githubusercontent.com/cloudtostreet/Sen1Floods11/"
        "master/splits/flood_valid_data.csv"
    ),
    "flood_test_data.csv": (
        "https://raw.githubusercontent.com/cloudtostreet/Sen1Floods11/"
        "master/splits/flood_test_data.csv"
    ),
}


HF_DATASET = "ibm-nasa-geospatial/sen1floods11"



def run(cmd: str, check: bool = True) -> int:
    """Run a shell command and return exit code."""
    print(f"  $ {cmd}")
    result = subprocess.run(cmd, shell=True)
    if check and result.returncode != 0:
        raise RuntimeError(f"Command failed with exit code {result.returncode}: {cmd}")
    return result.returncode


def download_splits(splits_dir: Path) -> None:

    splits_dir.mkdir(parents=True, exist_ok=True)
    for fname, url in SPLIT_URLS.items():
        dst = splits_dir / fname
        if dst.exists():
            print(f"  [skip] {fname} already exists")
            continue
        print(f"  Downloading {fname}...")
        urllib.request.urlretrieve(url, dst)
        print(f"  {dst}")


def check_gsutil() -> bool:

    return subprocess.run("which gsutil", shell=True, capture_output=True).returncode == 0


def check_gcloud_auth() -> bool:

    result = subprocess.run(

        shell=True, capture_output=True, text=True
    )
    return "AccessDeniedException" not in result.stdout


def download_via_gsutil(gcs_path: str, local_dir: Path) -> None:

    local_dir.mkdir(parents=True, exist_ok=True)
    run(f"gsutil -m cp -r {gcs_path}/* {local_dir}/")


def download_via_huggingface(output_dir: Path, subset: str = "hand_labeled") -> None:
   
    print(" Downloading via HuggingFace datasets...")
    try:
        from datasets import load_dataset
        import shutil

        ds = load_dataset(HF_DATASET, split="train")
        print(f"  Loaded {len(ds)} training samples")

        # Save locally
        for split in ["train", "validation", "test"]:
            try:
                split_ds = load_dataset(HF_DATASET, split=split)
                split_dir = output_dir / "hf_cache" / split
                split_dir.mkdir(parents=True, exist_ok=True)
                split_ds.save_to_disk(str(split_dir))
                print(f"  ✓ Saved {split} split: {len(split_ds)} samples")
            except Exception as e:
                print(f"  [warn] Could not load split '{split}': {e}")

    except ImportError:
        print("  [error] `datasets` not installed. Run: pip install datasets")
        raise


def create_sample_data(output_dir: Path) -> None:
    
    import numpy as np
    print("\n🔧 Creating synthetic sample data for pipeline testing...")

    try:
        import rasterio
        from rasterio.transform import from_bounds
        from rasterio.crs import CRS
    except ImportError:
        print("  [error] rasterio not installed. Run: pip install rasterio")
        return

    rng = np.random.default_rng(42)
    sample_ids = ["India_900498", "Spain_7370579", "Ghana_11437"]
    size = 512
    transform = from_bounds(0, 0, 1, 1, size, size)
    crs = CRS.from_epsg(4326)

    for sid in sample_ids:
        # Sentinel-2 (13 bands)
        sen2_dir = output_dir / "sen2"
        sen2_dir.mkdir(parents=True, exist_ok=True)
        sen2_path = sen2_dir / f"{sid}_S2Hand.tif"
        if not sen2_path.exists():
            data = rng.uniform(0, 0.3, (13, size, size)).astype(np.float32)
            # Simulate water (low reflectance in SWIR)
            mask = rng.random((size, size)) > 0.85
            data[10][mask] = 0.01  # SWIR1 low for water
            data[11][mask] = 0.01  # SWIR2 low for water
            with rasterio.open(sen2_path, 'w', driver='GTiff',
                               height=size, width=size, count=13,
                               dtype='float32', crs=crs, transform=transform) as dst:
                dst.write(data)

        # Sentinel-1 (2 bands: VV, VH)
        sen1_dir = output_dir / "sen1"
        sen1_dir.mkdir(parents=True, exist_ok=True)
        sen1_path = sen1_dir / f"{sid}_S1Hand.tif"
        if not sen1_path.exists():
            data = rng.uniform(-25, -5, (2, size, size)).astype(np.float32)
            # Water has low backscatter
            mask = rng.random((size, size)) > 0.85
            data[0][mask] = rng.uniform(-35, -25, mask.sum())
            data[1][mask] = rng.uniform(-35, -25, mask.sum())
            with rasterio.open(sen1_path, 'w', driver='GTiff',
                               height=size, width=size, count=2,
                               dtype='float32', crs=crs, transform=transform) as dst:
                dst.write(data)

        # Labels
        label_dir = output_dir / "labels"
        label_dir.mkdir(parents=True, exist_ok=True)
        label_path = label_dir / f"{sid}_LabelHand.tif"
        if not label_path.exists():
            label = np.zeros((1, size, size), dtype=np.int16)
            mask = rng.random((size, size)) > 0.85
            label[0][mask] = 1
            # Add some cloud pixels
            cloud_mask = rng.random((size, size)) > 0.97
            label[0][cloud_mask] = -1
            with rasterio.open(label_path, 'w', driver='GTiff',
                               height=size, width=size, count=1,
                               dtype='int16', crs=crs, transform=transform) as dst:
                dst.write(label)

    # Create split CSVs
    splits_dir = output_dir / "splits"
    splits_dir.mkdir(parents=True, exist_ok=True)

    import pandas as pd
    train_ids = [sample_ids[0]]
    val_ids   = [sample_ids[1]]
    test_ids  = [sample_ids[2]]

    for split_name, ids in [("flood_train_data", train_ids),
                             ("flood_valid_data", val_ids),
                             ("flood_test_data", test_ids)]:
        csv_path = splits_dir / f"{split_name}.csv"
        if not csv_path.exists():
            pd.DataFrame({"id": ids}).to_csv(csv_path, index=False)

    print(f"  ✓ Created {len(sample_ids)} synthetic chips (Sen1, Sen2, Labels)")
    print(f"  ✓ Created split CSVs in {splits_dir}")



def main():
    parser = argparse.ArgumentParser(
        description="Download Sen1Floods11 dataset"
    )
    parser.add_argument(
        "--output_dir", type=str, default="data/",
        help="Root directory to save the data"
    )
    parser.add_argument(
        "--subset", type=str, default="hand_labeled",
        choices=["hand_labeled", "weak_labeled", "all"],
        help="Which data subset to download"
    )
    parser.add_argument(
        "--splits_only", action="store_true",
        help="Only download train/val/test CSV splits"
    )
    parser.add_argument(
        "--sample", action="store_true",
        help="Create synthetic sample data for testing (no download)"
    )
    parser.add_argument(
        "--use_huggingface", action="store_true",
        help="Download via HuggingFace instead of GCS"
    )
    args = parser.parse_args()

    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    print("=" * 60)
    print("  Sen1Floods11 Data Downloader")
    print("=" * 60)


    if args.sample:
        create_sample_data(output_dir)
        return


    splits_dir = output_dir / "splits"
    print(f" Downloading split CSVs → {splits_dir}")
    download_splits(splits_dir)

    if args.splits_only:
        print(" Splits downloaded. Exiting (--splits_only).")
        return


    if args.use_huggingface:
        download_via_huggingface(output_dir, args.subset)
        return


    if not check_gsutil():
        print("  gsutil not found.")
        print("   Install with: pip install gsutil")
        print("   Or use --use_huggingface for HuggingFace download")
        print("   Or use --sample to create synthetic test data")
        return

    print("\n📡 Checking GCS authentication...")
    if not check_gcloud_auth():
        print("   Not authenticated. Run: gcloud auth application-default login")
        print("   The bucket gs://sen1floods11/ requires a Google account.")
        print("   Alternatively use --use_huggingface")
        return

    keys_to_download = ["sen1", "sen2", "labels"]
    if args.subset in ("weak_labeled", "all"):
        keys_to_download += ["sen1_weak", "sen2_weak", "labels_weak"]

    for key in keys_to_download:
        gcs_path = f"{GCS_BUCKET}/{CATALOG[key]}"
        local_dir = output_dir / key.split("_")[0]   # "sen1", "sen2", "labels"
        print(f"\n🛰️  Downloading {key} → {local_dir}")
        download_via_gsutil(gcs_path, local_dir)

    print("Download complete!")
    print(f"   Data saved to: {output_dir.resolve()}")

    # Print dataset stats
    for d in ["sen1", "sen2", "labels"]:
        folder = output_dir / d
        if folder.exists():
            n = len(list(folder.glob("*.tif")))
            print(f"   {d}/: {n} GeoTIFF files")


if __name__ == "__main__":
    main()