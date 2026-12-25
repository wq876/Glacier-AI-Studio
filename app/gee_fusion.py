# -*- coding: utf-8 -*-
"""GEE 端 16 波段特征融合（与 GEE-Feature_Extraction.js 严格对齐）。

波段顺序（必须与训练时一致）：
  B2, B3, B4, B8, B11, MSK_SNWPRB, glcm, min_ndsi, ndvi, ndwi,
  lst, dem, slope, demdiff, s1_vv, s1_vh

对齐要点（对照原 JS）：
  1. S2 云掩膜用 QA60 bit10(云) / bit11(卷云)；NDSI=(B3-B11)/(B3+B11)
  2. min_ndsi 是**时序最小值**（不是中值），其余指数基于 median
  3. glcm 用 median 的 B8 → toInt16 → glcmTexture(size=3) → B8_savg
  4. LST 用 L8/L9 C2 L2：ST_B10*0.00341802+149.0-273.15，QA_PIXEL bit3/bit4 掩膜
  5. DEM 用 GLO30；demdiff = GLO30(30m) - NASADEM(30m)；slope 基于 GLO30
  6. SAR 用 S1 IW / DESCENDING 的 VV/VH 中值
  7. 导出 scale=10, crs=EPSG:4326
"""
import ee

from .ml import config as C

# 波段顺序由模型 profile 决定（8band: 光学+地形；16band: 全波段）
BAND_ORDER = list(C.BAND_NAMES)

S2_ID = "COPERNICUS/S2_SR_HARMONIZED"
L8_ID = "LANDSAT/LC08/C02/T1_L2"
L9_ID = "LANDSAT/LC09/C02/T1_L2"
S1_ID = "COPERNICUS/S1_GRD"
DEM_ID = "COPERNICUS/DEM/GLO30"
NASA_ID = "NASA/NASADEM_HGT/001"


def _mask_s2(img):
    """S2 云掩膜 + 追加 NDSI 波段（与原 JS 一致）。"""
    qa = img.select("QA60")
    mask = qa.bitwiseAnd(1 << 10).eq(0).And(qa.bitwiseAnd(1 << 11).eq(0))
    ndsi = img.normalizedDifference(["B3", "B11"]).rename("NDSI")
    return img.updateMask(mask).addBands(ndsi)


def _mask_lst(img):
    """Landsat C2 L2 云/云影掩膜（QA_PIXEL bit3 云、bit4 云影）。"""
    qa = img.select("QA_PIXEL")
    mask = qa.bitwiseAnd(1 << 3).eq(0).And(qa.bitwiseAnd(1 << 4).eq(0))
    return img.updateMask(mask)


def _covered(col, roi):
    """判断集合的影像并集是否覆盖整个 roi（避免"有影像但只盖半边"）。"""
    try:
        return bool(col.geometry().contains(roi, ee.ErrorMargin(100)).getInfo())
    except Exception:
        return True  # 覆盖检查失败时不阻塞主流程


def _expand_date_ranges(date_ranges, years):
    """把 YYYY 占位日期段按候选年份逐个展开。

    一个候选年份组可能包含目标年和邻近年。若直接把首年填到起点、末年填到
    终点，会把多年的 6-8 月错误合并成"首年 6 月到末年 8 月"的连续区间。
    """
    ranges = [(str(s), str(e)) for s, e in (date_ranges or [])]
    if not ranges:
        return []
    if not any("YYYY" in s or "YYYY" in e for s, e in ranges):
        return [[s, e] for s, e in ranges]

    expanded = []
    for year in sorted({int(y) for y in years}):
        for s, e in ranges:
            expanded.append([
                s.replace("YYYY", str(year)),
                e.replace("YYYY", str(year)),
            ])
    return expanded


def _build_manual_collection(ee_module, image_ids, roi):
    """构造用户勾选的 S2 集合，并执行基线与覆盖校验。

    手动选择优先于自动策略，但不能绕过训练域约束：异常基线 05.00 必须
    剔除；过滤后的影像并集必须覆盖 ROI，否则导出的融合影像会出现空洞。
    """
    valid_ids = [str(x).strip() for x in image_ids if str(x).strip()]
    if not valid_ids:
        raise ValueError("未提供有效影像 ID")
    imgs = [
        ee_module.Image(S2_ID + "/" + i) if "/" not in i else ee_module.Image(i)
        for i in valid_ids
    ]
    raw = ee_module.ImageCollection(imgs)
    filtered = raw.filter(ee_module.Filter.neq("PROCESSING_BASELINE", "05.00"))
    n = int(filtered.size().getInfo())
    excluded = len(valid_ids) - n
    if n == 0:
        raise ValueError("勾选影像全部使用异常基线 05.00，不能用于训练域一致的推理")
    if not _covered(filtered, roi):
        raise ValueError("勾选影像的并集未完整覆盖选区，请增加影像或缩小范围")
    return filtered, {
        "n": n,
        "requested": len(valid_ids),
        "excluded_baseline": excluded,
        "image_ids": valid_ids,
    }


