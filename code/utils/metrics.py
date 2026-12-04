

from typing import Dict, Optional, List
import numpy as np
import torch



class ConfusionMatrix:
    

    def __init__(self, num_classes: int = 2, ignore_index: int = -1):
        self.num_classes  = num_classes
        self.ignore_index = ignore_index
        self.reset()

    def reset(self):
        self.matrix = np.zeros((self.num_classes, self.num_classes), dtype=np.int64)

    def update(self, pred: torch.Tensor, target: torch.Tensor):
        
        pred   = pred.cpu().numpy().flatten()
        target = target.cpu().numpy().flatten()


        valid = target != self.ignore_index
        pred   = pred[valid]
        target = target[valid]


        mask = (pred >= 0) & (pred < self.num_classes) & \
               (target >= 0) & (target < self.num_classes)
        pred   = pred[mask]
        target = target[mask]

        for t, p in zip(target, pred):
            self.matrix[t, p] += 1

    def compute(self) -> Dict[str, float]:

        M = self.matrix.astype(np.float64)
        n = self.num_classes


        iou_per_class = []
        acc_per_class = []
        prec_per_class = []
        rec_per_class  = []
        f1_per_class   = []
        dice_per_class = []

        for c in range(n):
            tp = M[c, c]
            fp = M[:, c].sum() - tp
            fn = M[c, :].sum() - tp

            union = tp + fp + fn
            iou  = tp / union if union > 0 else 0.0
            acc  = tp / M[c, :].sum() if M[c, :].sum() > 0 else 0.0
            prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
            rec  = tp / (tp + fn) if (tp + fn) > 0 else 0.0
            f1   = (2 * prec * rec) / (prec + rec) if (prec + rec) > 0 else 0.0
            dice = (2 * tp) / (2 * tp + fp + fn) if (2 * tp + fp + fn) > 0 else 0.0

            iou_per_class.append(iou)
            acc_per_class.append(acc)
            prec_per_class.append(prec)
            rec_per_class.append(rec)
            f1_per_class.append(f1)
            dice_per_class.append(dice)

        overall_acc = np.diag(M).sum() / M.sum() if M.sum() > 0 else 0.0

        return {
            "mIoU":         float(np.mean(iou_per_class)),
            "mAcc":         float(np.mean(acc_per_class)),
            "overall_acc":  float(overall_acc),
            "F1_macro":     float(np.mean(f1_per_class)),
            "precision":    float(np.mean(prec_per_class)),
            "recall":       float(np.mean(rec_per_class)),
            "dice":         float(np.mean(dice_per_class)),

            "IoU_flood":    float(iou_per_class[1]) if n > 1 else float(iou_per_class[0]),
            "F1_flood":     float(f1_per_class[1])  if n > 1 else float(f1_per_class[0]),
            "recall_flood": float(rec_per_class[1]) if n > 1 else float(rec_per_class[0]),
            "prec_flood":   float(prec_per_class[1])if n > 1 else float(prec_per_class[0]),

            "iou_per_class":  iou_per_class,
            "acc_per_class":  acc_per_class,
        }

    def __repr__(self) -> str:
        return f"ConfusionMatrix(num_classes={self.num_classes}, total={self.matrix.sum()})"


class DiceLoss(torch.nn.Module):

    def __init__(
        self,
        num_classes:  int = 2,
        ignore_index: int = -1,
        smooth:       float = 1.0,
    ):
        super().__init__()
        self.num_classes  = num_classes
        self.ignore_index = ignore_index
        self.smooth       = smooth

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
  

        valid = (targets != self.ignore_index)
        targets_masked = targets.clone()
        targets_masked[~valid] = 0


        probs = torch.softmax(logits, dim=1)  


        N, C, H, W = logits.shape
        one_hot = torch.zeros_like(probs)
        one_hot.scatter_(1, targets_masked.unsqueeze(1), 1.0)


        valid_4d = valid.unsqueeze(1).float()
        probs   = probs   * valid_4d
        one_hot = one_hot * valid_4d


        dice_loss = 0.0
        for c in range(C):
            p = probs[:, c].reshape(N, -1)
            g = one_hot[:, c].reshape(N, -1)
            intersection = (p * g).sum(dim=1)
            union        = p.sum(dim=1) + g.sum(dim=1)
            dice = 1.0 - (2.0 * intersection + self.smooth) / (union + self.smooth)
            dice_loss += dice.mean()

        return dice_loss / C


class CombinedDiceBCELoss(torch.nn.Module):


    def __init__(
        self,
        num_classes:   int = 2,
        ignore_index:  int = -1,
        dice_weight:   float = 0.5,
        bce_weight:    float = 0.5,
        class_weights: Optional[List[float]] = None,
    ):
        super().__init__()
        self.dice_weight = dice_weight
        self.bce_weight  = bce_weight
        self.dice = DiceLoss(num_classes=num_classes, ignore_index=ignore_index)

        weight = torch.tensor(class_weights, dtype=torch.float32) if class_weights else None
        self.ce = torch.nn.CrossEntropyLoss(
            weight=weight,
            ignore_index=ignore_index,
        )

    def forward(self, logits: torch.Tensor, targets: torch.Tensor) -> torch.Tensor:
        dice_loss = self.dice(logits, targets)
        ce_loss   = self.ce(logits, targets)
        return self.dice_weight * dice_loss + self.bce_weight * ce_loss



class MetricLogger:


    def __init__(self):
        self.reset()

    def reset(self):
        self._sums   = {}
        self._counts = {}

    def update(self, **kwargs):
        for k, v in kwargs.items():
            if k not in self._sums:
                self._sums[k]   = 0.0
                self._counts[k] = 0
            self._sums[k]   += float(v)
            self._counts[k] += 1

    def average(self) -> Dict[str, float]:
        return {k: self._sums[k] / self._counts[k]
                for k in self._sums if self._counts[k] > 0}

    def __str__(self) -> str:
        avg = self.average()
        return " | ".join(f"{k}: {v:.4f}" for k, v in avg.items())


def format_metrics(metrics: Dict[str, float], prefix: str = "") -> str:
    """Format a metrics dict to a readable string."""
    keys = ["mIoU", "mAcc", "F1_macro", "IoU_flood", "F1_flood",
            "recall_flood", "prec_flood", "dice", "overall_acc"]
    parts = []
    for k in keys:
        if k in metrics:
            parts.append(f"{prefix}{k}: {metrics[k]*100:.2f}%")
    return " | ".join(parts)