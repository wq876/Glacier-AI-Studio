# -*- coding: utf-8 -*-
"""模型定义：从原仓库 models/UNetPP.py + UNetPP_deep.py 原样移植。

⚠️ 重要：原 `models/UNetPP.py:50` 写成 `return self.main_head(x), self.edge_head(x03)`，
把 16 通道原始输入喂给 64 通道的 main_head，实测必报通道错误。
本模块只提供 UNetPPDeep(block='none')，其 forward 返回 main_head(x03)，
且 state_dict 与原权重 100% strict 兼容（实测 124 keys all matched）。
"""
import torch
import torch.nn as nn


def conv_block(in_ch, out_ch):
    return nn.Sequential(
        nn.Conv2d(in_ch, out_ch, 3, 1, 1, bias=False),
        nn.BatchNorm2d(out_ch),
        nn.GELU(),
        nn.Conv2d(out_ch, out_ch, 3, 1, 1, bias=False),
        nn.BatchNorm2d(out_ch),
        nn.GELU(),
    )


class UNetPPDeep(nn.Module):
    """UNet++ 修复版。block='none' 即论文原结构；其他 block 为 P2 扩展预留。"""

    def __init__(self, in_ch=16, num_classes=3, block="none", block_positions=None):
        super().__init__()
        nb = [64, 128, 256, 512]
        self.up = nn.Upsample(scale_factor=2, mode="bilinear", align_corners=False)
        self.pool = nn.MaxPool2d(2)
        self.c00 = conv_block(in_ch, nb[0])
        self.c10 = conv_block(nb[0], nb[1])
        self.c20 = conv_block(nb[1], nb[2])
        self.c30 = conv_block(nb[2], nb[3])
        self.c01 = conv_block(nb[0] + nb[1], nb[0])
        self.c11 = conv_block(nb[1] + nb[2], nb[1])
        self.c21 = conv_block(nb[2] + nb[3], nb[2])
        self.c02 = conv_block(nb[0] * 2 + nb[1], nb[0])
        self.c12 = conv_block(nb[1] * 2 + nb[2], nb[1])
        self.c03 = conv_block(nb[0] * 3 + nb[1], nb[0])
        self.main_head = nn.Conv2d(nb[0], num_classes, 1)
        self.edge_head = nn.Conv2d(nb[0], 1, 1)
        # 空 ModuleDict，保证 block='none' 时 state_dict 与原权重严格一致
        self.blocks = nn.ModuleDict()
        self.reconv = nn.ModuleDict()

    def forward(self, x, y=None):
        x00 = self.c00(x)
        x10 = self.c10(self.pool(x00))
        x01 = self.c01(torch.cat([x00, self.up(x10)], dim=1).contiguous())
        x20 = self.c20(self.pool(x10))
        x11 = self.c11(torch.cat([x10, self.up(x20)], dim=1).contiguous())
        x02 = self.c02(torch.cat([x00, x01, self.up(x11)], dim=1).contiguous())
        x30 = self.c30(self.pool(x20))
        x21 = self.c21(torch.cat([x20, self.up(x30)], dim=1).contiguous())
        x12 = self.c12(torch.cat([x10, x11, self.up(x21)], dim=1).contiguous())
        x03 = self.c03(torch.cat([x00, x01, x02, self.up(x12)], dim=1).contiguous())
        return self.main_head(x03), self.edge_head(x03)


def load_model(ckpt_path, device=None, strict=True):
    """加载权重。兼容纯 state_dict / {'model':...} / {'model_state_dict':...}。"""
    if device is None:
        device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    ckpt = torch.load(str(ckpt_path), map_location=device, weights_only=False)
    sd = ckpt.get("model", ckpt.get("model_state_dict", ckpt)) if isinstance(ckpt, dict) else ckpt
    # 以权重首层通道数为准（避免配置与权重不一致时静默出错）
    in_ch = None
    for k, v in sd.items():
        if k.endswith("weight") and hasattr(v, "dim") and v.dim() == 4:
            in_ch = int(v.shape[1])
            break
    if in_ch is None:
        from . import config as C
        in_ch = C.IN_CHANNELS
    model = UNetPPDeep(in_ch, 3, block="none")
    model.load_state_dict(sd, strict=strict)
    model.to(device).eval()
    return model, device