def _collection_date_range(collection):
    """读取集合实际时间范围；失败时返回 None，不阻塞主流程。"""
    try:
        start = ee.Date(
            ee.Number(collection.aggregate_min("system:time_start"))
        ).format("YYYY-MM-dd").getInfo()
        end = ee.Date(
            ee.Number(collection.aggregate_max("system:time_start"))
        ).format("YYYY-MM-dd").getInfo()
        return [start, end]
    except Exception:
        return None


def _try_range(roi, years, day_range, cloud, roi_check=True, date_ranges=None):
    """按给定年份范围 + 云量阈值查 S2，返回 (collection|None, info)。

    date_ranges: 可选 [(start,end), ...] 精确日期段（跨年/多月）；
                 提供时优先用它过滤，忽略 day_range（DOY 无法表达不连续月份）。
    """
    y0, y1 = min(years), max(years)
    col = None
    for base in [ee.ImageCollection(S2_ID)]:
        col = base.filterBounds(roi).filterDate(f"{y0}-01-01", f"{y1}-12-31")
        if date_ranges:
            # 多个不连续日期段用 OR 合并（GEE Filter.or）
            # 日期串支持 "YYYY" 占位：每个候选年份分别保留同一月份窗口
            parts = [
                ee.Filter.date(s, e)
                for s, e in _expand_date_ranges(date_ranges, years)
            ]
            col = col.filter(ee.Filter.Or(*parts))
        else:
            col = col.filter(ee.Filter.dayOfYear(day_range[0], day_range[1]))
        col = (col
               # baseline 05.00 的 L2A 辐射定标与训练域不符（雪/岩 DN 比≈8，
               # 训练数据≈3.7），会让表碛误判为裸冰。排除后由云量梯度自动
               # 选择健康基线（如 02.14 / 05.11）。
               .filter(ee.Filter.neq("PROCESSING_BASELINE", "05.00"))
               .filter(ee.Filter.lt("CLOUDY_PIXEL_PERCENTAGE", cloud)))
    n = int(col.size().getInfo())
    info = {"years": [y0, y1], "cloud": cloud, "n": n}
    if n == 0:
        return None, info
    if roi_check and not _covered(col, roi) and n < 3:
        info["note"] = "影像未完全覆盖区域且景数过少"
        return None, info
    return col, info


