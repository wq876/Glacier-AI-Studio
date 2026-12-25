# -*- coding: utf-8 -*-
"""后台任务执行器：在独立线程中用 InferenceService 跑推理，
把真实阶段/进度/结果/统计回写 SQLite。禁止在本线程伪造进度。"""
import json
import threading
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import db
from .ml import InferenceService
from .ml import config as C

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
RESULTS_DIR = DATA_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)

# GEE 直下上限：用 filePerBand 每波段单独出文件；download_tiff 按
# "48MB 上限 × 0.8 / (波段数 × 4B)" 动态分块（8 波段 ≈1121 像素/块），
# MAX_GEE_DEG≈0.19° 对应 2048 像素输出。再大建议走 Drive 导出。
MAX_GEE_DEG = 0.19

_executor = ThreadPoolExecutor(max_workers=1)  # MVP 单 worker，GPU 串行
_service = None
_service_lock = __import__("threading").Lock()


def get_service():
    """模型单例（首次加载后常驻）。"""
    global _service
    with _service_lock:
        if _service is None:
            _service = InferenceService(lazy=True)
            _service.load()
        return _service


def warmup():
    """启动后在后台预加载模型权重（演示/首次任务不卡 30s+）。

    失败不抛异常：真正跑任务时会再尝试一次并给出明确错误。
    """
    def _load():
        try:
            svc = get_service()
            print(f"[worker] 模型预热完成（device={svc.device}）", flush=True)
        except Exception as e:
            print(f"[worker] 模型预热失败（首次任务时会重试）: {e}", flush=True)
    threading.Thread(target=_load, name="model-warmup", daemon=True).start()


def _progress_cb_factory(task_id):
    def cb(stage, pct, msg):
        # 阶段名与百分比直接来自推理过程真实回调
        db.update_task(task_id, stage=f"{stage}: {msg}", progress=round(float(pct), 4))
    return cb


def _weight_sha256():
    """当前权重文件 SHA256（用于成果追溯）。文件缺失时返回 None。"""
    import hashlib
    try:
        h = hashlib.sha256()
        with open(C.CKPT_PATH, "rb") as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b""):
                h.update(chunk)
        return h.hexdigest()
    except Exception:
        return None


def _quality_gate(img_path, params, task_id):
    """推理前数据质量检查（仅新任务执行；历史成果不受影响）。

    BLOCKED → 抛 ValueError 阻止任务；WARNING → 写回任务 stage 提示但不阻断。
    """
    from . import quality as Q
    meta = {
        "aoi_bounds": params.get("bbox"),
        "capture_date": params.get("year") or params.get("capture_date"),
        "processing_baseline": params.get("processing_baseline"),
        "source": params.get("source"),
    }
    r = Q.check_image(img_path, profile=C.MODEL_PROFILE, meta=meta)
    if r["verdict"] == "BLOCKED":
        blocked = [c for c in r["checks"] if c["status"] == "BLOCKED"]
        raise ValueError("数据质量检查未通过：" + "；".join(
            f"{c['item']}: {c['detail']}" for c in blocked))
    if r["verdict"] == "WARNING":
        warns = [c for c in r["checks"] if c["status"] == "WARNING"]
        db.update_task(task_id, stage="质量警告: " + warns[0]["detail"][:70])
    return r


def _build_meta(params, quality, extra=None, gee_meta=None):
    """构建成果追溯元数据（模型/数据/参数/质量/方法）。"""
    m = {
        "model": {
            "name": "UNet++", "profile": C.MODEL_PROFILE,
            "mIoU": C.MODEL_MIOU, "weight_path": str(C.CKPT_PATH),
            "weight_sha256": _weight_sha256(),
        },
        "input": {
            "bands": list(C.BAND_NAMES), "in_channels": C.IN_CHANNELS,
            "source": params.get("source") or params.get("type"),
            "capture_date": params.get("year") or params.get("capture_date"),
            "aoi_bounds": params.get("bbox"),
        },
        "params": {
            "auto_rgi": params.get("auto_rgi", True),
            "apply_post": params.get("apply_post", True),
            "crop": params.get("crop"), "bbox": params.get("bbox"),
            "polygon": bool(params.get("polygon")),
            "region_adcode": params.get("region_adcode"),
            "inference_context_px": 0,
            "edge_policy": "direct_selection_inference_no_inner_trim_preserve_border_components",
        },
        "preprocess_version": "v1",
        "area_method": "latitude_band_sphere_integral",
        "quality": quality,
    }
    if gee_meta:
        m["gee"] = gee_meta
    if extra:
        m.update(extra)
    return m


