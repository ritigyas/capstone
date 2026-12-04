import math
from functools import partial
from typing import List, Optional, Tuple, Dict

import torch
import torch.nn as nn
import torch.nn.functional as F


class PatchEmbed(nn.Module):
    """
    Image - Patch embeddings.
    Handles (B, C, T, H, W) temporal input where T = num_frames.
    """

    def __init__(
        self,
        img_size:   int = 224,
        patch_size: int = 16,
        num_frames: int = 1,
        in_channels: int = 6,
        embed_dim:  int = 768,
    ):
        super().__init__()
        self.img_size   = img_size
        self.patch_size = patch_size
        self.num_frames = num_frames
        self.num_patches_hw = (img_size // patch_size) ** 2
        self.num_patches    = self.num_patches_hw * num_frames

        
        self.proj = nn.Conv2d(
            in_channels, embed_dim,
            kernel_size=patch_size, stride=patch_size
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:

        if x.dim() == 4:
            B, C, H, W = x.shape
            x = x.unsqueeze(2)   # (B, C, 1, H, W)

        B, C, T, H, W = x.shape
        patches = []
        for t in range(T):
            p = self.proj(x[:, :, t, :, :])   # (B, D, h, w)
            patches.append(p.flatten(2))        # (B, D, hw)
        x = torch.cat(patches, dim=2)           # (B, D, T*hw)
        return x.transpose(1, 2)                # (B, T*hw, D)


class PositionEmbedding(nn.Module):

    def __init__(self, num_patches: int, embed_dim: int):
        super().__init__()
        self.pos_embed = nn.Parameter(
            torch.zeros(1, num_patches, embed_dim)
        )
        nn.init.trunc_normal_(self.pos_embed, std=0.02)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return x + self.pos_embed[:, :x.shape[1], :]


class Attention(nn.Module):
    def __init__(self, dim: int, num_heads: int = 12, qkv_bias: bool = True,
                 attn_drop: float = 0.0, proj_drop: float = 0.0):
        super().__init__()
        self.num_heads  = num_heads
        self.head_dim   = dim // num_heads
        self.scale      = self.head_dim ** -0.5
        self.qkv        = nn.Linear(dim, dim * 3, bias=qkv_bias)
        self.proj       = nn.Linear(dim, dim)
        self.attn_drop  = nn.Dropout(attn_drop)
        self.proj_drop  = nn.Dropout(proj_drop)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        B, N, C = x.shape
        qkv = self.qkv(x).reshape(B, N, 3, self.num_heads, self.head_dim)
        qkv = qkv.permute(2, 0, 3, 1, 4)
        q, k, v = qkv.unbind(0)

        attn = (q @ k.transpose(-2, -1)) * self.scale
        attn = attn.softmax(dim=-1)
        attn = self.attn_drop(attn)

        x = (attn @ v).transpose(1, 2).reshape(B, N, C)
        return self.proj_drop(self.proj(x))


class MLP(nn.Module):
    def __init__(self, in_features: int, hidden_features: int,
                 act_layer=nn.GELU, drop: float = 0.0):
        super().__init__()
        self.fc1  = nn.Linear(in_features, hidden_features)
        self.act  = act_layer()
        self.fc2  = nn.Linear(hidden_features, in_features)
        self.drop = nn.Dropout(drop)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        return self.drop(self.fc2(self.drop(self.act(self.fc1(x)))))


class Block(nn.Module):
    def __init__(self, dim: int, num_heads: int, mlp_ratio: float = 4.0,
                 drop: float = 0.0, attn_drop: float = 0.0):
        super().__init__()
        self.norm1 = nn.LayerNorm(dim)
        self.norm2 = nn.LayerNorm(dim)
        self.attn  = Attention(dim, num_heads=num_heads, attn_drop=attn_drop, proj_drop=drop)
        self.mlp   = MLP(dim, int(dim * mlp_ratio), drop=drop)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x + self.attn(self.norm1(x))
        x = x + self.mlp(self.norm2(x))
        return x


class PrithviEncoder(nn.Module):

    def __init__(
        self,
        img_size:    int = 224,
        patch_size:  int = 16,
        num_frames:  int = 1,
        in_channels: int = 6,
        embed_dim:   int = 768,
        depth:       int = 12,
        num_heads:   int = 12,
        mlp_ratio:   float = 4.0,
        drop_rate:   float = 0.0,
    ):
        super().__init__()
        self.patch_size  = patch_size
        self.img_size    = img_size
        self.num_frames  = num_frames
        self.embed_dim   = embed_dim
        self.num_patches_hw = (img_size // patch_size)

        self.patch_embed = PatchEmbed(
            img_size=img_size, patch_size=patch_size,
            num_frames=num_frames, in_channels=in_channels,
            embed_dim=embed_dim,
        )
        total_patches = self.patch_embed.num_patches
        self.pos_embed = PositionEmbedding(total_patches + 1, embed_dim)
        self.cls_token = nn.Parameter(torch.zeros(1, 1, embed_dim))

        self.blocks = nn.ModuleList([
            Block(embed_dim, num_heads, mlp_ratio, drop=drop_rate)
            for _ in range(depth)
        ])
        self.norm = nn.LayerNorm(embed_dim)

        nn.init.trunc_normal_(self.cls_token, std=0.02)
        self.apply(self._init_weights)

    def _init_weights(self, m):
        if isinstance(m, nn.Linear):
            nn.init.trunc_normal_(m.weight, std=0.02)
            if m.bias is not None:
                nn.init.constant_(m.bias, 0)
        elif isinstance(m, nn.LayerNorm):
            nn.init.constant_(m.bias, 0)
            nn.init.constant_(m.weight, 1.0)

    def load_pretrained(self, checkpoint_path: str, strict: bool = False):
    
        state = torch.load(checkpoint_path, map_location="cpu")
 
        if "model" in state:
            state = state["model"]
        elif "state_dict" in state:
            state = state["state_dict"]

    
        encoder_state = {
            k: v for k, v in state.items()
            if not k.startswith("decoder") and not k.startswith("mask_token")
        }
        missing, unexpected = self.load_state_dict(encoder_state, strict=strict)
        print(f"  Loaded pretrained Prithvi weights")
        if missing:
            print(f"  Missing keys ({len(missing)}): {missing[:5]}...")
        if unexpected:
            print(f"  Unexpected keys ({len(unexpected)}): {unexpected[:5]}...")
        return self

    def forward_features(
        self, x: torch.Tensor
    ) -> List[torch.Tensor]:

    
        tokens = self.patch_embed(x) 

        
        B = tokens.shape[0]
        cls = self.cls_token.expand(B, -1, -1)
        tokens = torch.cat([cls, tokens], dim=1)  

      
        tokens = self.pos_embed(tokens)

        features = []
        depth = len(self.blocks)
        checkpoints = [depth // 4, depth // 2, 3 * depth // 4, depth]

        for i, block in enumerate(self.blocks):
            tokens = block(tokens)
            if (i + 1) in checkpoints:
                feat = self.norm(tokens[:, 1:, :]) 
                features.append(feat)

        return features  

    def forward(self, x: torch.Tensor) -> List[torch.Tensor]:
        return self.forward_features(x)




class ConvBnRelu(nn.Sequential):
    def __init__(self, in_ch: int, out_ch: int, kernel: int = 3, padding: int = 1):
        super().__init__(
            nn.Conv2d(in_ch, out_ch, kernel, padding=padding, bias=False),
            nn.BatchNorm2d(out_ch),
            nn.ReLU(inplace=True),
        )


class FPN(nn.Module):
    

    def __init__(self, in_channels: List[int], out_channels: int = 256):
        super().__init__()
        self.lateral = nn.ModuleList([
            nn.Conv2d(c, out_channels, 1) for c in in_channels
        ])
        self.output = nn.ModuleList([
            ConvBnRelu(out_channels, out_channels) for _ in in_channels
        ])

    def forward(self, features: List[torch.Tensor]) -> List[torch.Tensor]:
       
        laterals = [l(f) for l, f in zip(self.lateral, features)]

        for i in range(len(laterals) - 1, 0, -1):
            target_size = laterals[i - 1].shape[-2:]
            laterals[i - 1] = laterals[i - 1] + F.interpolate(
                laterals[i], size=target_size, mode="bilinear", align_corners=False
            )

        return [out(l) for out, l in zip(self.output, laterals)]


class UperNetHead(nn.Module):


    def __init__(
        self,
        embed_dim:    int = 768,
        channels:     int = 256,
        num_classes:  int = 2,
        img_size:     int = 224,
        patch_size:   int = 16,
        dropout:      float = 0.1,
    ):
        super().__init__()
        self.patch_size = patch_size
        self.grid_size  = img_size // patch_size  

       
        self.fpn = FPN(
            in_channels=[embed_dim] * 4,
            out_channels=channels,
        )

     
        self.fuse = ConvBnRelu(channels * 4, channels)
        self.drop = nn.Dropout2d(dropout)
        self.cls  = nn.Conv2d(channels, num_classes, 1)

    def _reshape_features(self, feat: torch.Tensor, H: int, W: int) -> torch.Tensor:
        """Reshape (B, N, D) → (B, D, H, W)."""
        B, N, D = feat.shape
        h = w = int(N ** 0.5)
        feat = feat.reshape(B, h, w, D).permute(0, 3, 1, 2)
        return F.interpolate(feat, size=(H, W), mode="bilinear", align_corners=False)

    def forward(
        self, features: List[torch.Tensor], out_size: Tuple[int, int]
    ) -> torch.Tensor:

       
        grid = self.grid_size
        spatial = [self._reshape_features(f, grid, grid) for f in features]

       
        spatial = self.fpn(spatial)

       
        target_h = spatial[0].shape[-2]
        fused = torch.cat(
            [F.interpolate(s, size=(target_h, target_h),
                           mode="bilinear", align_corners=False)
             for s in spatial],
            dim=1
        )

        x = self.fuse(fused)
        x = self.drop(x)
        x = self.cls(x)

       
        x = F.interpolate(x, size=out_size, mode="bilinear", align_corners=False)
        return x



class PrithviFloodModel(nn.Module):


    def __init__(
        self,
        img_size:    int = 224,
        patch_size:  int = 16,
        num_frames:  int = 1,
        in_channels: int = 6,
        embed_dim:   int = 768,
        depth:       int = 12,
        num_heads:   int = 12,
        mlp_ratio:   float = 4.0,
        channels:    int = 256,
        num_classes: int = 2,
        dropout:     float = 0.1,
    ):
        super().__init__()

        self.encoder = PrithviEncoder(
            img_size=img_size, patch_size=patch_size,
            num_frames=num_frames, in_channels=in_channels,
            embed_dim=embed_dim, depth=depth,
            num_heads=num_heads, mlp_ratio=mlp_ratio,
        )

        self.head = UperNetHead(
            embed_dim=embed_dim,
            channels=channels,
            num_classes=num_classes,
            img_size=img_size,
            patch_size=patch_size,
            dropout=dropout,
        )

        self.img_size = img_size

    @classmethod
    def from_pretrained(
        cls,
        checkpoint_path: str,
        num_classes: int = 2,
        img_size: int = 224,
        in_channels: int = 6,
        **kwargs,
    ) -> "PrithviFloodModel":
 
        model = cls(
            img_size=img_size,
            in_channels=in_channels,
            num_classes=num_classes,
            **kwargs,
        )
        model.encoder.load_pretrained(checkpoint_path)
        return model

    @classmethod
    def from_huggingface(
        cls,
        repo_id: str = "ibm-nasa-geospatial/Prithvi-EO-1.0-100M",
        num_classes: int = 2,
        cache_dir: Optional[str] = None,
        **kwargs,
    ) -> "PrithviFloodModel":
        """
        Download Prithvi weights from HuggingFace and build model.
        Requires: pip install huggingface_hub
        """
        try:
            from huggingface_hub import hf_hub_download
        except ImportError:
            raise ImportError("pip install huggingface_hub")

        print(f"  Downloading Prithvi-100M weights from {repo_id}...")
        ckpt_path = hf_hub_download(
            repo_id=repo_id,
            filename="Prithvi_100M.pt",
            cache_dir=cache_dir,
        )
        print(f"  Weights saved to: {ckpt_path}")
        return cls.from_pretrained(ckpt_path, num_classes=num_classes, **kwargs)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            x: (B, 6, H, W) — Sentinel-2 image (normalized)
        Returns:
            logits: (B, num_classes, H, W)
        """
        out_size = (x.shape[-2], x.shape[-1])


        if x.shape[-2] != self.img_size or x.shape[-1] != self.img_size:
            x_resized = F.interpolate(
                x, size=(self.img_size, self.img_size),
                mode="bilinear", align_corners=False
            )
        else:
            x_resized = x

        features = self.encoder(x_resized)    
        logits   = self.head(features, out_size) 

        return logits
