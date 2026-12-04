

import os
from pathlib import Path
from typing import Optional, Tuple, List, Dict, Any

import numpy as np
import pandas as pd
import torch
from torch.utils.data import Dataset


def read_geotiff(path: str, bands: Optional[List[int]] = None) -> np.ndarray:

    try:
        import rasterio
    except ImportError:
        raise ImportError("rasterio is required: pip install rasterio")

    with rasterio.open(path) as src:
        if bands is not None:
            # rasterio is 1-indexed
            data = src.read([b + 1 for b in bands]).astype(np.float32)
        else:
            data = src.read().astype(np.float32)

    return data   # (C, H, W)


def read_label(path: str) -> np.ndarray:

    try:
        import rasterio
    except ImportError:
        raise ImportError("rasterio")

    with rasterio.open(path) as src:
        label = src.read(1).astype(np.int16)
    return label   # (H, W)



class Normalizer:


    def __init__(self, mean: List[float], std: List[float]):
        self.mean = np.array(mean, dtype=np.float32)[:, None, None]
        self.std  = np.array(std,  dtype=np.float32)[:, None, None]

    def __call__(self, x: np.ndarray) -> np.ndarray:
        return (x - self.mean) / (self.std + 1e-8)


#Aug
class FloodAugmentor:


    def __init__(self, config: Dict[str, Any], is_train: bool = True):
        self.is_train  = is_train
        cfg = config.get("train" if is_train else "val", {})
        self.flip_h_p  = cfg.get("random_flip_h", 0.0)
        self.flip_v_p  = cfg.get("random_flip_v", 0.0)
        self.do_rotate = cfg.get("random_rotate", False)
        self.crop_size = cfg.get("random_crop", None) or cfg.get("center_crop", None)
        self.noise_std = cfg.get("gaussian_noise", 0.0)

    def __call__(
        self, image: np.ndarray, label: np.ndarray
    ) -> Tuple[np.ndarray, np.ndarray]:
       
        C, H, W = image.shape


        if self.is_train and np.random.random() < self.flip_h_p:
            image = image[:, :, ::-1].copy()
            label = label[:, ::-1].copy()


        if self.is_train and np.random.random() < self.flip_v_p:
            image = image[:, ::-1, :].copy()
            label = label[::-1, :].copy()


        if self.is_train and self.do_rotate:
            k = np.random.randint(0, 4)
            if k > 0:
                image = np.rot90(image, k, axes=(1, 2)).copy()
                label = np.rot90(label, k).copy()


        if self.crop_size is not None:
            cs = self.crop_size
            if H < cs or W < cs:

                pad_h = max(0, cs - H)
                pad_w = max(0, cs - W)
                image = np.pad(image, ((0,0),(0,pad_h),(0,pad_w)), mode='reflect')
                label = np.pad(label, ((0,pad_h),(0,pad_w)), mode='constant', constant_values=-1)
                H, W = image.shape[1], image.shape[2]

            if self.is_train:

                h0 = np.random.randint(0, H - cs + 1)
                w0 = np.random.randint(0, W - cs + 1)
            else:

                h0 = (H - cs) // 2
                w0 = (W - cs) // 2

            image = image[:, h0:h0+cs, w0:w0+cs]
            label = label[h0:h0+cs, w0:w0+cs]

        # Gaussian noise on image (training only)
        if self.is_train and self.noise_std > 0:
            image = image + np.random.normal(0, self.noise_std, image.shape).astype(np.float32)

        return image, label


