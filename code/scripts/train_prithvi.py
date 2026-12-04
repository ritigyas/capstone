import os
import sys
import argparse
import time
import json
from pathlib import Path

import numpy as np
import torch
import torch.nn as nn
from torch.optim import AdamW
from torch.optim.lr_scheduler import CosineAnnealingLR, LinearLR, SequentialLR

sys.path.insert(0, str(Path(__file__).parent.parent))

from utils.dataset import Sen2FloodDataset, build_dataloaders
from utils.metrics import ConfusionMatrix, MetricLogger, format_metrics, CombinedDiceBCELoss
from models.prithvi.prithvi_model import PrithviFloodModel


def load_config(path: str) -> dict:
    import yaml
    with open(path) as f:
        return yaml.safe_load(f)


def set_seed(seed: int):
    import random
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def save_checkpoint(model, optimizer, scheduler, epoch, metrics, path: str, is_best: bool = False):
    state = {
        "epoch":      epoch,
        "model":      model.state_dict(),
        "optimizer":  optimizer.state_dict(),
        "scheduler":  scheduler.state_dict() if scheduler else None,
        "metrics":    metrics,
        "optical_profile": getattr(model, "optical_profile", "legacy"),
    }
    torch.save(state, path)
    if is_best:
        best_path = str(path).replace("last_model", "best_model")
        torch.save(state, best_path)
        print(f"Saved best model → {best_path}")


def train_epoch(model, loader, optimizer, loss_fn, device, scaler, config):
    model.train()
    logger   = MetricLogger()
    cm       = ConfusionMatrix(num_classes=2, ignore_index=-1)
    acc_steps = config["training"].get("accumulate_grad_steps", 1)
    log_every = config["experiment"].get("log_interval", 10)

    optimizer.zero_grad()

    for step, batch in enumerate(loader, 1):
        images = batch["image"].to(device, non_blocking=True)
        labels = batch["label"].to(device, non_blocking=True)

        with torch.cuda.amp.autocast(enabled=scaler is not None):
            logits = model(images)
            loss   = loss_fn(logits, labels) / acc_steps

        if scaler is not None:
            scaler.scale(loss).backward()
        else:
            loss.backward()

        if step % acc_steps == 0:
            if scaler is not None:
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                scaler.step(optimizer)
                scaler.update()
            else:
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
            optimizer.zero_grad()

    
        with torch.no_grad():
            preds = logits.argmax(dim=1)
            cm.update(preds, labels)
            logger.update(loss=loss.item() * acc_steps)

        if step % log_every == 0:
            avg = logger.average()
            print(f"    step {step:4d}/{len(loader)} | loss: {avg['loss']:.4f}")

    metrics = cm.compute()
    metrics["loss"] = logger.average()["loss"]
    return metrics


@torch.no_grad()
def validate(model, loader, loss_fn, device):
    model.eval()
    logger = MetricLogger()
    cm     = ConfusionMatrix(num_classes=2, ignore_index=-1)

    for batch in loader:
        images = batch["image"].to(device, non_blocking=True)
        labels = batch["label"].to(device, non_blocking=True)

        logits = model(images)
        loss   = loss_fn(logits, labels)
        preds  = logits.argmax(dim=1)

        cm.update(preds, labels)
        logger.update(loss=loss.item())

    metrics = cm.compute()
    metrics["loss"] = logger.average()["loss"]
    return metrics


