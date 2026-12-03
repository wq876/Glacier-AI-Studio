# -*- coding: utf-8 -*-
"""推理前数据质量检查（Data Quality Check）。

三态：PASS / WARNING / BLOCKED
- PASS：允许执行
- WARNING：允许执行，但提示风险
- BLOCKED：阻止执行，明确原因

所有阈值来自当前模型 profile 的真实配置（C.BAND_NAMES / IN_CHANNELS /
GLOBAL_MEAN / GLOBAL_STD），不硬编码 16band 规则。
"""
from pathlib import Path

import numpy as np
import rasterio

from .ml import config as C

# 异常 S2 处理基线（L2A 辐射定标与训练域不符，实测表碛率假象）
BAD_BASELINES = {"05.00"}

ITEMS = [
    "band_count", "band_order", "value_range", "crs", "resolution",
    "nodata_ratio", "aoi_coverage", "capture_time",
    "processing_baseline", "model_config",
]


def _add(checks, item, status, detail):
    checks.append({"item": item, "status": status, "detail": str(detail)})


def check_image(tif_path, profile=None, meta=None):
    """检查单幅输入影像。

    tif_path: 待推理影像路径
    profile: 模型 profile 名（默认当前 C.MODEL_PROFILE）
    meta: 可选附加元数据 dict（processing_baseline / capture_date / aoi_bounds /
          source / cloud_cover 等），来自 GEE 融合或上传记录
    返回 {verdict, checks, summary}
    """
    meta = meta or {}
    prof = profile or C.MODEL_PROFILE
    # 当前 profile 的期望通道数/波段名（从 config 派生，不硬编码）
    exp_bands = list(C.BAND_NAMES) if prof == C.MODEL_PROFILE else None
    exp_n = C.IN_CHANNELS if prof == C.MODEL_PROFILE else None
    checks = []

    p = Path(tif_path)
    if not p.exists():
        _add(checks, "band_count", "BLOCKED", f"文件不存在: {p}")
        return {"verdict": "BLOCKED", "checks": checks, "summary": "输入文件不存在"}

    # 文件损坏/权限不足/被外部删除：返回结构化 BLOCKED，而不是抛底层异常
    try:
        _probe = rasterio.open(p)
        _probe.close()
    except Exception as e:
        _add(checks, "band_count", "BLOCKED", f"无法读取影像（损坏或无权限）: {e}")
        _add(checks, "crs", "BLOCKED", "影像不可读，无法校验坐标系")
        return {"verdict": "BLOCKED", "checks": checks,
                "summary": "输入影像无法读取"}

    with rasterio.open(p) as src:
        n = src.count
        crs = src.crs
        res = abs(src.transform.a)
        nodata = src.nodata
        bounds = src.bounds

        # 1 波段数量：>=模型输入通道即可（16->8 会按 SRC_IDX16 抽子集）
        if exp_n and n < exp_n:
            _add(checks, "band_count", "BLOCKED",
                 f"源影像 {n} 波段 < 模型所需 {exp_n} 波段")
        elif exp_n and n > exp_n:
            _add(checks, "band_count", "PASS",
                 f"源影像 {n} 波段，推理将按 SRC_IDX16 抽取 {exp_n} 波段")
        else:
            _add(checks, "band_count", "PASS", f"源影像 {n} 波段 = 模型输入 {exp_n}")

        # 2 波段顺序：源影像波段名元数据（若有）需与 profile 一致（逐位比对）
        descs = [src.descriptions[i] or "" for i in range(n)]
        named = [d for d in descs if d]
        if len(named) == n and exp_bands:
            if n >= 16 and len(C.SRC_IDX16) > 0:
                picked = [named[i] for i in C.SRC_IDX16]
                ok_order = picked == exp_bands
            else:
                ok_order = named[:len(exp_bands)] == exp_bands
            _add(checks, "band_order", "PASS" if ok_order else "WARNING",
                 "波段名逐位与模型配置一致" if ok_order
                 else f"波段名 {named[:8]} 与期望 {exp_bands} 顺序/名称不一致")
        else:
            # 无描述时无法验证顺序：如实提示（推理会按 SRC_IDX16 位置读取）
            _add(checks, "band_order", "WARNING",
                 "源影像无波段名元数据，无法验证波段顺序；将按模型 SRC_IDX16 位置读取")

        # 3 数值范围：按模型实际使用的波段抽取（16 波段源按 SRC_IDX16，
        #    否则取前 IN_CHANNELS 个），再与训练 MEAN±k*STD 比较
        try:
            if exp_n and n >= 16 and len(C.SRC_IDX16) == exp_n:
                idx = [i + 1 for i in C.SRC_IDX16]     # rasterio 1-based
            else:
                k = min(n, exp_n or n)
                idx = list(range(1, k + 1))
            sample = src.read(indexes=idx,
                              out_shape=(len(idx), 64, 64)).astype(np.float32)
            outlier = 0.0
            for i in range(sample.shape[0]):
                if i >= len(C.GLOBAL_MEAN):
                    break
                mean = float(np.asarray(C.GLOBAL_MEAN[i]).reshape(-1)[0])
                std = float(np.asarray(C.GLOBAL_STD[i]).reshape(-1)[0])
                v = sample[i]
                v = v[v != 0]
                if v.size == 0:
                    continue
                z = (v - mean) / max(std, 1e-6)
                outlier = max(outlier, float((np.abs(z) > 4).mean()))
            if outlier > 0.5:
                _add(checks, "value_range", "WARNING",
                     f"超过50%像元偏离训练均值>4σ（{outlier*100:.1f}%），可能存在域偏移")
            elif outlier > 0.2:
                _add(checks, "value_range", "WARNING",
                     f"部分像元偏离训练均值>4σ（{outlier*100:.1f}%）")
            else:
                _add(checks, "value_range", "PASS",
                     f"偏离训练均值>4σ的像元 {outlier*100:.1f}%")
        except Exception as e:
            _add(checks, "value_range", "WARNING", f"数值范围检查失败: {e}")

        # 4 CRS
        if crs is None:
            _add(checks, "crs", "BLOCKED", "缺少坐标系，无法做空间统计")
        else:
            _add(checks, "crs", "PASS", f"CRS={crs}")

        # 5 空间分辨率（期望约 10m ≈ 0.00009°）
        if 0.00005 <= res <= 0.0002:
            _add(checks, "resolution", "PASS", f"分辨率 {res:.6f}°（约10m）")
        else:
            _add(checks, "resolution", "WARNING",
                 f"分辨率 {res:.6f}° 偏离预期的 ~0.00009°(10m)")

        # 6 NoData 比例
        try:
            arr = src.read(1, out_shape=(64, 64)).astype(np.float32)
            if nodata is not None:
                bad = arr == nodata
            else:
                bad = (arr == 0) | ~np.isfinite(arr)
            frac = float(bad.mean())
            if frac > 0.5:
                _add(checks, "nodata_ratio", "BLOCKED", f"NoData 比例 {frac*100:.1f}% > 50%")
            elif frac > 0.2:
                _add(checks, "nodata_ratio", "WARNING", f"NoData 比例 {frac*100:.1f}% > 20%")
            else:
                _add(checks, "nodata_ratio", "PASS", f"NoData 比例 {frac*100:.1f}%")
        except Exception as e:
            _add(checks, "nodata_ratio", "WARNING", f"NoData 检查失败: {e}")

        # 7 AOI 覆盖：若 meta 提供 aoi_bounds，检查影像是否覆盖
        aoi = meta.get("aoi_bounds")
        if aoi and len(aoi) == 4:
            # AOI 是经纬度；投影影像必须先转 4326 再比较（否则米 vs 度必然误判未覆盖）
            bl, bb, br, bt = bounds.left, bounds.bottom, bounds.right, bounds.top
            if crs is not None and not str(crs) == "EPSG:4326":
                try:
                    from rasterio.warp import transform_bounds as _tb
                    bl, bb, br, bt = _tb(str(crs), "EPSG:4326", bl, bb, br, bt)
                except Exception:
                    pass
            tol = 0.002   # ~200m 容差：避免坐标取整/重投影误差误杀合法任务
            covered = (bl <= aoi[0] + tol and br >= aoi[2] - tol
                       and bb <= aoi[1] + tol and bt >= aoi[3] - tol)
            _add(checks, "aoi_coverage", "PASS" if covered else "BLOCKED",
                 f"影像范围 {'覆盖' if covered else '未覆盖'} AOI {aoi}")
        else:
            _add(checks, "aoi_coverage", "PASS", "未提供 AOI 范围，跳过覆盖校验")

    # 8 影像获取时间
    cap = meta.get("capture_date") or meta.get("year")
    if cap:
        _add(checks, "capture_time", "PASS", f"获取时间/年份: {cap}")
    else:
        _add(checks, "capture_time", "WARNING", "未提供影像获取时间，无法校验季节性")

    # 9 S2 PROCESSING_BASELINE（回归 05.00 异常基线）
    bl = str(meta.get("processing_baseline", "")).strip()
    if not bl:
        _add(checks, "processing_baseline", "PASS", "非 S2 来源或未提供基线，跳过")
    elif bl in BAD_BASELINES:
        _add(checks, "processing_baseline", "BLOCKED",
             f"基线 {bl} 辐射定标异常（雪/岩比≈8，训练域≈3.7），禁止推理")
    else:
        _add(checks, "processing_baseline", "PASS", f"基线 {bl} 正常")

    # 10 模型输入配置匹配
    if exp_n and n >= exp_n and crs is not None:
        _add(checks, "model_config", "PASS",
             f"profile={prof} 输入{exp_n}波段，源{n}波段，配置匹配")
    else:
        _add(checks, "model_config", "BLOCKED",
             f"profile={prof} 期望{exp_n}波段，源{n}波段，不匹配")

    # 汇总：任一 BLOCKED → BLOCKED；否则任一 WARNING → WARNING；否则 PASS
    statuses = [c["status"] for c in checks]
    verdict = ("BLOCKED" if "BLOCKED" in statuses
               else "WARNING" if "WARNING" in statuses else "PASS")
    n_pass = statuses.count("PASS")
    n_warn = statuses.count("WARNING")
    n_block = statuses.count("BLOCKED")
    return {
        "verdict": verdict,
        "checks": checks,
        "summary": f"PASS={n_pass} WARNING={n_warn} BLOCKED={n_block}",
        "profile": prof,
    }
