# -*- coding: utf-8 -*-
"""冰川专题监测报告（PDF）：模板化生成，所有数字来自数据库/统计计算。

设计原则（与测试对应）：
1. 报告不硬编码任何面积、精度或模型指标——全部经 collect_report_data 采集；
2. 历史成果缺少 meta 时降级显示"未记录"，不编造；
3. 精度核验按实际样本量如实呈现，不当成精度结论；
4. 明确写出方法、口径与局限（类别转换≠物理变化、熵≠错误率等）。
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import numpy as np
import rasterio

from . import db
from .ml import config as C

RESULTS_DIR = Path(__file__).resolve().parents[1] / "data" / "reports"

# 与 main.ZONAL_ZONES 保持一致（延迟导入避免循环）
BAND_CN = {"elevation": "高程", "slope": "坡度"}


# 报告统一使用 Arial Unicode MS（真 TrueType：中文 + 符号 ²/→/≥/– 全覆盖）。
# 用 pdf.fonttype=42 让 PDF 内嵌 TrueType 子集，报告文字可选中/可搜索/可复制。
_CN_FONT_PATH = r"C:\Windows\Fonts\ARIALUNI.TTF"
_CN_FONT_NAME = None


def _cn_font():
    """注册中文字体并设为默认；PDF 文本保留文本层（非位图）。"""
    global _CN_FONT_NAME
    import matplotlib
    from matplotlib import font_manager
    try:
        font_manager.fontManager.addfont(_CN_FONT_PATH)
        _CN_FONT_NAME = font_manager.FontProperties(fname=_CN_FONT_PATH).get_name()
    except Exception:
        _CN_FONT_NAME = "SimHei"
    matplotlib.rcParams["pdf.fonttype"] = 42      # TrueType 子集 → 文字可选
    matplotlib.rcParams["ps.fonttype"] = 42
    matplotlib.rcParams["font.family"] = [_CN_FONT_NAME, "SimHei", "DejaVu Sans"]
    matplotlib.rcParams["axes.unicode_minus"] = False


def _zonal(rid, kind):
    """高程/坡度分区统计（与 API 同口径，复用 stats.zonal_stats）。"""
    import uuid as _uuid

    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import from_bounds

    from .stats import zonal_stats
    from .main import ZONAL_ZONES          # 延迟导入，避免循环依赖

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    r = dict(row)
    t = db.get_task(r["task_id"])
    img = db.get_imagery(t["imagery_id"]) if t else None
    if not img or not img.get("path") or not Path(img["path"]).exists():
        return None
    idx_local = C.IDX_DEM if kind == "elevation" else C.IDX_SLOPE
    tmp = Path(r["class_tif"]).parent / f"_rep_{rid}_{kind}_{_uuid.uuid4().hex[:6]}.tif"
    try:
        with rasterio.open(r["class_tif"]) as cs:
            H, W = cs.height, cs.width
            dst_t, dst_crs, prof = cs.transform, cs.crs, cs.profile.copy()
            with rasterio.open(img["path"]) as src:
                if src.count == C.IN_CHANNELS:
                    idx = idx_local + 1
                elif src.count >= 16:
                    idx = C.SRC_IDX16[idx_local] + 1
                else:
                    return None
                wb = transform_bounds(str(dst_crs), str(src.crs), *cs.bounds)
                win = from_bounds(*wb, transform=src.transform)
                arr = src.read(idx, window=win).astype(np.float32)
                src_t, src_crs = src.window_transform(win), src.crs
            dst = np.full((H, W), np.nan, dtype=np.float32)
            reproject(arr, dst, src_transform=src_t, src_crs=src_crs,
                      dst_transform=dst_t, dst_crs=dst_crs,
                      resampling=Resampling.bilinear)
            prof.update(count=1, dtype="float32", nodata=np.nan, compress="deflate")
            with rasterio.open(tmp, "w", **prof) as d:
                d.write(dst, 1)
        return zonal_stats(r["class_tif"], str(tmp), ZONAL_ZONES[kind])
    except Exception:
        return None
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


def collect_report_data(rid):
    """采集报告所需的全部事实（不产生任何估算值）。"""
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
        if not row:
            raise ValueError("成果不存在")
        r = dict(row)
        stats = {x["metric"]: x["value"] for x in
                 conn.execute("SELECT metric, value FROM stat WHERE result_id=?", (rid,))}
    task = db.get_task(r["task_id"]) or {}
    img = db.get_imagery(task["imagery_id"]) if task.get("imagery_id") else None
    meta = {}
    if r.get("meta_json"):
        try:
            meta = json.loads(r["meta_json"])
        except Exception:
            meta = {}
    model = meta.get("model") or {}
    quality = meta.get("quality") or {}
    acc = meta.get("accuracy") or {}

    data = {
        "result_id": rid,
        "task_id": r["task_id"],
        "task_name": task.get("name"),
        "task_type": task.get("type"),
        "created_at": r["created_at"],
        "generated_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
        "imagery": {
            "id": img["id"] if img else None,
            "name": img["name"] if img else None,
            "crs": img["crs"] if img else None,
            "size": f"{img['width']}×{img['height']}" if img else None,
            "bands": img["band_count"] if img else None,
            "resolution": img["resolution"] if img else None,
            "capture_date": img["capture_date"] if img else None,
        },
        "model_profile": r.get("model_profile") or meta.get("model", {}).get("profile"),
        "model_name": model.get("name") or "UNet++",
        "model_miou": model.get("mIoU"),
        "model_sha": model.get("weight_sha256"),
        "bands": (meta.get("input") or {}).get("bands"),
        "params": meta.get("params") or {},
        "quality_verdict": quality.get("verdict"),
        "quality_checks": quality.get("checks") or [],
        "area_method": meta.get("area_method") or "latitude_band_sphere_integral",
        "areas": {k: stats.get(k) for k in
                  ("glacier_area_km2", "bare_ice_area_km2", "debris_area_km2",
                   "debris_ratio")},
        "rel_diff_pct": stats.get("rel_diff_pct"),
        "class_tif": r.get("class_tif"),
        "change_tif": r.get("change_tif"),
        "accuracy": acc or None,
        "zonal_elevation": _zonal(rid, "elevation"),
        "zonal_slope": _zonal(rid, "slope"),
        "uncertainty": _uncertainty(task["id"]) if task.get("id") else None,
    }
    if r.get("change_tif"):
        data["change"] = _change_summary(rid, r["change_tif"])
    return data


def _uncertainty(task_id):
    """不确定性统计（无概率栅格的历史成果返回 None）。"""
    from . import uncertainty as UN
    p = UN.prob_path_for(task_id)
    if not p.exists():
        return None
    try:
        return UN.stats(p)
    except Exception:
        return None


def _change_summary(rid, change_tif):
    """变化矩阵 + 斑块概况（供报告的变化章节）。"""
    from . import change_patches as CP
    extra = db.get_stat_extra(rid, "change_matrix_json")
    out = {"matrix": None, "labels": None, "patch_count": None, "patch_top": []}
    if extra:
        out["matrix"] = extra.get("matrix")
        out["labels"] = extra.get("matrix_labels")
        out["areas"] = {k: v for k, v in extra.items()
                        if k not in ("matrix", "matrix_labels", "pixel_counts",
                                     "change_labels", "years_t1", "years_t2",
                                     "year_t1", "year_t2")}
    try:
        p = CP.extract_patches(change_tif, min_pixels=9)
        out["patch_count"] = len(p["patches"])
        out["patch_top"] = p["patches"][:10]
        out["by_type"] = p["by_type"]
    except Exception:
        pass
    return out


# ---------------------------------------------------------------- 绘图
def _page_cover(d):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.5, 0.88, "冰川表碛智能解译 · 专题监测报告", ha="center", fontsize=20)
    fig.text(0.5, 0.84, "Glacier AI Studio", ha="center", fontsize=11, color="#666")
    a = d["areas"]
    lines = [
        ("成果编号", f"result #{d['result_id']}　任务 #{d['task_id']}"),
        ("监测任务", str(d["task_name"] or "—")),
        ("影像", f"#{d['imagery']['id']} {d['imagery']['name']}（{d['imagery']['size']}，"
                 f"{d['imagery']['bands']} 波段）" if d["imagery"]["id"] else "—"),
        ("坐标系", str(d["imagery"]["crs"] or "—")),
        ("冰川面积", f"{a['glacier_area_km2']:.4f} km²" if a["glacier_area_km2"] else "—"),
        ("裸冰面积", f"{a['bare_ice_area_km2']:.4f} km²" if a["bare_ice_area_km2"] else "—"),
        ("表碛面积", f"{a['debris_area_km2']:.4f} km²" if a["debris_area_km2"] else "—"),
        ("表碛覆盖率", f"{a['debris_ratio']*100:.2f}%" if a["debris_ratio"] is not None else "—"),
        ("模型", f"{d['model_name']} · {d['model_profile'] or '未记录'}"
                 + (f"（mIoU {d['model_miou']}）" if d["model_miou"] else "")),
        ("权重指纹", (d["model_sha"][:32] + "…") if d["model_sha"] else "未记录"),
        ("质量检查", d["quality_verdict"] or "未记录"),
        ("面积口径", "纬度带球面积分" + (f"（等积投影交叉验证差 {d['rel_diff_pct']}%）"
                                  if d["rel_diff_pct"] is not None else "")),
        ("生成时间", d["generated_at"]),
    ]
    y = 0.74
    for k, v in lines:
        fig.text(0.12, y, k, fontsize=10, color="#555")
        fig.text(0.32, y, str(v), fontsize=10)
        y -= 0.042
    fig.text(0.12, 0.12,
             "本报告由平台自动生成，全部数值来自该成果的数据库统计，未做人工修改。\n"
             "方法、口径与局限性见末页。",
             fontsize=8.5, color="#777")
    return fig


def _page_map(d):
    import matplotlib.pyplot as plt
    from matplotlib.colors import ListedColormap
    path = d.get("class_tif")
    if not path or not Path(path).exists():
        return
    with rasterio.open(path) as src:
        arr = src.read(1)
        b = src.bounds
    # CLASS_COLORS 是 (r,g,b,a) 元组；需逐通道归一化（tuple/255 会报 TypeError）
    def _rgb(c):
        return tuple(v / 255.0 for v in c[:3])
    colors = ["#1b222c", _rgb(C.CLASS_COLORS[1]), _rgb(C.CLASS_COLORS[2]),
              (0.25, 0.25, 0.28)]
    cmap = ListedColormap(colors)
    fig, ax = plt.subplots(figsize=(8.27, 8.0))
    ax.imshow(np.clip(arr, 0, 3), cmap=cmap, vmin=0, vmax=3, interpolation="nearest")
    ax.set_title("分类结果图（0 背景 / 1 裸冰 / 2 表碛）", fontsize=12)
    ax.set_xticks([]); ax.set_yticks([])
    a = d["areas"]
    ax.set_xlabel(f"范围 {b.left:.4f}, {b.bottom:.4f} – {b.right:.4f}, {b.top:.4f}　"
                  f"冰川 {a['glacier_area_km2']:.3f} km²　表碛率 "
                  f"{(a['debris_ratio'] or 0)*100:.1f}%", fontsize=9)
    return fig


def _page_area(d):
    import matplotlib.pyplot as plt
    a = d["areas"]
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.27, 5.2),
                                   gridspec_kw={"width_ratios": [1, 1.15]})
    vals = [a["bare_ice_area_km2"], a["debris_area_km2"]]
    if all(v is not None for v in vals):
        ax1.pie(vals, labels=["裸冰", "表碛"], colors=["#38bdf8", "#fb923c"],
                autopct=lambda p: f"{p:.1f}%", startangle=90,
                textprops={"fontsize": 10})
        ax1.set_title("面积构成", fontsize=12)
    else:
        ax1.axis("off"); ax1.text(0.5, 0.5, "无分类面积", ha="center")
    ax2.axis("off")
    rows = [["指标", "数值"],
            ["冰川面积", f"{a['glacier_area_km2']:.4f} km²"],
            ["裸冰面积", f"{a['bare_ice_area_km2']:.4f} km²"],
            ["表碛面积", f"{a['debris_area_km2']:.4f} km²"],
            ["表碛覆盖率", f"{(a['debris_ratio'] or 0)*100:.2f}%"],
            ["面积口径", "纬度带球面积分"],
            ["交叉验证差异", f"{d['rel_diff_pct']}%" if d["rel_diff_pct"] is not None else "—"]]
    t = ax2.table(cellText=rows[1:], colLabels=rows[0], loc="center", cellLoc="left")
    t.auto_set_font_size(False); t.set_fontsize(10); t.scale(1, 1.6)
    ax2.set_title("面积统计", fontsize=12)
    fig.suptitle("冰川面积统计", fontsize=13)
    return fig


def _page_zonal(d, key, title, unit):
    import matplotlib.pyplot as plt
    z = d.get(key)
    if not z:
        return
    xs = [f"{r['lower']}–{r['upper']}" for r in z]
    ice = [r["bare_ice_km2"] for r in z]
    deb = [r["debris_km2"] for r in z]
    rat = [r["debris_ratio"] * 100 for r in z]
    px = [r.get("pixel_count", 0) for r in z]
    fig, ax = plt.subplots(figsize=(8.27, 5.0))
    ax.bar(xs, ice, label="裸冰", color="#38bdf8")
    ax.bar(xs, deb, bottom=ice, label="表碛", color="#fb923c")
    ax.set_ylabel(f"面积 km²")
    ax.set_xlabel(f"{unit}" + ("（DEM 原生 30m，重采样至分类图网格）"
                               if key == "zonal_elevation" else ""), fontsize=9)
    ax.tick_params(axis="x", rotation=35, labelsize=9)
    ax2 = ax.twinx()
    ax2.plot(xs, rat, "o-", color="#22d3ee", label="表碛覆盖率")
    ax2.set_ylabel("表碛覆盖率 %", color="#22d3ee")
    ax2.tick_params(axis="y", colors="#22d3ee")
    small = [i for i, p in enumerate(px) if p < 1000]
    if small:
        ax2.plot([xs[i] for i in small], [rat[i] for i in small], "o",
                 markerfacecolor="none", markeredgecolor="#22d3ee",
                 markersize=9, markeredgewidth=1.2)
    ax.set_title(f"{title}分带统计（空心点 = 样本 <1000 像元，比率波动大）", fontsize=12)
    h1, l1 = ax.get_legend_handles_labels(); h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1 + h2, l1 + l2, loc="upper left", fontsize=9)
    return fig


def _page_change(d):
    import matplotlib.pyplot as plt
    ch = d.get("change")
    fig, axes = plt.subplots(1, 2, figsize=(8.27, 5.0),
                             gridspec_kw={"width_ratios": [1, 1.1]})
    if not ch or not ch.get("matrix"):
        for ax in axes:
            ax.axis("off")
        axes[0].text(0.5, 0.5, "本成果未做双时相变化监测", ha="center", fontsize=11)
    else:
        m = np.array(ch["matrix"], dtype=float)
        ax = axes[0]
        im = ax.imshow(m, cmap="YlOrRd")
        ax.set_xticks([0, 1, 2]); ax.set_xticklabels(["背景", "裸冰", "表碛"])
        ax.set_yticks([0, 1, 2]); ax.set_yticklabels(["背景", "裸冰", "表碛"])
        ax.set_xlabel("T2 类别"); ax.set_ylabel("T1 类别")
        for i in range(3):
            for j in range(3):
                ax.text(j, i, f"{m[i, j]:.2f}", ha="center", va="center",
                        fontsize=9, color="black")
        ax.set_title("转移矩阵（km²，行=T1）", fontsize=11)
        fig.colorbar(im, ax=ax, fraction=0.046)
        ax2 = axes[1]; ax2.axis("off")
        rows = [["类型", "面积 km²"]]
        for k, v in (ch.get("by_type") or {}).items():
            rows.append([k, f"{v:.4f}"])
        rows.append(["斑块数量", str(ch.get("patch_count") or 0)])
        t = ax2.table(cellText=rows[1:], colLabels=rows[0], loc="center", cellLoc="left")
        t.auto_set_font_size(False); t.set_fontsize(9); t.scale(1, 1.5)
        ax2.set_title("变化斑块（≥9 像元）", fontsize=11)
    fig.suptitle("双时相变化分析", fontsize=13)
    return fig


def _page_uncertainty(d):
    import matplotlib.pyplot as plt
    st = d.get("uncertainty")
    if not st:
        return None
    from . import uncertainty as UN
    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(8.27, 4.6),
                                   gridspec_kw={"width_ratios": [1.15, 1]})
    p = UN.prob_path_for(d["task_id"])
    try:
        from io import BytesIO

        from PIL import Image
        img = Image.open(
            BytesIO(UN.thumb_png(p, class_tif=d.get("class_tif")))
        ).convert("RGB")
        ax1.imshow(img)
    except Exception:
        pass
    ax1.set_xticks([]); ax1.set_yticks([])
    ax1.set_title("不确定性分布（蓝=确定，红=模型犹豫）", fontsize=11)

    ax2.axis("off")
    rows = [["指标", "数值"],
            ["平均熵", f"{st['mean_entropy']:.3f}"],
            ["P95 熵", f"{st['p95_entropy']:.3f}"],
            ["高不确定占比（U≥0.7）", f"{st['high_ratio']*100:.2f}%"],
            ["", ""]]
    for k, v in (st.get("by_class") or {}).items():
        rows.append([f"{k} 平均熵", f"{v['mean_entropy']:.3f}"])
    t = ax2.table(cellText=rows[1:], colLabels=rows[0], loc="center", cellLoc="left")
    t.auto_set_font_size(False); t.set_fontsize(9.5); t.scale(1, 1.55)
    ax2.set_title("统计", fontsize=11)
    fig.suptitle("模型不确定性与复核建议", fontsize=13)
    fig.text(0.5, 0.02,
             "熵 = 归一化香农熵 H/log3，反映模型在三个类别间的摇摆程度，不等于分类错误率；"
             "高值集中在类别边界，可作为人工复核优先区。",
             ha="center", fontsize=8.5, color="#666")
    return fig


def _page_limits(d):
    import matplotlib.pyplot as plt
    fig = plt.figure(figsize=(8.27, 11.69))
    fig.text(0.12, 0.94, "结果说明与局限性", fontsize=15)
    acc = d.get("accuracy")
    acc_txt = ("未做精度核验" if not acc else
               f"已做抽查判读 n={acc.get('n')}，OA={acc.get('oa')}，Kappa={acc.get('kappa')}；"
               "样本量有限，仅用于流程验证，不作为精度结论")
    body = [
        ("1. 统计口径", "面积采用纬度带球面积分（逐行像元面积），并以等积投影 EPSG:6933 "
                        "复核；表碛覆盖率 = 表碛面积 /（裸冰 + 表碛），已排除背景与无效像元。"),
        ("2. 精度状态", acc_txt + "。模型论文指标为训练/验证集口径，不代表本景精度。"),
        ("3. 地形数据", "高程与坡度来自 DEM（GLO30，原生 30m）重采样至分类栅格网格；"
                        "坡向未纳入本报告。分区统计已按有效像元计算，未填造缺失值。"),
        ("4. 变化解释", "类别转换不等于已证实的物理变化。背景↔冰川的变化受分类边界抖动、"
                        "影像配准、季节积雪影响，需结合原始影像判读后再下结论。"),
        ("5. 模型局限", "模型输出为逐像元类别与三类概率；平台提供归一化熵（U=H/log3）"
                        "用于定位复核优先区。熵反映模型在类别间的摇摆程度，不等于分类错误率，"
                        "也不能替代精度核验；制图时应结合两者使用。"),
        ("6. 可追溯性", "权重新旧以 SHA256 指纹标识；质量检查结论随成果存档；"
                        "重跑会改变成果编号，跨期比较需确认口径一致（含滑窗边缘处理版本）。"),
    ]
    y = 0.87
    for head, txt in body:
        fig.text(0.12, y, head, fontsize=10.5, weight="bold")
        y -= 0.028
        for i in range(0, len(txt), 42):
            fig.text(0.13, y, txt[i:i + 42], fontsize=9.5)
            y -= 0.024
        y -= 0.022
    fig.text(0.12, 0.06, f"报告生成：{d['generated_at']}　Glacier AI Studio（本地版）",
             fontsize=8.5, color="#777")
    return fig


def build_report(rid, out_path=None):
    """生成 PDF 报告，返回文件路径。

    渲染路径：matplotlib PDF 后端（pdf.fonttype=42 + Arial Unicode MS）逐页写入
    PdfPages，报告内文字为 TrueType 子集，**可选中、可搜索、可复制**。
    （早期因 TTC 字体族名含中文导致 PDF 后端 UnicodeEncodeError，曾降级为
    PNG→PIL 位图；改用真 TTF 后已恢复文本层。）
    """
    import matplotlib.pyplot as plt
    from matplotlib.backends.backend_pdf import PdfPages

    _cn_font()
    d = collect_report_data(rid)
    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    out = Path(out_path) if out_path else RESULTS_DIR / f"report_{rid}.pdf"
    out.parent.mkdir(parents=True, exist_ok=True)

    pages = [
        lambda: _page_cover(d),
        lambda: _page_map(d),
        lambda: _page_area(d),
        lambda: _page_zonal(d, "zonal_elevation", "高程", "高程 m"),
        lambda: _page_zonal(d, "zonal_slope", "坡度", "坡度 °"),
        lambda: _page_change(d),
        lambda: _page_uncertainty(d),
        lambda: _page_limits(d),
    ]
    try:
        n = 0
        with PdfPages(str(out)) as pdf:
            for make in pages:
                fig = make()
                if fig is None:          # 该页无数据（如历史成果无地形）→ 跳过
                    continue
                pdf.savefig(fig, facecolor="white", bbox_inches="tight")
                plt.close(fig)
                n += 1
        if n == 0:
            raise RuntimeError("报告没有可渲染的页面")
    finally:
        plt.close("all")
    return out