def main():
    parser = argparse.ArgumentParser(description="Train Prithvi-100M on Sen2 floods")
    parser.add_argument("--config",      required=True, help="Path to YAML config")
    parser.add_argument("--resume",      default=None,  help="Checkpoint to resume from")
    parser.add_argument("--sample_data", action="store_true",
                        help="Use synthetic sample data (no download needed)")
    parser.add_argument("--epochs",      type=int, default=None, help="Override epochs")
    parser.add_argument("--lr",          type=float, default=None, help="Override LR")
    parser.add_argument(
        "--device", default="auto", choices=["auto", "cuda", "cpu"],
        help="Execution device. Use 'cuda' in Google Colab after selecting a GPU runtime.",
    )
    parser.add_argument("--reflectance", action="store_true",
                        help="Train with scaled B02/B03/B04/B8A/B11/B12 in a separate output folder.")
    args = parser.parse_args()

    config = load_config(args.config)
    if args.reflectance:
        config["dataset"]["sen2_bands"] = [1, 2, 3, 8, 11, 12]
        config["dataset"]["reflectance_scale"] = 10000.0
        config["experiment"]["output_dir"] += "_reflectance"
    if args.epochs: config["training"]["epochs"] = args.epochs
    if args.lr:     config["training"]["optimizer"]["lr"] = args.lr

  
    exp_cfg  = config["experiment"]
    set_seed(exp_cfg.get("seed", 42))

    if args.device == "cuda":
        if not torch.cuda.is_available():
            raise RuntimeError("--device cuda was requested, but PyTorch cannot see a CUDA GPU.")
        device = torch.device("cuda")
    elif args.device == "cpu":
        device = torch.device("cpu")
    else:
        # Do not use the config's macOS-only 'mps' default when a Colab GPU is
        # available. CUDA is selected automatically whenever it is available.
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    print(f"\n{'='*60}")
    print(f"  Prithvi-100M Sen2 Flood Detection Training")
    print(f"{'='*60}")
    print(f"  Device:  {device}")
    print(f"  Config:  {args.config}")

    output_dir = Path(exp_cfg["output_dir"])
    output_dir.mkdir(parents=True, exist_ok=True)


    if args.sample_data:
        print("Using synthetic sample data")
        from scripts.download_data import create_sample_data
        create_sample_data(Path("data"))

  
    print("Building datasets...")
    try:
        train_loader, val_loader, test_loader = build_dataloaders(config, mode="sen2")
    except FileNotFoundError as e:
        print(f" {e}")
        print("   Run: python scripts/download_data.py --sample")
        print("   Then add --sample_data flag to this script")
        return

    
    print("\n  Building Prithvi-100M model...")
    model_cfg = config["model"]

    try:
        
        model = PrithviFloodModel.from_huggingface(
            repo_id=model_cfg["backbone"].get(
                "repo_id", "ibm-nasa-geospatial/Prithvi-EO-1.0-100M"
            ),
            num_classes=model_cfg["head"]["num_classes"],
            img_size=model_cfg["backbone"].get("img_size", 224),
            in_channels=model_cfg["backbone"].get("in_channels", 6),
        )
    except Exception as e:
        print(f"  [warn] Could not load pretrained weights: {e}")
        print("  Building model with random initialization...")
        model = PrithviFloodModel(
            img_size=model_cfg["backbone"].get("img_size", 224),
            in_channels=model_cfg["backbone"].get("in_channels", 6),
            num_classes=model_cfg["head"]["num_classes"],
        )

    model = model.to(device)
    n_params = sum(p.numel() for p in model.parameters() if p.requires_grad) / 1e6
    print(f"  Parameters: {n_params:.1f}M")


    model.optical_profile = "reflectance" if args.reflectance else "legacy"

    loss_cfg = config["training"]["loss"]
    class_weights = loss_cfg.get("class_weights")

    if loss_cfg.get("type") == "cross_entropy":
        weight = torch.tensor(class_weights, dtype=torch.float32).to(device) if class_weights else None
        loss_fn = nn.CrossEntropyLoss(
            weight=weight,
            ignore_index=loss_cfg.get("ignore_index", -1),
        )
    else:
        loss_fn = CombinedDiceBCELoss(
            num_classes=2,
            ignore_index=loss_cfg.get("ignore_index", -1),
            class_weights=class_weights,
        ).to(device)


    opt_cfg = config["training"]["optimizer"]
    optimizer = AdamW(
        model.parameters(),
        lr=opt_cfg["lr"],
        weight_decay=opt_cfg.get("weight_decay", 0.05),
        betas=opt_cfg.get("betas", [0.9, 0.999]),
    )


    sched_cfg  = config["training"]["scheduler"]
    total_epochs = config["training"]["epochs"]
    warmup_epochs = sched_cfg.get("warmup_epochs", 5)

    warmup_sched = LinearLR(
        optimizer, start_factor=0.1, end_factor=1.0, total_iters=warmup_epochs
    )
    cosine_sched = CosineAnnealingLR(
        optimizer,
        T_max=total_epochs - warmup_epochs,
        eta_min=sched_cfg.get("min_lr", 1e-6),
    )
    scheduler = SequentialLR(
        optimizer,
        schedulers=[warmup_sched, cosine_sched],
        milestones=[warmup_epochs],
    )


    scaler = torch.cuda.amp.GradScaler() if device.type == "cuda" else None


    start_epoch = 0
    best_miou   = 0.0

    if args.resume and Path(args.resume).exists():
        print(f"Resuming from {args.resume}")
        ckpt = torch.load(args.resume, map_location=device, weights_only=False)
        if ckpt.get("optical_profile", "legacy") != model.optical_profile:
            raise ValueError("Checkpoint and requested optical preprocessing differ.")
        model.load_state_dict(ckpt["model"])
        optimizer.load_state_dict(ckpt["optimizer"])
        if ckpt["scheduler"]:
            scheduler.load_state_dict(ckpt["scheduler"])
        start_epoch = ckpt["epoch"] + 1
        best_miou   = ckpt["metrics"].get("mIoU", 0.0)
        print(f"  Resumed at epoch {start_epoch}, best mIoU: {best_miou*100:.2f}%")


    print(f"Training for {total_epochs} epochs")
    print(f"   LR: {opt_cfg['lr']:.2e}, Batch: {config['training']['batch_size']}")
    print(f"   Output: {output_dir}")

    history = []
    patience       = config["training"]["early_stopping"]["patience"]
    patience_count = 0
    eval_every     = config["evaluation"].get("eval_every_n_epochs", 5)

    for epoch in range(start_epoch, total_epochs):
        t0 = time.time()
        print(f"\nEpoch {epoch+1}/{total_epochs}  (LR: {scheduler.get_last_lr()[0]:.2e})")


        train_metrics = train_epoch(model, train_loader, optimizer, loss_fn,
                                    device, scaler, config)
        scheduler.step()

        # Validate
        if (epoch + 1) % eval_every == 0 or epoch == total_epochs - 1:
            val_metrics = validate(model, val_loader, loss_fn, device)
            val_miou    = val_metrics["mIoU"]

            print(f"  TRAIN | {format_metrics(train_metrics, 'train_')}")
            print(f"  VAL   | {format_metrics(val_metrics,   'val_')}")
            print(f"  Time: {time.time() - t0:.1f}s")

            # Early stopping
            is_best = val_miou > best_miou
            if is_best:
                best_miou       = val_miou
                patience_count  = 0
                print(f"New best val mIoU: {best_miou*100:.2f}%")
            else:
                patience_count += 1
                if patience_count >= patience:
                    print(f"Early stopping at epoch {epoch+1}")
                    break

            # Save
            save_checkpoint(
                model, optimizer, scheduler, epoch, val_metrics,
                str(output_dir / "last_model.pth"),
                is_best=is_best,
            )

            history.append({
                "epoch": epoch + 1,
                "train": {k: v for k, v in train_metrics.items() if isinstance(v, float)},
                "val":   {k: v for k, v in val_metrics.items()   if isinstance(v, float)},
            })

         
            with open(output_dir / "history.json", "w") as f:
                json.dump(history, f, indent=2)
        else:
            print(f"  TRAIN loss: {train_metrics['loss']:.4f}  |  Time: {time.time()-t0:.1f}s")

  
    print(f"\n{'='*60}")
    print("  Final Test Evaluation")
    print(f"{'='*60}")

    best_ckpt = output_dir / "best_model.pth"
    if best_ckpt.exists():
        ckpt = torch.load(best_ckpt, map_location=device, weights_only=False)
        model.load_state_dict(ckpt["model"])
        print(f"  Loaded best model (epoch {ckpt['epoch']+1})")

    test_metrics = validate(model, test_loader, loss_fn, device)
    print(f"\n  TEST RESULTS:")
    print(f"  {format_metrics(test_metrics)}")
    print(f"\n  mIoU:      {test_metrics['mIoU']*100:.2f}%")
    print(f"  mAcc:      {test_metrics['mAcc']*100:.2f}%")
    print(f"  F1 (flood):{test_metrics['F1_flood']*100:.2f}%")
    print(f"  IoU(flood):{test_metrics['IoU_flood']*100:.2f}%")


    with open(output_dir / "test_results.json", "w") as f:
        json.dump({k: v for k, v in test_metrics.items() if isinstance(v, (int, float))}, f, indent=2)

    print(f"Done Results saved - {output_dir}")


if __name__ == "__main__":
    main()
