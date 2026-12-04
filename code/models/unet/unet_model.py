

from typing import List, Optional, Tuple
import torch
import torch.nn as nn
import torch.nn.functional as F



class DoubleConv(nn.Module):

    def __init__(
        self,
        in_channels:  int,
        out_channels: int,
        mid_channels: Optional[int] = None,
        dropout:      float = 0.0,
        batch_norm:   bool = True,
    ):
        super().__init__()
        mid = mid_channels or out_channels

        layers = [
            nn.Conv2d(in_channels, mid, kernel_size=3, padding=1, bias=not batch_norm),
        ]
        if batch_norm:
            layers.append(nn.BatchNorm2d(mid))
        layers.append(nn.ReLU(inplace=True))

        if dropout > 0:
            layers.append(nn.Dropout2d(dropout))

        layers += [
            nn.Conv2d(mid, out_channels, kernel_size=3, padding=1, bias=not batch_norm),
        ]
        if batch_norm:
            layers.append(nn.BatchNorm2d(out_channels))
        layers.append(nn.ReLU(inplace=True))

        self.conv = nn.Sequential(*layers)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.conv(x)


class Down(nn.Module):


    def __init__(self, in_channels: int, out_channels: int,
                 dropout: float = 0.0, batch_norm: bool = True):
        super().__init__()
        self.pool = nn.MaxPool2d(2)
        self.conv = DoubleConv(in_channels, out_channels,
                               dropout=dropout, batch_norm=batch_norm)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.conv(self.pool(x))


