"""Glacier AI Studio · ML 推理内核。

严格复刻 D:\\Work\\Glacier-Debris-Segmentor 的推理流程：
- 模型：UNetPPDeep(block='none')（原 UNetPP.py 的 forward 有通道 bug，勿用）
- 归一化：MEAN/STD 来自原仓库 utils/augment.py，推理 clip[-3,3]
- 滑窗：256x256 / stride128 / Hanning 加权 / 3 路 TTA
- 后处理：8 阶段，RGI 约束改为可选
"""
from .inference import InferenceService
from .config import BAND_NAMES, GLOBAL_MEAN, GLOBAL_STD

__all__ = ["InferenceService", "BAND_NAMES", "GLOBAL_MEAN", "GLOBAL_STD"]