class Sen2FloodDataset(Dataset):
    


    DEFAULT_MEAN = [
        0.033349706741586264, 0.05701185520536176, 0.05889748132001316,
        0.2323245113436119,   0.1972854853760658,  0.11944914225556814,
    ]
    DEFAULT_STD = [
        0.02269135161972544, 0.026807560223070237, 0.04004109385203189,
        0.07830764398974254, 0.08828874286479151,  0.07224640919518498,
    ]


    DEFAULT_BANDS = [1, 2, 3, 8, 10, 11]

    def __init__(
        self,
        split_csv:  str,
        sen2_dir:   str,
        label_dir:  str,
        bands:      Optional[List[int]] = None,
        mean:       Optional[List[float]] = None,
        std:        Optional[List[float]] = None,
        aug_config: Optional[Dict] = None,
        is_train:   bool = True,
        reflectance_scale: Optional[float] = None,
    ):
        self.sen2_dir  = Path(sen2_dir)
        self.label_dir = Path(label_dir)
        self.bands     = bands or self.DEFAULT_BANDS
        self.is_train  = is_train
        self.reflectance_scale = reflectance_scale


        df = pd.read_csv(split_csv)

        id_col = "id" if "id" in df.columns else df.columns[0]
        self.chip_ids = df[id_col].tolist()

  
        self.chip_ids = [
            cid for cid in self.chip_ids
            if (self.sen2_dir / f"{cid}_S2Hand.tif").exists() and
               (self.label_dir / f"{cid}_LabelHand.tif").exists()
        ]

        if len(self.chip_ids) == 0:
            raise FileNotFoundError(
                f"No valid chips found in {sen2_dir}. "
                "Run scripts/download_data.py first, or use --sample for synthetic data."
            )

      
        self.normalizer = Normalizer(
            mean or self.DEFAULT_MEAN,
            std  or self.DEFAULT_STD
        )

        # Augmentation
        self.augmentor = FloodAugmentor(aug_config or {}, is_train=is_train)

    def __len__(self) -> int:
        return len(self.chip_ids)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        chip_id = self.chip_ids[idx]

        
        sen2_path  = self.sen2_dir  / f"{chip_id}_S2Hand.tif"
        label_path = self.label_dir / f"{chip_id}_LabelHand.tif"

        image = read_geotiff(str(sen2_path), bands=self.bands) 
        label = read_label(str(label_path))                       

        if self.reflectance_scale is not None:
            import rasterio
            with rasterio.open(sen2_path) as source:
                valid = np.all(source.read_masks([band + 1 for band in self.bands]) > 0, axis=0)
            valid &= np.isfinite(image).all(axis=0)
            label[~valid] = -1
            image /= self.reflectance_scale
            image[:, ~valid] = self.normalizer.mean[:, 0, 0, None]

        # Handle NaN/Inf
        image = np.nan_to_num(image, nan=0.0, posinf=1.0, neginf=0.0)

        # Normalize
        image = self.normalizer(image)

        # Augment
        image, label = self.augmentor(image, label)

        return {
            "image":   torch.from_numpy(image).float(),
            "label":   torch.from_numpy(label).long(),
            "chip_id": chip_id,
        }



class Sen1FloodDataset(Dataset):
    


    DEFAULT_MEAN = [-12.54, -20.19]   # VV, VH
    DEFAULT_STD  = [5.22,   5.93]

    def __init__(
        self,
        split_csv:  str,
        sen1_dir:   str,
        label_dir:  str,
        mean:       Optional[List[float]] = None,
        std:        Optional[List[float]] = None,
        aug_config: Optional[Dict] = None,
        is_train:   bool = True,
        clip_db:    float = 35.0,   
    ):
        self.sen1_dir  = Path(sen1_dir)
        self.label_dir = Path(label_dir)
        self.is_train  = is_train
        self.clip_db   = clip_db

        # Load split
        df = pd.read_csv(split_csv)
        id_col = "id" if "id" in df.columns else df.columns[0]
        self.chip_ids = df[id_col].tolist()

   
        self.chip_ids = [
            cid for cid in self.chip_ids
            if (self.sen1_dir / f"{cid}_S1Hand.tif").exists() and
               (self.label_dir / f"{cid}_LabelHand.tif").exists()
        ]

        if len(self.chip_ids) == 0:
            raise FileNotFoundError(
                f"No valid chips found in {sen1_dir}. "
                "Run scripts/download_data.py first, or use --sample for synthetic data."
            )

        self.normalizer = Normalizer(
            mean or self.DEFAULT_MEAN,
            std  or self.DEFAULT_STD
        )
        self.augmentor = FloodAugmentor(aug_config or {}, is_train=is_train)

    def __len__(self) -> int:
        return len(self.chip_ids)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        chip_id = self.chip_ids[idx]

        sen1_path  = self.sen1_dir  / f"{chip_id}_S1Hand.tif"
        label_path = self.label_dir / f"{chip_id}_LabelHand.tif"

        image = read_geotiff(str(sen1_path))   
        label = read_label(str(label_path))    

  
        image = np.clip(image, -self.clip_db, 0.0)
        image = np.nan_to_num(image, nan=-self.clip_db, posinf=0.0, neginf=-self.clip_db)

        # Normalize
        image = self.normalizer(image)

        # Augment
        image, label = self.augmentor(image, label)

        return {
            "image":   torch.from_numpy(image).float(),
            "label":   torch.from_numpy(label).long(),
            "chip_id": chip_id,
        }