def _scale_progress_cb(task_id, lo, hi):
    """把推理回调的 0-1 进度映射到任务总进度的 [lo, hi] 区间。"""
    def cb(stage, pct, msg):
        p = lo + (hi - lo) * float(pct)
        db.update_task(task_id, stage=f"{stage}: {msg}", progress=round(p, 4))
    return cb


def _infer_period(task_id, params, img, out_tif, cb):
    """对单期影像做 bbox→crop、mask、推理，返回 class_tif 路径。"""
    import rasterio
    from rasterio.windows import from_bounds
    from rasterio.warp import transform_bounds
    from shapely.geometry import shape

    bbox = params.get("bbox")
    polygon = params.get("polygon")
    if polygon and not bbox:
        bbox = list(shape(polygon).bounds)
    crop = None
    if bbox:
        with rasterio.open(img["path"]) as src:
            b = transform_bounds("EPSG:4326", src.crs, *bbox)
            win = from_bounds(*b, transform=src.transform)
            r0, c0 = max(0, int(win.row_off)), max(0, int(win.col_off))
            r1 = min(src.height, int(win.row_off + win.height))
            c1 = min(src.width, int(win.col_off + win.width))
            crop = (r0, r1, c0, c1)
    if crop and (crop[1] - crop[0] < 8 or crop[3] - crop[2] < 8):
        raise ValueError(f"区域过小（{crop[3]-crop[2]}×{crop[1]-crop[0]} 像元），请扩大范围")

    mask_geoms = None
    if polygon:
        mask_geoms = [shape(polygon)]
    elif params.get("region_adcode"):
        from . import regions as regions_mod
        fc = regions_mod.boundary(params["region_adcode"])
        if not fc or not fc.get("features"):
            raise ValueError(
                f"行政区 {params['region_adcode']} 无边界数据，无法按区做变化监测")
        mask_geoms = [shape(f["geometry"]) for f in fc["features"] if f.get("geometry")]
        if not mask_geoms:
            raise ValueError(f"行政区 {params['region_adcode']} 边界为空，无法按区做变化监测")

    svc = get_service()
    svc.infer(img["path"], output_tif=out_tif, crop=crop,
              auto_rgi=params.get("auto_rgi", True),
              apply_post=params.get("apply_post", True),
              mask_geoms=mask_geoms, progress_cb=cb)
    return out_tif


def _run_change_task(task_id, params):
    """变化监测：T1/T2 各走一次 GEE 融合+推理 → 变化矩阵。

    失败时清理由本任务新建的输入影像（T1/T2），避免中途失败留下孤儿影像与文件
    （历史上 imagery 10/11/14/15 就是这种产物）。
    """
    created = []   # [(imagery_id, path)]
    try:
        _run_change_task_impl(task_id, params, created)
    except Exception:
        for iid, path in created:
            try:
                p = Path(path) if path else None
                if p and p.exists():
                    p.unlink()
            except Exception:
                pass
            try:
                with db.get_conn() as conn:
                    conn.execute("DELETE FROM imagery WHERE id=?", (iid,))
            except Exception:
                pass
        if created:
            print(f"[worker] 变化任务 {task_id} 失败，已清理 {len(created)} 个中间影像", flush=True)
        raise


