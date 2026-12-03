# Glacier AI Studio · 冰川表碛智能解译工作台

> 面向高亚洲冰川的**裸冰 / 表碛**语义分割工作台：全球影像框选 → GEE 自动取数 → UNet++ 推理 → 8 阶段后处理 → 专题分析 / 双时相变化 / 精度核验 / 报告导出，全链路可复现。

![演示](docs/images/demo.gif)

> 动图较大，若加载慢可直接下载 [高质量 MP4](docs/images/demo.mp4)。

---

## 功能特性

- **全球影像框选**：进入即是真实全球卫星影像（ESRI World Imagery），支持矩形 / 多边形选区，不预置固定研究区。
- **GEE 自动取数**：按框选范围自动检索 Sentinel-2 光学 + DEM 地形，输出 8 波段融合影像（云量逐级放宽、邻近年补充）。
- **可复现推理**：256 滑窗 / 50% 重叠 / Hanning 概率融合 / 3 路 TTA / 8 阶段后处理 / RGI 缓冲区软约束。
- **真实面积口径**：纬度带球面积分 + 等积投影（EPSG:6933）交叉验证，不用"像元数 × 固定面积"。
- **专题分析**：分类构成、高程 / 坡度分带、Hypsometry 高程—面积曲线、模型不确定性（归一化熵）。
- **双时相变化监测**：3×3 转移矩阵（行=T1、列=T2）、变化斑块（连通域 + 面积对账）、两期影像卷帘对比。
- **精度核验**：分层随机抽样、并排影像/预测目视判读、混淆矩阵、OA / Kappa、**面积加权 OA**、跨成果样本库。
- **成果导出**：GeoTIFF / CSV / GeoJSON / PDF 报告（报告文字**可选中、可搜索**）。

## 界面

| 智能解译（框选 + 分类） | 专题分析（分带 / Hypsometry / 不确定性） |
|---|---|
| ![](docs/images/workbench.png) | ![](docs/images/analysis.png) |

| 监测总览（大屏） | 精度核验（分层抽样 + 加权 OA） |
|---|---|
| ![](docs/images/dashboard.png) | ![](docs/images/check.png) |

> 更多截图：`docs/images/`（results / tasks / change）。

## 架构

```
浏览器 (MapLibre GL + ECharts + 原生 JS)
        │  REST / 瓦片
        ▼
FastAPI (app/main.py) ── SQLite (data/glacier.db)
        │
        ├─ worker 后台队列 ── GEE 融合取数 (earthengine-api)
        │                      └─ 下载 8 波段 GeoTIFF
        ├─ 推理内核 (PyTorch UNet++) ── 滑窗 + TTA + 概率融合
        ├─ 后处理 (8 阶段 + RGI 软约束)
        ├─ 统计 (纬度带积分 / 等积重投影)
        └─ 导出 (瓦片 / GeoTIFF / CSV / GeoJSON / PDF)
```

## 技术栈

- 后端：Python 3.10、FastAPI、Uvicorn、SQLite
- 遥感 / GIS：rasterio、geopandas、shapely、pyproj、earthengine-api
- 深度学习：PyTorch、UNet++（8 波段输入）
- 前端：MapLibre GL JS、ECharts、原生 HTML/CSS/JS
- 报告：matplotlib（PDF，TrueType 子集 → 文字可选）

## 快速开始

### 1. 环境

```bash
conda create -n glacier python=3.10 -y
conda activate glacier
pip install -r requirements.txt
# 按显卡安装 torch（示例 CUDA 11.8）
pip install torch==2.5.1 --index-url https://download.pytorch.org/whl/cu118
```

### 2. 配置权重与 RGI

仓库**不包含模型权重和冰川编目数据**（体积大 / 有各自许可）。默认 profile 为 `8band`（Sentinel-2 B2/B3/B4/B8/B11 + DEM/slope/demdiff）。

用环境变量指向你本地的权重与 RGI 目录：

```bash
# Windows PowerShell
$env:GLACIER_CKPT = "D:\models\model_best_optical+topo.pth"
$env:GLACIER_RGI_DIR = "D:\Glacier_Image\shp_region"
```

```bash
# Linux / macOS
export GLACIER_CKPT=/data/models/model_best_optical+topo.pth
export GLACIER_RGI_DIR=/data/rgi/shp_region
```

- `GLACIER_CKPT`：当前 profile 的 `.pth` 权重（不设置则用 `app/ml/config.py` 内默认路径）。
- `GLACIER_RGI_DIR`：RGI 1000m 缓冲区 shp 目录（文件名见 `app/ml/config.py` 的 `RGI_SHP_FILES`）。缺失时后处理会跳过 RGI 软约束并记录日志。
- 还可用 `GLACIER_REPO_DIR` / `GLACIER_TRAIN_DIR` 覆盖其他默认路径。