class Sen1Sen2FloodDataset(Dataset):


    def __init__(
        self,
        split_csv:  str,
        sen1_dir:   str,
        sen2_dir:   str,
        label_dir:  str,
        sen2_bands: Optional[List[int]] = None,
        sen1_mean:  Optional[List[float]] = None,
        sen1_std:   Optional[List[float]] = None,
        sen2_mean:  Optional[List[float]] = None,
        sen2_std:   Optional[List[float]] = None,
        aug_config: Optional[Dict] = None,
        is_train:   bool = True,
    ):
        self.sen1_dir  = Path(sen1_dir)
        self.sen2_dir  = Path(sen2_dir)
        self.label_dir = Path(label_dir)
        self.sen2_bands = sen2_bands or Sen2FloodDataset.DEFAULT_BANDS
        self.is_train  = is_train

        df = pd.read_csv(split_csv)
        id_col = "id" if "id" in df.columns else df.columns[0]
        self.chip_ids = df[id_col].tolist()

        self.chip_ids = [
            cid for cid in self.chip_ids
            if (self.sen1_dir / f"{cid}_S1Hand.tif").exists() and
               (self.sen2_dir / f"{cid}_S2Hand.tif").exists() and
               (self.label_dir / f"{cid}_LabelHand.tif").exists()
        ]

        self.sen1_norm = Normalizer(
            sen1_mean or Sen1FloodDataset.DEFAULT_MEAN,
            sen1_std  or Sen1FloodDataset.DEFAULT_STD,
        )
        self.sen2_norm = Normalizer(
            sen2_mean or Sen2FloodDataset.DEFAULT_MEAN,
            sen2_std  or Sen2FloodDataset.DEFAULT_STD,
        )
        self.augmentor = FloodAugmentor(aug_config or {}, is_train=is_train)

    def __len__(self) -> int:
        return len(self.chip_ids)

    def __getitem__(self, idx: int) -> Dict[str, Any]:
        chip_id = self.chip_ids[idx]

        sen1 = read_geotiff(str(self.sen1_dir / f"{chip_id}_S1Hand.tif"))
        sen2 = read_geotiff(str(self.sen2_dir / f"{chip_id}_S2Hand.tif"),
                            bands=self.sen2_bands)
        label = read_label(str(self.label_dir / f"{chip_id}_LabelHand.tif"))

        sen1 = np.clip(sen1, -35, 0)
        sen1 = np.nan_to_num(sen1, nan=-35, posinf=0, neginf=-35)
        sen2 = np.nan_to_num(sen2, nan=0, posinf=1, neginf=0)

        sen1 = self.sen1_norm(sen1)
        sen2 = self.sen2_norm(sen2)


        combined = np.concatenate([sen1, sen2], axis=0)  
        combined, label = self.augmentor(combined, label)
        sen1 = combined[:2]
        sen2 = combined[2:]

        return {
            "sen1":    torch.from_numpy(sen1).float(),
            "sen2":    torch.from_numpy(sen2).float(),
            "label":   torch.from_numpy(label).long(),
            "chip_id": chip_id,
        }



def build_dataloaders(
    config:    Dict[str, Any],
    mode:      str = "sen2",   
) -> Tuple[torch.utils.data.DataLoader, ...]:
    """
    Build train/val/test DataLoaders from config dict.

    Returns: (train_loader, val_loader, test_loader)
    """
    from torch.utils.data import DataLoader

    ds_cfg  = config["dataset"]
    aug_cfg = config.get("augmentation", {})
    norm_cfg = config.get("normalization", {})
    train_cfg = config["training"]

    DatasetClass = {
        "sen2":      Sen2FloodDataset,
        "sen1":      Sen1FloodDataset,
        "multimodal": Sen1Sen2FloodDataset,
    }[mode]

    def make_kwargs(is_train: bool, split_key: str) -> Dict:
        base = {
            "split_csv":  ds_cfg[split_key],
            "label_dir":  ds_cfg["label_dir"],
            "aug_config": aug_cfg,
            "is_train":   is_train,
        }
        if mode in ("sen2", "multimodal"):
            base["sen2_dir"] = ds_cfg["sen2_dir"]
            base["mean"]     = norm_cfg.get("mean")
            base["std"]      = norm_cfg.get("std")
        if mode in ("sen1", "multimodal"):
            base["sen1_dir"] = ds_cfg["sen1_dir"]
        if mode == "sen2":
            base["bands"] = ds_cfg.get("sen2_bands")
            base["reflectance_scale"] = ds_cfg.get("reflectance_scale")
        return base

    loaders = []
    for is_train, split_key, shuffle in [
        (True,  "train_split", True),
        (False, "val_split",   False),
        (False, "test_split",  False),
    ]:
        ds = DatasetClass(**make_kwargs(is_train, split_key))
        loader = DataLoader(
            ds,
            batch_size=train_cfg["batch_size"],
            shuffle=shuffle,
            num_workers=config["experiment"].get("num_workers", 4),
            pin_memory=True,
            drop_last=is_train,
        )
        loaders.append(loader)
        print(f"  {split_key}: {len(ds)} chips → {len(loader)} batches")

    return tuple(loaders)