class Up(nn.Module):

    def __init__(
        self,
        in_channels:  int,
        out_channels: int,
        bilinear:     bool = True,
        dropout:      float = 0.0,
        batch_norm:   bool = True,
    ):
        super().__init__()

        if bilinear:
            self.up   = nn.Upsample(scale_factor=2, mode="bilinear", align_corners=True)
            self.conv = DoubleConv(in_channels, out_channels,
                                   mid_channels=in_channels // 2,
                                   dropout=dropout, batch_norm=batch_norm)
        else:
            self.up   = nn.ConvTranspose2d(in_channels, in_channels // 2,
                                           kernel_size=2, stride=2)
            self.conv = DoubleConv(in_channels, out_channels,
                                   dropout=dropout, batch_norm=batch_norm)

    def forward(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        x = self.up(x)

        # Pad if shapes don't match (due to odd input sizes)
        dh = skip.shape[-2] - x.shape[-2]
        dw = skip.shape[-1] - x.shape[-1]
        if dh > 0 or dw > 0:
            x = F.pad(x, [dw // 2, dw - dw // 2, dh // 2, dh - dh // 2])

        x = torch.cat([skip, x], dim=1)
        return self.conv(x)


class OutConv(nn.Module):
  

    def __init__(self, in_channels: int, num_classes: int):
        super().__init__()
        self.conv = nn.Conv2d(in_channels, num_classes, kernel_size=1)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.conv(x)


class UNet(nn.Module):
    """


    Default config for Sen1Floods11:
        in_channels  = 2   (VV + VH)
        num_classes  = 2   (no-water, flood)
        base_features = 64
        depth        = 5

    Network width per level:
        Level 0 (input):  2  → 64
        Level 1:          64 → 128
        Level 2:          128 → 256
        Level 3:          256 → 512
        Level 4 (bottom): 512 → 1024  (bottleneck)
        (decoder mirrors encoder)
    """

    def __init__(
        self,
        in_channels:   int = 2,
        num_classes:   int = 2,
        base_features: int = 64,
        depth:         int = 5,
        bilinear:      bool = True,
        dropout:       float = 0.0,
        batch_norm:    bool = True,
    ):
        super().__init__()
        self.in_channels   = in_channels
        self.num_classes   = num_classes
        self.base_features = base_features
        self.depth         = depth
        self.bilinear      = bilinear

        f = base_features


        self.inc    = DoubleConv(in_channels, f, dropout=dropout, batch_norm=batch_norm)
        self.downs  = nn.ModuleList()
        in_f = f
        for i in range(depth - 1):
            out_f = in_f * 2
            self.downs.append(Down(in_f, out_f, dropout=dropout, batch_norm=batch_norm))
            in_f = out_f


        factor = 2 if bilinear else 1


        self.ups = nn.ModuleList()
        for i in range(depth - 1):
            out_f = in_f // 2 // factor
            out_f = max(out_f, base_features)
            self.ups.append(Up(in_f + in_f // 2, in_f // 2,
                               bilinear=bilinear, dropout=dropout, batch_norm=batch_norm))
            in_f = in_f // 2

       
        self._build_unet(in_channels, base_features, depth, bilinear, dropout, batch_norm)

    def _build_unet(self, in_channels, base_features, depth, bilinear, dropout, batch_norm):
            """Build encoder/decoder with correct channel arithmetic."""
            f = base_features
            factor = 2 if bilinear else 1


            enc_channels = [f * (2 ** i) for i in range(depth)]

            enc_channels = [min(c, 1024) for c in enc_channels]


            self.inc = DoubleConv(in_channels, enc_channels[0],
                                dropout=dropout, batch_norm=batch_norm)


            self.downs = nn.ModuleList()
            for i in range(1, depth):
                in_c  = enc_channels[i - 1]
                out_c = enc_channels[i]
                self.downs.append(Down(in_c, out_c, dropout=dropout, batch_norm=batch_norm))


            self.ups = nn.ModuleList()
            rev_enc = list(reversed(enc_channels))  
            

            running_channels = rev_enc[0] 

            for i in range(depth - 1):
                skip_c = rev_enc[i + 1]      
                out_c = rev_enc[i + 1] // factor


                self.ups.append(Up(running_channels + skip_c, out_c,
                                bilinear=bilinear, dropout=dropout, batch_norm=batch_norm))
                

                running_channels = out_c

            # Output
            self.outc = OutConv(running_channels, self.num_classes)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            x: (B, 2, H, W) Sentinel-1 input
        Returns:
            logits: (B, num_classes, H, W)
        """
        # Encoder
        skips = []
        h = self.inc(x)
        skips.append(h)

        for down in self.downs:
            h = down(h)
            skips.append(h)


        h = skips.pop()

        # Decoder
        for up in self.ups:
            skip = skips.pop()
            h = up(h, skip)

        return self.outc(h)

    def count_parameters(self) -> int:
        return sum(p.numel() for p in self.parameters() if p.requires_grad)

    def __repr__(self) -> str:
        return (
            f"UNet(\n"
            f"  in_channels={self.in_channels}, num_classes={self.num_classes},\n"
            f"  base_features={self.base_features}, depth={self.depth},\n"
            f"  bilinear={self.bilinear},\n"
            f"  parameters={self.count_parameters():,}\n"
            f")"
        )



class AttentionGate(nn.Module):


    def __init__(self, F_g: int, F_l: int, F_int: int):
        super().__init__()
        self.W_g = nn.Sequential(
            nn.Conv2d(F_g, F_int, 1, bias=True),
            nn.BatchNorm2d(F_int),
        )
        self.W_x = nn.Sequential(
            nn.Conv2d(F_l, F_int, 1, bias=True),
            nn.BatchNorm2d(F_int),
        )
        self.psi = nn.Sequential(
            nn.Conv2d(F_int, 1, 1, bias=True),
            nn.BatchNorm2d(1),
            nn.Sigmoid(),
        )
        self.relu = nn.ReLU(inplace=True)

    def forward(self, g: torch.Tensor, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            g: gating signal from decoder (lower resolution)
            x: skip features from encoder (higher resolution)
        """
        g1 = self.W_g(g)
        x1 = self.W_x(x)
        psi = self.relu(g1 + x1)
        psi = self.psi(psi)
        return x * psi


class AttentionUpBlock(nn.Module):
   

    def __init__(self, in_channels, skip_channels, out_channels,
                 bilinear=True, dropout=0.0, batch_norm=True):
        super().__init__()
        self.up = (nn.Upsample(scale_factor=2, mode="bilinear", align_corners=True)
                   if bilinear else
                   nn.ConvTranspose2d(in_channels, in_channels, 2, stride=2))
        self.attn = AttentionGate(in_channels, skip_channels, skip_channels // 2)
        self.conv = DoubleConv(in_channels + skip_channels, out_channels,
                               dropout=dropout, batch_norm=batch_norm)

    def forward(self, x: torch.Tensor, skip: torch.Tensor) -> torch.Tensor:
        x = self.up(x)
        # Pad if needed
        dh = skip.shape[-2] - x.shape[-2]
        dw = skip.shape[-1] - x.shape[-1]
        if dh > 0 or dw > 0:
            x = F.pad(x, [dw // 2, dw - dw // 2, dh // 2, dh - dh // 2])

        skip = self.attn(g=x, x=skip)
        x = torch.cat([skip, x], dim=1)
        return self.conv(x)


def build_unet(config: dict) -> UNet:
 
    m = config["model"]
    return UNet(
        in_channels=m.get("in_channels", 2),
        num_classes=m.get("num_classes", 2),
        base_features=m.get("base_features", 64),
        depth=m.get("depth", 5),
        bilinear=m.get("bilinear", True),
        dropout=m.get("dropout", 0.0),
        batch_norm=m.get("batch_norm", True),
    )