def _run_change_task_impl(task_id, params, created):
    from . import change as CH

    y1 = int(params["year_t1"])
    y2 = int(params["year_t2"])
    common = {k: params.get(k) for k in
              ("adcode", "bbox", "polygon", "region_adcode", "day_range", "cloud_steps")}
    common["allow_neighbor"] = params.get("allow_neighbor", True)
    common["auto_rgi"] = params.get("auto_rgi", True)
    common["apply_post"] = params.get("apply_post", True)

    tifs = []
    for idx, (year, lo, hi) in enumerate([(y1, 0.05, 0.45), (y2, 0.45, 0.85)]):
        label = "T1" if idx == 0 else "T2"
        db.update_task(task_id, stage=f"{label} {year} 年 GEE 影像检索与融合",
                       progress=lo)
        p = dict(common)
        p["year"] = year
        p["label"] = f"change_{label}_{year}"
        try:
            img, gee_meta = _prepare_gee_imagery(task_id, p)
        except Exception as e:
            msg = str(e)
            raise ValueError(
                f"{label}（{year} 年）影像不足或不可用：{msg}。"
                f"建议把间隔拉大到 2–3 年，或开启邻近年补充。"
            )
        created.append((img["id"], img.get("path")))
        out = RESULTS_DIR / f"task_{task_id}_t{idx+1}_class.tif"
        db.update_task(task_id, stage=f"{label} {year} 年推理中", progress=lo + 0.02)
        p["year"] = year
        q = _quality_gate(img["path"], p, task_id)
        _infer_period(task_id, p, img, out, _scale_progress_cb(task_id, lo, hi))
        tifs.append(out)
        common[f"quality_{label}"] = q
        common[f"imagery_{label.lower()}"] = img["id"]  # 追溯 T1/T2 输入影像
        common[f"gee_{label.lower()}"] = gee_meta
        if idx == 1:  # T2 影像关联到任务，供分析页 zonal 统计使用
            db.update_task(task_id, imagery_id=img["id"])

    db.update_task(task_id, stage="变化矩阵计算", progress=0.86)
    change_tif = RESULTS_DIR / f"task_{task_id}_change.tif"
    result = CH.detect_change(tifs[0], tifs[1], out_tif=change_tif)

    # 入库：成果主体指向 T2 分类图，变化图单独存 change_tif（单事务）
    from .stats import area_stats
    area2 = area_stats(tifs[1])
    db.update_task(task_id, stage="统计入库", progress=0.96)
    stats = [(k, v, "km2") for k, v in result["areas"].items()]
    stats.append(("change_matrix_json", 0, "json", {
        "matrix": result["matrix"], "matrix_labels": result["matrix_labels"],
        "pixel_counts": result["pixel_counts"],
        "change_labels": result["change_labels"],
        "year_t1": y1, "year_t2": y2,
        "years_t1": result.get("years_t1"), "years_t2": result.get("years_t2"),
    }))
    rid = db.create_result_full(
        task_id, class_tif=str(tifs[1]), change_tif=str(change_tif),
        csv_path=str(_write_stats_csv(task_id, area2)),
        model_profile=C.MODEL_PROFILE,
        meta=_build_meta(common, common.get("quality_T2"), extra={
            "task_type": "change",
            "year_t1": y1, "year_t2": y2,
            "imagery_t1": common.get("imagery_t1"),  # T1 输入影像追溯
            "imagery_t2": common.get("imagery_t2"),
            "gee_t1": common.get("gee_t1"),
            "gee_t2": common.get("gee_t2"),
            "quality_t1": common.get("quality_T1"),
            "area_method": "latitude_band_sphere_integral (change matrix)",
        }),
        stats=stats, finish_task=True)