def build_16band(roi, year=None, allow_neighbor=True, day_range=(180, 300),
                 cloud_steps=(10, 20, 30), lst_range=None,
                 require_coverage=True, image_ids=None, date_ranges=None,
                 year_end=None):
    """构建 16 波段融合影像（支持年份选择 + 邻近年补充 + 云量梯度放宽）。

    搜索顺序（严格按用户要求）：
      1) 目标年份 + 云量 10% → 20% → 30%
      2) 若允许邻近年补充：邻近年范围(±1，不含未来) + 云量 10% → 20% → 30%
    每一档都要满足：景数≥1 且（完全覆盖 roi 或景数≥3）。

    返回 (image|None, meta)。meta 含实际采用的年份/云量/景数与全部尝试记录，
    前端可据此明确告知用户"用了哪一年、放宽到多少云量"。
    """
    from datetime import date as _date
    today = _date.today()
    year = int(year or today.year)
    year_end = int(year_end or year)
    if year_end < year:
        year_end = year

    # 年份候选组：先只用目标年(或跨年范围)，再放宽到邻近年
    groups = [list(range(year, year_end + 1))]
    if allow_neighbor:
        grp = list(range(year, year_end + 1))
        if year - 1 >= 2015:
            grp.append(year - 1)
        if year_end + 1 <= today.year:
            grp.append(year_end + 1)
        if sorted(grp) != sorted(groups[0]):
            groups.append(sorted(grp))

    attempts, chosen = [], None

    # 手动指定影像：用户勾选的 S2 system:index 列表优先，跳过自动年份/云量梯度。
    # 用 ee.Image(id) 逐景构造集合；异常基线或覆盖不足时明确失败。
    if image_ids:
        valid_ids = [str(x).strip() for x in image_ids if str(x).strip()]
        try:
            col_manual, manual_info = _build_manual_collection(ee, valid_ids, roi)
            chosen = (col_manual,
                      {"years": [year, year], "cloud": "手动选择", "manual": True,
                       **manual_info})
            attempts.append({"years": [year, year], "cloud": "手动选择",
                             "n": manual_info["n"], "manual": True,
                             "excluded_baseline": manual_info["excluded_baseline"]})
        except ValueError:
            raise
        except Exception as e:
            attempts.append({"years": [year, year], "cloud": "手动选择",
                             "n": 0, "error": str(e)[:120]})
            raise ValueError(f"手动影像集合校验失败：{type(e).__name__}: {e}") from e

    if not chosen:
        for gi, years in enumerate(groups):
            for cloud in cloud_steps:
                col, info = _try_range(roi, years, day_range, cloud, roi_check=require_coverage,
                                       date_ranges=date_ranges)
                info["neighbor_used"] = gi > 0
                attempts.append(info)
                if col is not None:
                    chosen = (col, info)
                    break
            if chosen:
                break

    if not chosen:
        return None, {
            "error": "该区域在候选年份与云量梯度下均无可用影像",
            "attempts": attempts,
        }

    s2_raw, s2_info = chosen
    s2 = s2_raw.map(_mask_s2)
    y0, y1 = s2_info["years"]

    med = s2.median()
    need = set(BAND_ORDER)
    parts = {}

    # --- S2 光学 ---
    for b in ["B2", "B3", "B4", "B8", "B11", "MSK_SNWPRB"]:
        if b in need:
            parts[b] = med.select(b)

    # --- 指数（16band 才需要）---
    if "min_ndsi" in need:
        parts["min_ndsi"] = s2.select("NDSI").reduce(ee.Reducer.min()).rename("min_ndsi")
    if "ndvi" in need:
        parts["ndvi"] = med.normalizedDifference(["B8", "B4"]).rename("ndvi")
    if "ndwi" in need:
        parts["ndwi"] = med.normalizedDifference(["B3", "B8"]).rename("ndwi")
    if "glcm" in need:
        parts["glcm"] = (med.select("B8").toInt16().glcmTexture(size=3).float()
                         .select("B8_savg").rename("glcm"))

    # --- 地形（8band 与 16band 完全同算法，保证输入分布一致）---
    glo = ee.ImageCollection(DEM_ID)
    dem_proj = glo.first().select("DEM").projection()
    dem = glo.select("DEM").mosaic().clip(roi).float().rename("dem")
    if "dem" in need:
        parts["dem"] = dem
    if "slope" in need:
        parts["slope"] = ee.Terrain.slope(dem.setDefaultProjection(dem_proj)).rename("slope")
    if "demdiff" in need:
        nasa = ee.Image(NASA_ID).select("elevation").clip(roi).float()
        dem_re = dem.reproject(crs="EPSG:4326", scale=30)
        nasa_re = nasa.reproject(crs="EPSG:4326", scale=30)
        parts["demdiff"] = dem_re.subtract(nasa_re).rename("demdiff")

    # --- LST（Landsat，仅 16band）---
    n_lst = 0
    if "lst" in need:
        lr = lst_range or (f"{max(2015, y0 - 1)}-01-01", f"{y1}-12-31")
        lst_col = (ee.ImageCollection(L9_ID).filterBounds(roi)
                   .merge(ee.ImageCollection(L8_ID).filterBounds(roi))
                   .filterDate(*lr)
                   .filter(ee.Filter.dayOfYear(day_range[0], day_range[1]))
                   .filter(ee.Filter.lt("CLOUD_COVER", 25))
                   .map(_mask_lst))
        n_lst = int(lst_col.size().getInfo())
        parts["lst"] = ((lst_col.median().select("ST_B10")
                         .multiply(0.00341802).add(149.0).subtract(273.15).rename("lst"))
                        if n_lst > 0 else ee.Image.constant(0).rename("lst").clip(roi).float())

    # --- SAR（Sentinel-1，仅 16band）---
    n_s1 = 0
    if "s1_vv" in need or "s1_vh" in need:
        s1_col = (ee.ImageCollection(S1_ID).filterBounds(roi)
                  .filterDate(f"{y0}-01-01", f"{y1}-12-31")
                  .filter(ee.Filter.dayOfYear(day_range[0], day_range[1]))
                  .filter(ee.Filter.eq("instrumentMode", "IW"))
                  .filter(ee.Filter.eq("orbitProperties_pass", "DESCENDING"))
                  .select(["VV", "VH"]))
        n_s1 = int(s1_col.size().getInfo())
        if n_s1 > 0:
            s1 = s1_col.median()
            parts["s1_vv"] = s1.select("VV").rename("s1_vv")
            parts["s1_vh"] = s1.select("VH").rename("s1_vh")
        else:
            parts["s1_vv"] = ee.Image.constant(0).rename("s1_vv").clip(roi).float()
            parts["s1_vh"] = ee.Image.constant(0).rename("s1_vh").clip(roi).float()

    # --- 按 BAND_ORDER 顺序拼装 ---
    missing = [b for b in BAND_ORDER if b not in parts]
    if missing:
        raise ValueError(f"无法构建波段: {missing}")
    img = parts[BAND_ORDER[0]]
    for b in BAND_ORDER[1:]:
        img = img.addBands(parts[b])
    final = img.clip(roi).select(BAND_ORDER).toFloat()

    meta = {
        "n_s2": s2_info["n"], "n_lst": n_lst, "n_s1": n_s1,
        "years": [y0, y1],
        "image_dates": _collection_date_range(s2_raw),
        "neighbor_used": s2_info.get("neighbor_used", False),
        "cloud_used": s2_info["cloud"],
        "manual": bool(s2_info.get("manual")),
        "requested": s2_info.get("requested"),
        "image_ids": s2_info.get("image_ids"),
        "excluded_baseline": s2_info.get("excluded_baseline", 0),
        "day_range": list(day_range),
        "bands": BAND_ORDER, "profile": C.MODEL_PROFILE,
        "attempts": attempts,
        "note": ("LST/SAR 无可用影像，已用 0 填充" if ("lst" in need and n_lst == 0) or ({"s1_vv","s1_vh"} & need and n_s1 == 0) else None),
    }
    return final, meta


