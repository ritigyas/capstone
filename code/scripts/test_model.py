
import os
import sys
import yaml
from pathlib import Path
import torch
import numpy as np
import matplotlib.pyplot as plt
from torchmetrics.classification import BinaryConfusionMatrix

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from models.unet.unet_model import build_unet  
from utils.dataset import build_dataloaders

def main():
    if torch.backends.mps.is_available():
        device = torch.device("mps")
    elif torch.cuda.is_available():
        device = torch.device("cuda")
    else:
        device = torch.device("cpu")
    print(f"Using device: {device}")

    config_path = PROJECT_ROOT / "configs" / "unet_sen1_flood.yaml"
    with open(config_path) as f:
        config = yaml.safe_load(f)

    print(" Loading evaluation dataset...")
    _, _, test_loader = build_dataloaders(config, mode="sen1")

  
    print("Building U-Net from configuration map...")
    model = build_unet(config).to(device)
    
    checkpoint_path = PROJECT_ROOT / "outputs" / "unet_logs" / "best_model.pth"
    if not checkpoint_path.exists():
        print(f"Error: Cannot find checkpoint file at {checkpoint_path}")
        return
        
    checkpoint = torch.load(checkpoint_path, map_location=device, weights_only=False)
    state_dict = checkpoint["model"] if isinstance(checkpoint, dict) and "model" in checkpoint else checkpoint
    
    model.load_state_dict(state_dict, strict=True)
    print("Weights loaded seamlessly!")

  
    print("Evaluating performance metrics across test split...")
    bcm = BinaryConfusionMatrix().to(device)
    
    with torch.no_grad():
        for batch in test_loader:
            images = batch["image"].to(device)
            labels = batch["label"].to(device)
            
            logits = model(images)
            preds = torch.argmax(logits, dim=1)
            
            mask_valid = labels != -1
            if mask_valid.sum() > 0:
                bcm.update(preds[mask_valid], labels[mask_valid])

    
    cm_tensor = bcm.compute().cpu().numpy()
    
   
    tn, fp, fn, tp = cm_tensor.ravel()
    
   
    precision_0 = tn / (tn + fn) if (tn + fn) > 0 else 0
    recall_0 = tn / (tn + fp) if (tn + fp) > 0 else 0
    iou_0 = tn / (tn + fp + fn) if (tn + fp + fn) > 0 else 0
    
    precision_1 = tp / (tp + fp) if (tp + fp) > 0 else 0
    recall_1 = tp / (tp + fn) if (tp + fn) > 0 else 0
    iou_1 = tp / (tp + fp + fn) if (tp + fp + fn) > 0 else 0
    
    miou = (iou_0 + iou_1) / 2
    f1_flood = (2 * precision_1 * recall_1) / (precision_1 + recall_1) if (precision_1 + recall_1) > 0 else 0
    overall_accuracy = (tp + tn) / (tn + fp + fn + tp)

    print(f"\n{'='*50}")
    print("FINAL EVALUATION METRICS REPORT")
    print(f"{'='*50}")
    print(f"Confusion Matrix Array:\n{cm_tensor}\n")
    print(f"  • Overall Accuracy: {overall_accuracy * 100:.2f}%")
    print(f"  • Mean IoU (mIoU):   {miou * 100:.2f}%")
    print(f"  • Flood (Class 1) IoU: {iou_1 * 100:.2f}%")
    print(f"  • Non-Flood (Class 0) IoU: {iou_0 * 100:.2f}%")
    print(f"  • Flood Precision:   {precision_1 * 100:.2f}%")
    print(f"  • Flood Recall:      {recall_1 * 100:.2f}%")
    print(f"  • Flood F1-Score:    {f1_flood * 100:.2f}%")
    print(f"{'='*50}\n")

   
    print("Saving evaluation dashboards to outputs folder...")
    
    fig, ax = plt.subplots(figsize=(6, 6))
    bcm.plot(ax=ax, cmap="Blues")
    ax.set_title("U-Net SAR Flood Detection Confusion Matrix", fontsize=12, pad=10)
    cm_plot_path = PROJECT_ROOT / "outputs" / "unet_logs" / "confusion_matrix.png"
    plt.savefig(cm_plot_path, bbox_inches='tight', dpi=300)
    print(f"Saved Confusion Matrix graph → {cm_plot_path}")
    plt.close()

    
    sample_batch = next(iter(test_loader))
    sample_img = sample_batch["image"][0].to(device)       
    sample_label = sample_batch["label"][0].numpy()        
    
    with torch.no_grad():
        logits = model(sample_img.unsqueeze(0))
        pred_mask = torch.argmax(logits, dim=1).squeeze().cpu().numpy()

    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    
    axes[0].imshow(sample_img[0].cpu().numpy(), cmap='gray')
    axes[0].set_title("Input (Sentinel-1 SAR VV)", fontsize=11)
    axes[0].axis('off')
    
    axes[1].imshow(sample_label, cmap='Blues', vmin=0, vmax=1)
    axes[1].set_title("Ground Truth Mask", fontsize=11)
    axes[1].axis('off')
    
    axes[2].imshow(pred_mask, cmap='Blues', vmin=0, vmax=1)
    axes[2].set_title("U-Net Flood Prediction", fontsize=11)
    axes[2].axis('off')

    plt.tight_layout()
    inference_plot_path = PROJECT_ROOT / "outputs" / "unet_logs" / "test_prediction_sample.png"
    plt.savefig(inference_plot_path, bbox_inches='tight', dpi=300)
    print(f"Saved Inference Comparison graph → {inference_plot_path}")
    plt.close()
    
    print("finished")

if __name__ == "__main__":
    main()