def run_task(task_id):
    t = db.get_task(task_id)
    if not t:
        return
    try:
        db.update_task(task_id, status="running", started_at=db.now(), stage="初始化", progress=0.01)
        params = json.loads(t["params_json"]) if t["params_json"] else {}
        task_type = t.get("type") or "local"
        gee_meta = None
        if task_type == "change":
            _run_change_task(task_id, params)
            return
        if task_type == "gee":
            # GEE 任务：先融合+下载影像，再走同一套推理流程
            img, gee_meta = _prepare_gee_imagery(task_id, params)
            db.update_task(task_id, imagery_id=img["id"], progress=0.30)
        else:
            img = db.get_imagery(t["imagery_id"]) if t["imagery_id"] else None
            if not img:
                raise ValueError("任务未关联影像")
        crop = params.get("crop")
        auto_rgi = params.get("auto_rgi", True)
        apply_post = params.get("apply_post", True)

        # 支持前端传经纬度 bbox=(west,south,east,north)，后端转为像素窗口
        bbox = params.get("bbox")
        # 多边形区域：取其外接矩形做推理窗口，多边形本身作 mask 输出
        polygon = params.get("polygon")
        if polygon and not bbox:
            from shapely.geometry import shape as _shape
            try:
                g = _shape(polygon)
                bbox = list(g.bounds)  # (minx, miny, maxx, maxy)
            except Exception:
                bbox = None
        if bbox and not crop:
            import rasterio
            from rasterio.windows import from_bounds
            from rasterio.warp import transform_bounds
            with rasterio.open(img["path"]) as src:
                b = transform_bounds("EPSG:4326", src.crs, *bbox)
                win = from_bounds(*b, transform=src.transform)
                r0 = max(0, int(win.row_off)); c0 = max(0, int(win.col_off))
                r1 = min(src.height, int(win.row_off + win.height))
                c1 = min(src.width, int(win.col_off + win.width))
                crop = (r0, r1, c0, c1)

        # 裁剪窗口合法性校验（避免越界/零面积导致推理崩溃）
        if crop:
            r0, r1, c0, c1 = [int(v) for v in crop]
            if r1 - r0 < 8 or c1 - c0 < 8:
                raise ValueError(f"解译范围过小（{c1-c0}×{r1-r0} 像元），请扩大范围")
            crop = (r0, r1, c0, c1)

        # 区域 mask（"按行政区/多边形解译"时，区外像元置 0）
        # 关键：用户明确指定了区域时，mask 必须构建成功——静默降级为"不做 mask"
        # 会让面积统计覆盖整个 bbox/整幅影像，却以 succeeded 入库（错值当真值）。
        region_adcode = params.get("region_adcode")
        mask_geoms = None
        if region_adcode:
            from . import regions as regions_mod
            from shapely.geometry import shape
            try:
                fc = regions_mod.boundary(region_adcode)
            except Exception as e:
                raise ValueError(f"行政区 {region_adcode} 边界读取失败：{e}") from e
            if not fc or not fc.get("features"):
                raise ValueError(f"行政区 {region_adcode} 无边界数据，无法按区解译（请改用框选区域）")
            mask_geoms = [shape(f["geometry"]) for f in fc["features"] if f.get("geometry")]
            if not mask_geoms:
                raise ValueError(f"行政区 {region_adcode} 边界为空，无法按区解译")
        if polygon and mask_geoms is None:
            from shapely.geometry import shape
            try:
                g = shape(polygon)
            except Exception as e:
                raise ValueError(f"多边形解析失败：{e}") from e
            if g.is_empty:
                raise ValueError("多边形为空，无法解译")
            mask_geoms = [g]

        # 推理前数据质量检查（仅新任务；BLOCKED 直接阻断）
        quality = _quality_gate(img["path"], params, task_id)

        out_tif = RESULTS_DIR / f"task_{task_id}_class.tif"
        svc = get_service()
        r = svc.infer(
            img["path"], output_tif=out_tif, crop=tuple(crop) if crop else None,
            auto_rgi=auto_rgi, apply_post=apply_post, mask_geoms=mask_geoms,
            progress_cb=_progress_cb_factory(task_id),
        )
        output_bounds = _raster_bounds_4326(out_tif)

        # 真实面积统计（纬度带积分 + 等积重投影交叉验证）
        from .stats import area_stats
        area = area_stats(out_tif)

        db.update_task(task_id, stage="统计入库", progress=0.99)
        csv_path = str(_write_stats_csv(task_id, area))
        # 单事务写完整成果（result + meta + 全部 stat + 任务置成功）：
        # 任一步失败整体回滚，不会留下"result 行存在但 stat 残缺"的半成品
        stats = [
            ("glacier_area_km2", area["glacier_area_km2"], "km2"),
            ("bare_ice_area_km2", area["bare_ice_area_km2"], "km2"),
            ("debris_area_km2", area["debris_area_km2"], "km2"),
            ("debris_ratio", area["debris_ratio"], "ratio"),
            ("rel_diff_pct", area["rel_diff_pct"], "%",
             {"method": area["pixel_area_method"],
              "reprojection": area["reprojection_check_km2"]}),
        ] + [(f"area_km2_{cls}", v, "km2") for cls, v in area["per_class_area_km2"].items()]
        rid = db.create_result_full(
            task_id, class_tif=str(out_tif), csv_path=csv_path,
            model_profile=C.MODEL_PROFILE,
            meta=_build_meta(params, quality,
                             extra={
                                 "imagery_id": img["id"], "task_type": task_type,
                                 "requested_bounds": bbox,
                                 "output_bounds": output_bounds,
                                 "output_shape": r.get("output_shape"),
                             },
                             gee_meta=gee_meta),
            stats=stats, finish_task=True)
        # 任务状态已由 create_result_full 在同一事务中置为 succeeded
    except Exception as e:
        # 兜底：失败状态写入本身也可能失败（DB 被锁/磁盘满），
        # 若不保护会让任务永久停在 running，前端轮询无终点
        try:
            db.update_task(task_id, status="failed", stage="失败",
                           error_msg=f"{e}\n{traceback.format_exc()[:1000]}",
                           finished_at=db.now())
        except Exception:
            try:
                db.update_task(task_id, status="failed", stage="失败")
            except Exception:
                print(f"[worker] 任务 {task_id} 失败但状态写入失败: {e}", flush=True)