def _fetch_block(image, rect, scale, crs):
    """下载单个小块（≤48MB 请求上限）。"""
    import urllib.request
    url = image.clip(rect).getDownloadURL({
        "region": rect,
        "scale": scale,
        "crs": crs,
        "format": "GEO_TIFF",
        "filePerBand": False,
    })
    with urllib.request.urlopen(url, timeout=1800) as r:
        return r.read()


def download_tiff(image, bounds, scale=10, crs="EPSG:4326", tile_px=None):
    """下载融合影像，自动分块绕过 GEE「单次请求 ≤48MB」限制，本地拼接。

    bounds: (west, south, east, north)，EPSG:4326。
    分块边长按当前模型的波段数动态计算（48MB 上限 × 0.8 安全系数）。
    返回 (tif_bytes, meta)。
    """
    import io
    import math

    import numpy as np
    import rasterio
    from rasterio.io import MemoryFile
    from rasterio.merge import merge

    if tile_px is None:
        cap_px = (48 * 1024 * 1024 * 0.8) / (C.IN_CHANNELS * 4)
        tile_px = int(min(1200, math.sqrt(cap_px)))

    w, s, e, n = [float(v) for v in bounds]
    deg_per_px = scale / 111320.0
    W = max(1, int(round((e - w) / deg_per_px)))
    H = max(1, int(round((n - s) / deg_per_px)))
    nx = max(1, math.ceil(W / tile_px))
    ny = max(1, math.ceil(H / tile_px))

    if nx == 1 and ny == 1:
        rect = ee.Geometry.Rectangle([w, s, e, n])
        data = _fetch_block(image, rect, scale, crs)
        return data, {"mode": "single", "tiles": 1, "pixels": [W, H], "bytes": len(data)}

    # 分块：每块按像素网格对齐，避免接缝错位
    dpx_lon = W and (e - w) / W or deg_per_px
    dpx_lat = H and (n - s) / H or deg_per_px
    mems, srcs = [], []
    for iy in range(ny):
        for ix in range(nx):
            x0, x1 = ix * tile_px, min(W, (ix + 1) * tile_px)
            y0, y1 = iy * tile_px, min(H, (iy + 1) * tile_px)
            bx0, bx1 = w + x0 * dpx_lon, w + x1 * dpx_lon
            by1, by0 = n - y0 * dpx_lat, n - y1 * dpx_lat
            rect = ee.Geometry.Rectangle([bx0, by0, bx1, by1])
            data = _fetch_block(image, rect, scale, crs)
            mf = MemoryFile(data)
            mems.append(mf)
            srcs.append(mf.open())

    mosaic, transform = merge(srcs)
    profile = srcs[0].profile.copy()
    for d in srcs:
        d.close()
    for m in mems:
        m.close()

    profile.update(count=mosaic.shape[0], height=mosaic.shape[1],
                   width=mosaic.shape[2], transform=transform,
                   dtype="float32", compress="deflate")
    with MemoryFile() as out_mf:
        with out_mf.open(**profile) as dst:
            dst.write(mosaic.astype(np.float32))
        tif = out_mf.read()
    return tif, {"mode": "tiled", "tiles": nx * ny, "grid": [nx, ny],
                 "pixels": [W, H], "shape": list(mosaic.shape), "bytes": len(tif)}