### 3. 配置 GEE

```bash
cp configs/gee.example.yaml configs/gee.yaml
```

编辑 `configs/gee.yaml`：`auth_mode`（个人凭证 / 服务账号）、`project_id`、`proxy`（国内直连通常需要）。该文件已被 `.gitignore` 排除，**不会提交**。

### 4. 启动

```bash
# 推荐：预检 → 起服务 → 自动开浏览器
python scripts/start_demo.py

# 或手动
python -m uvicorn app.main:app --host 127.0.0.1 --port 8011
```

打开 <http://127.0.0.1:8011>。模型预热约 20–40 秒，控制台出现 `模型预热完成` 后再操作。

> Windows 也可双击 `start_demo.bat`（如 Python 路径不同，请修改文件顶部的 `PY`）。

## 模型与数据说明

| 项 | 说明 |
|---|---|
| 输入 | 8 波段：`B2 B3 B4 B8 B11 dem slope demdiff`（顺序严格固定） |
| 输出 | 3 类：0 背景 / 1 裸冰 / 2 表碛 |
| 训练口径 | 论文验证集 mIoU ≈ 0.89；平台记录权重 SHA256，结果可追溯 |
| 16 波段 | 代码保留 `16band` profile（增加 SAR / LST / 指数），需在 `app/ml/config.py` 切换并配置对应权重 |
| 单次范围 | 单边 ≤ 8192 像元；GEE 直取约 8×8 km（可分区/分块） |
| GEE 波段顺序 | 与训练侧一致，见 `app/gee_fusion.py` 顶部注释与 `BAND_ORDER` |

## 关键设计与取舍

- **面积**：逐行纬度带球面积分，并用等积投影复核（示例成果两者差 ~0.16%）；不把"像元数 × 100 m²"当面积。
- **RGI 软约束**：仅对低置信度像元做缓冲区内/外差异化阈值，**不硬裁**冰川范围；选不到缓冲区时降级为纯阈值 + 连通域，并在结果中记录 `rgi_used`。
- **不确定性**：归一化香农熵 `U = H / log3`，用于定位人工复核优先区；**熵不等于错误率**，也不替代精度核验。
- **精度**：OA / Kappa 为样本口径；同时给出按类别面积加权的 OA，更接近整图精度。样本量小（如 < 50）只用于验证流程，不下精度结论。
- **单时相快照**：季节性积雪、云影会显著影响裸冰/背景边界，绝对精度受成像条件制约；跨期比较需确认口径一致。

## 测试

测试为可独立运行的脚本（非 pytest 用例）：

```bash
python scripts/test_area_consistency.py   # 面积口径
python scripts/test_change.py             # 变化矩阵守恒
python scripts/test_crop_edge.py          # 框选尺寸/地理参考/上限
python scripts/test_uncertainty.py        # 不确定性
python scripts/test_report.py             # PDF 报告
python scripts/check_integrity.py         # 数据完整性（错误/警告）
```

> `test_crop_edge.py` / 推理类脚本会**进程内加载模型**，请先停止正在运行的服务，避免 4GB 显存下重复加载。

## 目录结构

```
app/
  main.py            FastAPI 路由（结果/瓦片/变化/精度/报告）
  worker.py          后台任务（GEE 取数 → 推理 → 统计入库）
  gee_fusion.py      GEE 8/16 波段融合与下载
  ml/                配置、UNet++、推理、后处理
  stats/             面积与分区统计
  change.py          双时相变化矩阵
  change_patches.py  变化斑块（连通域）
  uncertainty.py     熵地图与统计
  report.py          PDF 报告
web/                 前端页面（workbench/analysis/change/check/...）
scripts/             启动、预检、测试、审计
configs/             gee.example.yaml（gee.yaml 不入库）
docs/images/         README 截图与演示动图
data/                运行数据（db/上传/成果，均不入库）
```

## 局限与后续

- 仓库不含训练数据与权重；面试/演示环境需自备权重与 RGI 数据。
- 多期（>2 期）时间序列尚未实现；当前为单期 + 双时相。
- 行政区检索依赖 `data/regions_index.json`（可由 `scripts/build_region_index.py` 生成）。
- 大范围区域需分块解译（单边 8192 像元上限）。

## License

代码采用 [MIT](LICENSE)。训练数据、模型权重、RGI 冰川编目与第三方影像不随仓库分发，遵循各自许可。