def _write_stats_csv(task_id, area):
    import csv
    p = RESULTS_DIR / f"task_{task_id}_stats.csv"
    with open(p, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(["metric", "value", "unit"])
        w.writerow(["glacier_area", area["glacier_area_km2"], "km2"])
        w.writerow(["bare_ice_area", area["bare_ice_area_km2"], "km2"])
        w.writerow(["debris_area", area["debris_area_km2"], "km2"])
        w.writerow(["debris_ratio", area["debris_ratio"], "ratio"])
        for cls, v in area["per_class_area_km2"].items():
            w.writerow([f"area_{cls}", v, "km2"])
    return p


def _raster_bounds_4326(path):
    """栅格范围转 EPSG:4326，用于核对输出与框选范围。"""
    import rasterio
    from rasterio.warp import transform_bounds
    with rasterio.open(str(path)) as src:
        b = src.bounds
        if src.crs is not None and str(src.crs) != "EPSG:4326":
            return list(transform_bounds(str(src.crs), "EPSG:4326", *b))
        return list(b)


def submit(task_id):
    _executor.submit(run_task, task_id)


def recover_stale_tasks():
    """启动时把上次进程遗留的 running/queued 任务标记为失败。

    单 worker 进程重启后这些任务不会再有人执行，若保持 running
    前端会永远轮询不到终点。

    判据（与注释一致）：只回收 started_at/created_at 早于本次启动的任务。
    无条件回收会在多实例（uvicorn --workers N、--reload 子进程）场景下
    误杀另一个进程正在跑的任务。
    """
    try:
        boot_ts = db.now()          # 本次启动时间（UTC ISO，可直接字符串比较）
        with db.get_conn() as conn:
            rows = conn.execute(
                """SELECT id, name FROM task
                   WHERE status IN ('running','queued')
                     AND COALESCE(started_at, created_at) < ?""", (boot_ts,)
            ).fetchall()
            for r in rows:
                conn.execute(
                    "UPDATE task SET status='failed', stage='失败',"
                    " error_msg=?, finished_at=? WHERE id=?",
                    ("服务重启，任务中断（可能是进程退出或机器重启）",
                     db.now(), r["id"]))
        if rows:
            print(f"[worker] 回收了 {len(rows)} 个上次未完成的任务", flush=True)
    except Exception as e:
        print(f"[worker] 回收 stale 任务失败: {e}", flush=True)


def _prepare_gee_imagery(task_id, params):
    """GEE 端融合 16 波段 → 直下 → 注册为影像。返回 imagery 记录。"""
    import uuid

    import rasterio
    from . import gee
    from . import gee_fusion as G

    ok, msg = gee.init_ee()
    if not ok:
        raise ValueError(f"GEE 未就绪：{msg}")

    aoi = {"adcode": params.get("adcode"), "bbox": params.get("bbox")}
    # 多边形选区：GEE 只能按矩形直下，用外接 bbox 下载，
    # 多边形约束在推理阶段由 mask_geoms 保证（输出仅保留区内）
    polygon = params.get("polygon")
    if polygon and not aoi.get("bbox"):
        try:
            from shapely.geometry import shape as _shape_poly
            aoi["bbox"] = list(_shape_poly(polygon).bounds)
        except Exception:
            pass
    if not aoi.get("adcode") and not aoi.get("bbox"):
        raise ValueError("缺少区域参数（adcode / bbox / polygon）")
    geom = gee._geom(aoi)

    b = aoi.get("bbox")
    if not b and aoi.get("adcode"):
        from . import regions as _regions
        _m = _regions.get(aoi["adcode"])
        if _m:
            b = _m["bbox"]
    if b:
        dw, dh = (b[2] - b[0]), (b[3] - b[1])
        if dw > MAX_GEE_DEG or dh > MAX_GEE_DEG:
            raise ValueError(
                f"GEE 直下区域过大（约 {dw*111:.1f}×{dh*111:.1f} km），"
                f"上限约 8×8 km，请改用「框选区域」选局部")

    db.update_task(task_id, stage="GEE 检索影像并按年份/云量梯度放宽", progress=0.08)
    img, meta = G.build_16band(
        geom,
        year=params.get("year"),
        allow_neighbor=params.get("allow_neighbor", True),
        day_range=tuple(params.get("day_range") or (180, 300)),
        cloud_steps=tuple(params.get("cloud_steps") or (10, 20, 30)),
        image_ids=params.get("image_ids"),
        date_ranges=params.get("date_ranges"),
        year_end=params.get("year_end"),
    )
    if img is None:
        raise ValueError(meta.get("error") or "GEE 融合失败（该区域无可用影像）")

    if meta.get("manual"):
        _cond = f"S2 {meta['n_s2']} 景 · 手动选择"
    else:
        _cond = (f"S2 {meta['n_s2']} 景 · {meta['years'][0]}-{meta['years'][1]}"
                 + ("（含邻近年）" if meta.get("neighbor_used") else "")
                 + f" · 云量<{meta['cloud_used']}%")
    import math as _math
    _dpp = 10 / 111320.0
    _W = max(1, int(round((b[2] - b[0]) / _dpp)))
    _H = max(1, int(round((b[3] - b[1]) / _dpp)))
    _nt = max(1, _math.ceil(_W / 760)) * max(1, _math.ceil(_H / 760))
    _est = f"，分 {_nt} 块约 {max(1, _nt) * 45} 秒" if _nt > 1 else ""
    db.update_task(task_id, stage=f"下载融合影像（{_cond}{_est}）", progress=0.18)
    data, _ = G.download_tiff(img, b, scale=10)

    dst = UPLOAD_DIR / f"gee_task{task_id}_{uuid.uuid4().hex[:8]}.tif"
    dst.write_bytes(data)
    try:
        with rasterio.open(dst) as s:
            if s.count != C.IN_CHANNELS:
                raise ValueError(f"导出波段数异常：{s.count} != {C.IN_CHANNELS}")
            iid = db.create_imagery(
                name=f"GEE_{params.get('label') or task_id}_{meta['years'][0]}.tif", source="gee",
                path=str(dst), band_count=s.count, crs=str(s.crs),
                width=s.width, height=s.height, resolution=abs(s.res[0]), aoi_id=None)
    except Exception:
        dst.unlink(missing_ok=True)
        raise
    return db.get_imagery(iid), meta
