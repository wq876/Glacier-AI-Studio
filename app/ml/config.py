# -*- coding: utf-8 -*-
"""所有关键参数集中配置，禁止散落在代码中。

来源标注：均逐行取自 D:\\Work\\Glacier-Debris-Segmentor
- 波段顺序：GEE-Feature_Extraction.js:75-79 + configs/*.yaml + utils/augment.py 三处一致
- MEAN/STD：utils/augment.py:9-17（训练侧），postprocess.py:56-61（推理侧）数值一致
- 推理常量：tools/postprocess.py:37-54
"""
from pathlib import Path
import os

import numpy as np

# ============ 数据源路径 ============
# 可用环境变量覆盖，便于在其他机器/目录运行（代码不绑定本机盘符）：
#   GLACIER_REPO_DIR   原训练仓库目录（16band 权重默认在此）
#   GLACIER_TRAIN_DIR  训练数据目录
#   GLACIER_CKPT       当前 profile 的权重文件（最高优先级）
#   GLACIER_RGI_DIR    RGI 冰川编目缓冲区 shp 目录
REPO_DIR = Path(os.environ.get("GLACIER_REPO_DIR", r"D:\Work\Glacier-Debris-Segmentor"))
TRAIN_DIR = Path(os.environ.get("GLACIER_TRAIN_DIR", r"F:\16Bands\TRAIN"))

# ============ 模型方案（profile）============
# 8band  = 光学+地形（论文 Table 6: mIoU 0.8927），GEE 只需 S2+DEM，
#          不需要 Landsat(GLO30 除外)/Sentinel-1/GLCM，导出与计算大幅加速
# 16band = 全波段（mIoU 0.8986），需 4 个数据源
MODEL_PROFILE = os.environ.get("GLACIER_MODEL_PROFILE", "8band")
if MODEL_PROFILE not in ("8band", "16band"):
    raise ValueError("GLACIER_MODEL_PROFILE 只能是 8band 或 16band")

_BAND16 = [
    "B2", "B3", "B4", "B8", "B11", "MSK_SNWPRB", "glcm",
    "min_ndsi", "ndvi", "ndwi", "lst", "dem", "slope", "demdiff",
    "s1_vv", "s1_vh",
]
_MEAN16 = np.array([
    2479.33, 2739.51, 2898.89, 2929.60, 2037.58, 17.95, 5864.21,
    -0.123, 0.024, -0.067, 9.60, 4309.32, 26.27, -4.575, -8.57, -16.28,
], dtype=np.float32)
_STD16 = np.array([
    2193.98, 2123.02, 2064.83, 1806.52, 1214.39, 35.21, 3478.34,
    0.399, 0.078, 0.105, 10.01, 682.01, 15.23, 15.68, 6.77, 6.03,
], dtype=np.float32)

_PROFILES = {
    "8band": {
        "desc": "光学+地形",
        "ckpt": Path(r"F:\16Bands\TRAIN\消融实验波段\model_best_optical+topo.pth"),
        "bands": ["B2", "B3", "B4", "B8", "B11", "dem", "slope", "demdiff"],
        "src_idx16": [0, 1, 2, 3, 4, 11, 12, 13],
        "mIoU": 0.8927,
    },
    "16band": {
        "desc": "全波段",
        "ckpt": REPO_DIR / "ckpt" / "UNetPP_none" / "model_best.pth",
        "bands": list(_BAND16),
        "src_idx16": list(range(16)),
        "mIoU": 0.8986,
    },
}

_PROFILE = _PROFILES[MODEL_PROFILE]

# ============ 波段定义（顺序严格固定，由 profile 决定）============
BAND_NAMES = _PROFILE["bands"]
IN_CHANNELS = len(BAND_NAMES)
SRC_IDX16 = _PROFILE["src_idx16"]      # 从 16 波段源影像取哪些通道
MODEL_MIOU = _PROFILE["mIoU"]
MODEL_DESC = _PROFILE["desc"]
# 允许用环境变量指向任意位置的权重（不绑定本机 F/D 盘）
CKPT_PATH = Path(os.environ.get("GLACIER_CKPT", str(_PROFILE["ckpt"])))

NUM_CLASSES = 3
CLASS_NAMES = {0: "Background", 1: "Bare Ice", 2: "Supraglacial Debris"}
CLASS_COLORS = {0: (0, 0, 0, 0), 1: (56, 189, 248, 255), 2: (251, 146, 60, 255)}

# ============ 归一化（按 profile 从 16 维取子集）============
GLOBAL_MEAN = _MEAN16[SRC_IDX16].reshape(IN_CHANNELS, 1, 1)
GLOBAL_STD = _STD16[SRC_IDX16].reshape(IN_CHANNELS, 1, 1)

# RGI 1000m 缓冲区（覆盖高亚洲，3 个 shp）
RGI_DIR = Path(os.environ.get("GLACIER_RGI_DIR", r"D:\Glacier_Image\shp_region"))
RGI_SHP_FILES = [
    RGI_DIR / "14RGI_SouthAsiaWest_1000m_Buffer.shp",
    RGI_DIR / "15RGI_SouthAsiaEast_1000m_Buffer.shp",
    RGI_DIR / "RGI_CentralAsia_1000m_Buffer.shp",
]

# 注意：训练侧 utils/augment.py:26 用 np.clip(img,-5,5)，推理侧 postprocess.py:503 用 -3,3。
# 本平台按推理侧 -3,3 实现（与原推理脚本一致）。差异已记录在设计文档 C5。
CLIP_MIN, CLIP_MAX = -3.0, 3.0

# ============ 滑窗推理 ============
INPUT_SIZE = 256
STRIDE = 128
TTA_WEIGHTS = (0.5, 0.25, 0.25)  # 原图 / 水平翻转 / 垂直翻转

# ============ 后处理阈值（postprocess.py:42-54） ============
ICE_MIN_PIXELS = 100
ICE_MIN_PIXELS_OUTSIDE = 120
DEBRIS_MIN_ISOLATED = 200
DEBRIS_CONF_THRESH = 0.6
ICE_CONF_THRESH = 0.6
RGI_CONF_THRESH_OUTSIDE = 0.9
GAP_MAX_PIXELS = 5000
GAP_ICE_RATIO = 0.03
GAP_DEBRIS_RATIO = 0.08
GAP_SLOPE_MAX = 16.0
DEBRIS_SLOPE_MAX = 50.0
DEBRIS_ELEV_MAX = 6000.0
MORPH_CONF_THRESH = 0.35
HOLE_MAX_PIXELS = 100
EDGE_CROP = 32  # 历史语义：滑窗边缘裁剪量。现已不参与裁剪（padding 保证覆盖），
                # 仅保留供 CROP_MARGIN 注释与旧成果对照
# 方案 B 的预留外扩像素数。当前采用方案 A：直接推理框选范围，不向内裁边。
CROP_MARGIN = 64
# 单次解译区域上限。8192×8192 ≈ 80km×80km（10m），16 波段约 4GB，
# GTX1650 推理约 5–6 分钟、内存约 1.1GB。超出请分块或用行政区分区解译。
MAX_REGION_SIDE = 8192
MAX_REGION_PIXELS = MAX_REGION_SIDE * MAX_REGION_SIDE

# 波段索引（0-based，与 BAND_NAMES 对应）
IDX_DEM = BAND_NAMES.index("dem")        # 8band→5, 16band→11
IDX_SLOPE = BAND_NAMES.index("slope")    # 8band→6, 16band→12
