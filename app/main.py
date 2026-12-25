# -*- coding: utf-8 -*-
"""FastAPI 主服务：研究区、影像上传、模型、任务、成果、统计、瓦片。

启动：D:/Miniconda_3/envs/gee/python.exe -m uvicorn app.main:app --reload --port 8000
"""
import json
from pathlib import Path

import rasterio
from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from . import db, worker
from .ml import config as C

app = FastAPI(title="Glacier AI Studio API", version="0.1.0")

DATA_DIR = Path(__file__).resolve().parents[1] / "data"
UPLOAD_DIR = DATA_DIR / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
RESULTS_DIR = DATA_DIR / "results"
RESULTS_DIR.mkdir(parents=True, exist_ok=True)


@app.on_event("startup")
def _startup():
    db.init_db()
    from . import validate as _val
    _val.init_table()
    worker.recover_stale_tasks()
    worker.warmup()      # 后台预加载模型，避免演示时首次任务等 30s+


# ---------------- 研究区 ----------------
@app.post("/api/aoi")
def create_aoi(payload: dict):
    name = payload.get("name") or "未命名区域"
    geom = payload.get("geom") or payload.get("geojson")
    bounds = payload.get("bounds")
    aid = db.create_aoi(name, geom, bounds)
    return {"id": aid, "name": name}


@app.get("/api/aoi")
def list_aoi():
    return db.list_aoi()


# ---------------- 影像 ----------------
@app.post("/api/imagery/upload")
async def upload_imagery(file: UploadFile = File(...), aoi_id: int = Form(None)):
    import uuid
    fn = Path(file.filename or "upload.tif").name
    if not fn.lower().endswith((".tif", ".tiff")):
        raise HTTPException(400, "只接受 GeoTIFF (.tif/.tiff)")
    # 唯一文件名，避免同名覆盖已有影像
    stem, suffix = Path(fn).stem, Path(fn).suffix
    unique = f"{stem}_{uuid.uuid4().hex[:8]}{suffix}"
    dst = UPLOAD_DIR / unique
    MAX_BYTES = 2 * 1024 ** 3  # 2 GB 上限
    size = 0
    try:
        with open(dst, "wb") as f:
            while True:
                chunk = await file.read(1 << 20)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_BYTES:
                    f.close()
                    dst.unlink(missing_ok=True)
                    raise HTTPException(413, "文件超过 2GB 上限")
                f.write(chunk)
        with rasterio.open(dst) as src:
            # 波段数白名单（原实现用 >=16，17/20 波段也会被当成可用源）
            if src.count not in (C.IN_CHANNELS, 16):
                raise HTTPException(
                    400, f"波段数不兼容：{src.count}（需要 {C.IN_CHANNELS} 波段"
                         f"或 16 波段源影像）")
            if src.crs is None:
                raise HTTPException(400, "影像缺少坐标系（CRS），无法做空间统计与瓦片")
            # 波段顺序校验：有波段名元数据时必须与模型期望一致，
            # 否则"波段数对但顺序错"会静默产出配色错误、DEM/坡度错位的假正常结果
            descs = [(src.descriptions[i] or "").strip() for i in range(src.count)]
            named = [d for d in descs if d]
            band_check = "unverified"      # 无元数据：无法验证，前端提示
            if len(named) == src.count:
                if src.count == 16:
                    try:
                        picked = [descs[i] for i in C.SRC_IDX16]
                    except IndexError:
                        picked = []
                    if picked == list(C.BAND_NAMES):
                        band_check = "verified"
                    elif any(named):
                        raise HTTPException(
                            400, f"16 波段顺序与模型不符：期望 SRC_IDX16 位置为 "
                                 f"{list(C.BAND_NAMES)}，实际取到 {picked}")
                else:
                    if named == list(C.BAND_NAMES):
                        band_check = "verified"
                    else:
                        raise HTTPException(
                            400, f"波段顺序与模型不符：需要 {list(C.BAND_NAMES)}，"
                                 f"实际为 {named}")
            meta = dict(
                name=fn, source="upload", path=str(dst), band_count=src.count,
                crs=str(src.crs), width=src.width, height=src.height,
                resolution=abs(src.res[0]), aoi_id=aoi_id,
            )
    except HTTPException:
        dst.unlink(missing_ok=True)
        raise
    except Exception as e:
        dst.unlink(missing_ok=True)
        raise HTTPException(400, f"无法读取影像: {e}")
    iid = db.create_imagery(**meta)
    return {"id": iid, **{k: v for k, v in meta.items() if k != "path"},
            "band_check": band_check}


@app.get("/api/imagery")
def list_imagery(include_archived: bool = False):
    return _public(db.list_imagery(include_archived))


@app.get("/api/imagery/{iid}/meta")
def imagery_meta(iid: int):
    """返回影像元数据 + 经纬度范围（供前端定位/框选），不含服务器路径。"""
    img = db.get_imagery(iid)
    if not img:
        raise HTTPException(404, "影像不存在")
    with rasterio.open(img["path"]) as src:
        bounds = list(src.bounds)  # west, south, east, north（src.crs 坐标）
        crs = str(src.crs)
        if crs != "EPSG:4326":
            from rasterio.warp import transform_bounds
            bounds = list(transform_bounds(crs, "EPSG:4326", *bounds))
        meta = {k: v for k, v in img.items() if k != "path"}
        meta.update({"bounds": bounds, "crs": crs,
                     "width": src.width, "height": src.height,
                     "res": abs(src.res[0])})
    return meta


# ---------------- 行政区划（研究区定位） ----------------
@app.get("/api/regions/search")
def region_search(q: str = "", limit: int = 20):
    from . import regions
    return {"query": q, "results": regions.search(q, _clamp_limit(limit, default=20))}


@app.get("/api/regions/children")
def region_children(parent: int = 100000):
    from . import regions
    return {"parent": parent, "results": regions.children(parent)}


@app.get("/api/regions/{adcode}/boundary")
def region_boundary(adcode: int):
    from . import regions
    from fastapi.responses import JSONResponse
    b = regions.boundary(adcode)
    if not b:
        raise HTTPException(404, "未找到该行政区边界")
    return JSONResponse(b)


@app.get("/api/regions/{adcode}/overlap")
def region_overlap(adcode: int, imagery_id: int):
    """行政区与影像的实际（多边形级）重叠检测，避免 bbox 误判。"""
    from . import regions
    img = db.get_imagery(imagery_id)
    if not img:
        raise HTTPException(404, "影像不存在")
    with rasterio.open(img["path"]) as src:
        b = list(src.bounds)
        crs = str(src.crs)
        if crs != "EPSG:4326":
            from rasterio.warp import transform_bounds
            b = list(transform_bounds(crs, "EPSG:4326", *b))
    r = regions.overlap_ratio(adcode, b)
    if r is None:
        raise HTTPException(404, "未找到该行政区")
    return r


# ---------------- GEE 影像查询（P1 第一步，只读不导出） ----------------
@app.get("/api/gee/status")
def gee_status():
    from . import gee
    return gee.status()


@app.post("/api/gee/init")
def gee_init():
    from . import gee
    ok, msg = gee.init_ee()
    return {"ok": ok, "message": msg, "status": gee.status()}


@app.post("/api/gee/search")
def gee_search(payload: dict):
    """查询区域内可用 Sentinel-2 影像。payload: {adcode|bbox, start, end, cloud_max}"""
    from . import gee
    try:
        r = gee.search_s2(
            payload,
            start=payload.get("start"),
            end=payload.get("end"),
            cloud_max=payload.get("cloud_max"),
            limit=payload.get("limit"),
            date_ranges=payload.get("date_ranges"),
        )
    except Exception as e:
        raise HTTPException(400, f"GEE 查询失败: {type(e).__name__}: {e}")
    if not r.get("ok"):
        raise HTTPException(503, r.get("error") or "GEE 未就绪")
    return r


@app.post("/api/gee/pipeline")
def gee_pipeline(payload: dict):
    """一键：GEE 融合 16 波段 → 直下 → 自动推理（异步任务，复用任务系统）。

    payload: {adcode|bbox|polygon, year, allow_neighbor, auto_rgi, apply_post, label}
    （year 为影像年份；缺失会回落到当前年）
    """
    if not payload.get("adcode") and not payload.get("bbox"):
        raise HTTPException(400, "需要 adcode 或 bbox")
    params = {
        "adcode": payload.get("adcode"),
        "bbox": payload.get("bbox"),
        "polygon": payload.get("polygon"),
        "year": payload.get("year"),
        "year_end": payload.get("year_end"),
        "allow_neighbor": payload.get("allow_neighbor", True),
        "day_range": payload.get("day_range"),
        "date_ranges": payload.get("date_ranges"),
        "cloud_steps": payload.get("cloud_steps"),
        "image_ids": payload.get("image_ids"),
        "auto_rgi": payload.get("auto_rgi", True),
        "apply_post": payload.get("apply_post", True),
        "label": payload.get("label"),
    }
    label = payload.get("label") or (f"区域{payload.get('adcode') or 'bbox'}")
    tid = db.create_task(name=f"GEE解译 · {label}", type_="gee", params=params)
    worker.submit(tid)
    return {"task_id": tid, "type": "gee"}


@app.post("/api/change/run")
def change_run(payload: dict):
    """可选功能：两期变化监测。用户自选年份，最小间距 1 年。

    payload: {adcode|bbox, year_t1, year_t2, allow_neighbor, ...}
    S2 数据 2016 起稳定完整，故年份下限 2016。
    """
    from datetime import date
    if not payload.get("adcode") and not payload.get("bbox"):
        raise HTTPException(400, "需要 adcode 或 bbox")
    try:
        y1 = int(payload.get("year_t1"))
        y2 = int(payload.get("year_t2"))
    except (TypeError, ValueError):
        raise HTTPException(400, "年份必须为整数")
    this_year = date.today().year
    if y1 < 2016 or y2 < 2016:
        raise HTTPException(400, "Sentinel-2 从 2016 年起数据稳定完整，年份不能早于 2016")
    if y2 <= y1:
        raise HTTPException(400, "T2 年份必须晚于 T1（最小间距 1 年）")
    if y2 > this_year:
        raise HTTPException(400, f"年份不能超过当前年 {this_year}")

    # 测试/预检模式：走完全相同的校验逻辑，但不创建任务、不执行 GEE 下载
    if payload.get("dry_run"):
        return {"task_id": None, "type": "change", "gap_years": y2 - y1,
                "dry_run": True, "message": "校验通过（dry_run，未创建任务）"}

    params = {
        "adcode": payload.get("adcode"), "bbox": payload.get("bbox"),
        "polygon": payload.get("polygon"), "region_adcode": payload.get("region_adcode"),
        "year_t1": y1, "year_t2": y2,
        "allow_neighbor": payload.get("allow_neighbor", True),
        "day_range": payload.get("day_range") or [180, 300],
        "cloud_steps": payload.get("cloud_steps") or [10, 20, 30],
        "auto_rgi": payload.get("auto_rgi", True),
        "apply_post": payload.get("apply_post", True),
    }
    tid = db.create_task(name=f"变化监测 · {y1}→{y2}", type_="change", params=params)
    worker.submit(tid)
    return {"task_id": tid, "type": "change", "gap_years": y2 - y1}


@app.post("/api/change/from-results")
def change_from_results(payload: dict):
    """用已有两期成果直接做变化分析（无需重新跑 GEE）。

    payload: {result_t1, result_t2} — 两个已成功的成果 ID。
    """
    from . import change as CH
    from .stats import area_stats
    with db.get_conn() as conn:
        r1 = conn.execute("SELECT * FROM result WHERE id=?", (payload.get("result_t1"),)).fetchone()
        r2 = conn.execute("SELECT * FROM result WHERE id=?", (payload.get("result_t2"),)).fetchone()
    if not r1 or not r2:
        raise HTTPException(404, "成果不存在")
    if r1["id"] == r2["id"]:
        raise HTTPException(400, "两期成果不能相同")
    # 两期必须来自成功的单期任务，且模型 profile 一致——
    # 用两个不同模型/口径的分类图算"变化"得出的结论没有意义
    for r in (r1, r2):
        t = db.get_task(r["task_id"])
        if not t or t.get("status") != "succeeded":
            raise HTTPException(400, f"成果#{r['id']} 所属任务未成功，不能用于变化分析")
        if t.get("type") == "change":
            raise HTTPException(400, f"成果#{r['id']} 本身是变化成果，不能作为单期输入")
        if not r["class_tif"] or not Path(r["class_tif"]).exists():
            raise HTTPException(400, f"成果#{r['id']} 的分类栅格不存在")
    p1 = r1["model_profile"] if "model_profile" in r1.keys() else None
    p2 = r2["model_profile"] if "model_profile" in r2.keys() else None
    if p1 and p2 and p1 != p2:
        raise HTTPException(
            400, f"两期成果模型不一致（#{r1['id']}={p1}，#{r2['id']}={p2}），不能直接做变化分析")

    import uuid
    tid = db.create_task(
        name=f"变化监测 · 成果#{r1['id']}→#{r2['id']}", type_="change",
        params={"result_t1": r1["id"], "result_t2": r2["id"], "from_results": True},
    )
    db.update_task(tid, status="running", started_at=db.now(), stage="变化矩阵计算", progress=0.3)
    try:
        change_tif = RESULTS_DIR / f"task_{tid}_change.tif"
        # T2 分类图复制到本任务目录：否则 T2 原任务"重跑"时删文件会把本成果瓦片/下载一起弄坏
        import shutil
        t2_local = RESULTS_DIR / f"task_{tid}_t2_class.tif"
        shutil.copy2(r2["class_tif"], t2_local)
        result = CH.detect_change(r1["class_tif"], str(t2_local), out_tif=change_tif)
        area2 = area_stats(str(t2_local))
        profile_used = p2 or C.MODEL_PROFILE
        rid = db.create_result(
            tid, class_tif=str(t2_local), change_tif=str(change_tif),
            model_profile=profile_used,
        )
        # 追溯元数据：标明来源为已有成果，历史成果不重新做质量检查（决策3）
        # verdict 保持三态契约（PASS + skipped 标记，避免出现枚举外的值）
        db.set_result_meta(rid, {
            "model": {"name": "UNet++", "profile": profile_used,
                      "mIoU": C.MODEL_MIOU if profile_used == C.MODEL_PROFILE else None,
                      "weight_path": str(C.CKPT_PATH) if profile_used == C.MODEL_PROFILE else None},
            "input": {"bands": list(C.BAND_NAMES), "in_channels": C.IN_CHANNELS,
                      "source": "from_results",
                      "result_t1": r1["id"], "result_t2": r2["id"]},
            "params": {}, "preprocess_version": "v1",
            "area_method": "latitude_band_sphere_integral (change matrix)",
            "quality": {"verdict": "PASS", "skipped": True,
                        "reason": "基于已有成果，未重新执行数据质量检查"},
            "task_type": "change",
        })
        # 关联 T2 影像，让分析页的高程/坡度分区统计能找到 DEM/Slope 源
        t2_task = db.get_task(r2["task_id"])
        if t2_task and t2_task.get("imagery_id"):
            db.update_task(tid, imagery_id=t2_task["imagery_id"])
        for k, v in result["areas"].items():
            db.add_stat(rid, k, v, "km2")
        db.add_stat(rid, "change_matrix_json", 0, "json",
                    extra={"matrix": result["matrix"], "matrix_labels": result["matrix_labels"],
                           "pixel_counts": result["pixel_counts"],
                           "change_labels": result["change_labels"],
                           "geometry_aligned": result["geometry_aligned"],
                           "result_t1": r1["id"], "result_t2": r2["id"]})
        db.update_task(tid, status="succeeded", progress=1.0, stage="完成", finished_at=db.now())
        return {"task_id": tid, "type": "change", "result_id": rid}
    except Exception as e:
        db.update_task(tid, status="failed", stage="失败",
                       error_msg=str(e), finished_at=db.now())
        # 失败时清理本任务复制的 T2 栅格与变化图，避免残留半成品文件
        for f in (RESULTS_DIR / f"task_{tid}_t2_class.tif",
                  RESULTS_DIR / f"task_{tid}_change.tif"):
            try:
                Path(f).unlink(missing_ok=True)
            except Exception:
                pass
        raise HTTPException(400, f"变化分析失败: {e}")


def _bounds_4326(tif_path):
    """栅格 bounds 统一转 EPSG:4326（前端地图只接受经纬度）。失败返回 None。"""
    try:
        import rasterio
        from rasterio.warp import transform_bounds
        with rasterio.open(str(tif_path)) as src:
            b = src.bounds
            if src.crs is not None and str(src.crs) != "EPSG:4326":
                b = rasterio.coords.BoundingBox(
                    *transform_bounds(str(src.crs), "EPSG:4326",
                                      b.left, b.bottom, b.right, b.top))
            return [b.left, b.bottom, b.right, b.top]
    except Exception:
        return None


@app.get("/api/tasks/{tid}/change")
def task_change(tid: int):
    """返回变化监测结果：任务状态 + 变化矩阵 + 面积指标。"""
    t = db.get_task(tid)
    if not t:
        raise HTTPException(404, "任务不存在")
    out = {"task": t}
    if t["status"] != "succeeded":
        return out
    r = db.get_result_by_task(tid)
    if not r:
        return out
    stats = db.get_stats(r["id"])
    extra = db.get_stat_extra(r["id"], "change_matrix_json")
    # 两期影像 id（供前端卷帘对比）：从成果 meta 取
    meta = {}
    try:
        meta = json.loads(r["meta_json"]) if r["meta_json"] else {}
    except Exception:
        meta = {}
    out["imagery_t1"] = meta.get("imagery_t1")
    out["imagery_t2"] = meta.get("imagery_t2")
    out["year_t1"] = meta.get("year_t1")
    out["year_t2"] = meta.get("year_t2")
    # 变化图定位范围：从 T2 成果对应影像的元数据取
    # 必须统一转 EPSG:4326：前端直接当经纬度用于地图 center/fitBounds，
    # 投影坐标（如 UTM）原生 bounds 会让地图飞到非法经纬度导致黑屏
    bounds = _bounds_4326(r["change_tif"]) if r["change_tif"] else None
    out["bounds"] = bounds
    out["result"] = {
        "id": r["id"],
        "change_tif": r.get("change_tif"),
        "class_tif": r.get("class_tif"),
        "model_profile": r.get("model_profile"),
        "matrix": extra.get("matrix"),
        "matrix_labels": extra.get("matrix_labels"),
        "pixel_counts": extra.get("pixel_counts"),
                       "change_labels": extra.get("change_labels"),
                       "year_t1": extra.get("year_t1"), "year_t2": extra.get("year_t2"),
                       "result_t1": extra.get("result_t1"), "result_t2": extra.get("result_t2"),
                       "geometry_aligned": extra.get("geometry_aligned", False),
        "areas": {k: v for k, v in stats.items()
                  if k.endswith("_km2") and k in {
                      "glacier_t1_km2", "glacier_t2_km2", "glacier_net_km2",
                      "ice_t1_km2", "ice_t2_km2", "debris_t1_km2", "debris_t2_km2",
                      "debris_net_km2", "ice_to_debris_km2", "debris_to_ice_km2",
                      "stable_ice_km2", "stable_debris_km2"}},
    }
    return out


@app.get("/api/model-info")
def model_info():
    """当前生效的模型方案（前端展示用，避免混淆 8/16 波段结果）。"""
    return {
        "profile": C.MODEL_PROFILE,
        "desc": C.MODEL_DESC,
        "bands": list(C.BAND_NAMES),
        "in_channels": C.IN_CHANNELS,
        "mIoU": C.MODEL_MIOU,
        "ckpt": C.CKPT_PATH.name,
    }


@app.post("/api/tasks/{tid}/rerun")
def rerun_task(tid: int):
    """用当前模型方案重跑指定任务。

    安全约束（原实现有数据丢失风险）：
    1. 只允许重跑已结束的任务（原子抢占状态，运行中返回 409）
    2. 基于已有成果的变化任务（from_results）不支持重跑：其 params 无两期年份，
       重跑必定失败，且旧实现会先删除成果 → 直接拒绝并在变化页重新生成
    3. 不再先 unlink 旧栅格：推理写同一路径会覆盖，先删只会制造"删了却没重生成"的空窗
    """
    t = db.get_task(tid)
    if not t:
        raise HTTPException(404, "任务不存在")
    params = json.loads(t["params_json"]) if t["params_json"] else {}
    if params.get("from_results"):
        raise HTTPException(
            400, "该任务基于已有成果生成，不支持重跑；请到「变化监测」重新选择两期成果")

    # 原子状态抢占：只有 succeeded/failed 能被重跑，防止与运行中的 worker 竞争
    with db.get_conn() as conn:
        cur = conn.execute(
            """UPDATE task SET status='queued', progress=0, stage='重跑排队中',
                      error_msg=NULL, started_at=NULL, finished_at=NULL
               WHERE id=? AND status IN ('succeeded','failed')""", (tid,))
        if cur.rowcount == 0:
            raise HTTPException(409, "任务正在运行或排队中，不能重跑")

    # 只清 DB 记录（stat + result），栅格文件留给推理覆盖写
    removed = 0
    with db.get_conn() as conn:
        rows = conn.execute("SELECT id FROM result WHERE task_id=?", (tid,)).fetchall()
        for r in rows:
            conn.execute("DELETE FROM stat WHERE result_id=?", (r["id"],))
            conn.execute("DELETE FROM result WHERE id=?", (r["id"],))
            removed += 1
    worker.submit(tid)
    return {"task_id": tid, "removed_results": removed,
            "model": C.MODEL_PROFILE, "in_channels": C.IN_CHANNELS}


# ---------------- 模型 ----------------
@app.get("/api/models")
def list_models():
    return db.list_models()


# ---------------- 任务 ----------------
@app.post("/api/tasks")
def create_task(payload: dict):
    name = payload.get("name") or "冰川解译任务"
    imagery_id = payload.get("imagery_id")
    task_type_in = payload.get("type", "local")
    if task_type_in not in ("local", "gee", "change"):
        raise HTTPException(400, f"不支持的任务类型: {task_type_in}")
    if task_type_in == "local":
        if not imagery_id:
            raise HTTPException(400, "本地解译任务必须指定 imagery_id")
        if not db.get_imagery(int(imagery_id)):
            raise HTTPException(404, f"影像不存在: {imagery_id}")
    model = db.get_model(payload.get("model_id"))
    if not model:
        raise HTTPException(400, "无可用模型")
    params = {
        "crop": payload.get("crop"),
        "bbox": payload.get("bbox"),
        "polygon": payload.get("polygon"),
        "region_adcode": payload.get("region_adcode"),
        "auto_rgi": payload.get("auto_rgi", True),
        "apply_post": payload.get("apply_post", True),
        # GEE 任务必传：缺失会被静默回落到"当前年"，导致年份与用户选择不符
        "year": payload.get("year"),
        "year_end": payload.get("year_end"),
        "allow_neighbor": payload.get("allow_neighbor", True),
        "day_range": payload.get("day_range"),
        "date_ranges": payload.get("date_ranges"),
        "image_ids": payload.get("image_ids"),
        "cloud_steps": payload.get("cloud_steps"),
    }
    tid = db.create_task(name, aoi_id=payload.get("aoi_id"), imagery_id=imagery_id,
                         model_id=model["id"], type_=payload.get("type", "local"), params=params)
    worker.submit(tid)  # 后台线程，真实执行
    return {"task_id": tid, "status": "queued"}


@app.get("/api/tasks/{tid}")
def get_task(tid: int):
    t = db.get_task(tid)
    if not t:
        raise HTTPException(404, "任务不存在")
    return t


_PATH_KEYS = ("path", "class_tif", "change_tif", "csv_path",
              "vector_geojson", "preview_png")


def _public(d):
    """去掉服务器绝对路径字段（演示/局域网访问时不应暴露本机目录结构）。"""
    if d is None:
        return None
    if isinstance(d, list):
        return [_public(x) for x in d]
    return {k: v for k, v in dict(d).items() if k not in _PATH_KEYS}


def _clamp_limit(v, default: int = 100, hi: int = 500) -> int:
    """列表接口 limit 上下界校验：SQLite 负数 LIMIT = 无限制（可拉全表），必须夹紧。"""
    try:
        n = int(v)
    except (TypeError, ValueError):
        return default
    return max(1, min(n, hi))


@app.get("/api/tasks")
def list_tasks(limit: int = 100):
    return db.list_tasks(_clamp_limit(limit))


# ---------------- 成果 / 统计 ----------------
@app.get("/api/results")
def list_results(limit: int = 100):
    return _public(db.list_results(_clamp_limit(limit)))


@app.get("/api/tasks/{tid}/result")
def task_result(tid: int):
    r = db.get_result_by_task(tid)
    if not r:
        raise HTTPException(404, "该任务尚无成果")
    out = _public(r)
    out["stats"] = db.get_stats(r["id"])
    out["bounds"] = _bounds_4326(r["class_tif"]) if r.get("class_tif") else None
    t = db.get_task(tid)
    if t:
        try:
            params = json.loads(t.get("params_json") or "{}")
        except Exception:
            params = {}
        requested = params.get("bbox")
        polygon = params.get("polygon")
        if not requested and polygon:
            try:
                from shapely.geometry import shape as _shape
                requested = list(_shape(polygon).bounds)
            except Exception:
                requested = None
        out["requested_bounds"] = requested
    out["output_shape"] = None
    if r.get("class_tif") and Path(r["class_tif"]).exists():
        with rasterio.open(r["class_tif"]) as src:
            out["output_shape"] = [src.height, src.width]
    return out


@app.get("/api/results/{rid}/stats")
def result_stats(rid: int):
    """统计指标 + 追溯元数据（meta：模型/权重SHA256/质量结论/参数/面积方法）。"""
    st = db.get_stats(rid)
    meta = db.get_result_meta(rid)
    if meta:
        st["meta"] = meta
    return st


def _analysis_context(rid: int):
    """读取分析图版所需的成果、任务和关联影像，并统一校验路径。"""
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "成果不存在")
    r = dict(row)
    t = db.get_task(r["task_id"])
    img = db.get_imagery(t["imagery_id"]) if t and t.get("imagery_id") else None
    if not r.get("class_tif") or not Path(r["class_tif"]).exists():
        raise HTTPException(404, "分类栅格不存在")
    if not img or not Path(img["path"]).exists():
        raise HTTPException(404, "关联影像不存在")
    return r, t, img


@app.get("/api/results/{rid}/analysis-summary")
def result_analysis_summary(rid: int):
    """专题分析图版的短摘要；全部由真实统计规则生成。"""
    from .analysis import brief_summary

    stats = db.get_stats(rid)
    if not stats:
        raise HTTPException(404, "该成果没有统计指标")
    zones = result_zonal(rid, "elevation", 0).get("zones", [])
    out = brief_summary(stats, zones)
    out["result_id"] = rid
    return out


@app.get("/api/results/{rid}/terrain-overlay.png")
def result_terrain_overlay(
    rid: int, kind: str = "elevation", lower: float = -1e9, upper: float = 1e9,
):
    """指定高程/坡度区间内的分类覆盖图，供地图与图表联动。"""
    import math
    import numpy as np
    from fastapi.responses import Response
    from PIL import Image
    from rasterio.enums import Resampling

    from .analysis import terrain_grid

    if kind not in ("elevation", "slope"):
        raise HTTPException(400, "kind 只支持 elevation / slope")
    if not math.isfinite(lower) or not math.isfinite(upper) or lower >= upper:
        raise HTTPException(400, "lower 必须小于 upper")
    r, _, img = _analysis_context(rid)
    with rasterio.open(r["class_tif"]) as src:
        scale = min(1.0, 1400.0 / max(src.width, src.height))
        out_h = max(1, int(round(src.height * scale)))
        out_w = max(1, int(round(src.width * scale)))
        cls = src.read(
            1, out_shape=(out_h, out_w), resampling=Resampling.nearest)
    try:
        terrain = terrain_grid(
            r["class_tif"], img["path"], kind, out_shape=(out_h, out_w))
    except Exception as e:
        raise HTTPException(500, f"地形覆盖图生成失败: {e}")
    mask = np.isfinite(terrain) & (terrain >= lower) & (terrain < upper)
    mask &= (cls == 1) | (cls == 2)
    rgba = np.zeros((out_h, out_w, 4), dtype=np.uint8)
    rgba[(cls == 1) & mask] = (56, 189, 248, 225)
    rgba[(cls == 2) & mask] = (251, 146, 60, 235)
    from io import BytesIO
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG", optimize=True)
    bounds = _bounds_4326(r["class_tif"]) or []
    return Response(
        content=buf.getvalue(), media_type="image/png",
        headers={
            "Cache-Control": "public, max-age=600",
            "X-Image-Bounds": ",".join(str(v) for v in bounds),
        },
    )


@app.get("/api/results/{rid}/terrain-context")
def result_terrain_context(rid: int):
    """区域尺度地形上下文；只有面积和起伏达标时才启用坡向图版。"""
    from .analysis import terrain_context

    r, _, img = _analysis_context(rid)
    try:
        out = terrain_context(r["class_tif"], img["path"])
    except Exception as e:
        raise HTTPException(500, f"地形尺度分析失败: {e}")
    out["result_id"] = rid
    return out


@app.get("/api/analysis/series")
def analysis_series(result_id: int, min_overlap: float = 0.8, max_points: int = 5):
    """查找并计算同区域多期单成果序列。"""
    from .analysis import find_result_series

    try:
        return find_result_series(
            result_id,
            min_overlap=max(0.5, min(float(min_overlap), 1.0)),
            max_points=max(2, min(int(max_points), 8)),
        )
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:
        raise HTTPException(500, f"多期分析失败: {e}")


# ---------------- 高程/坡度分布密度（逐像元，面积加权） ----------------
@app.get("/api/results/{rid}/distribution")
def result_distribution(rid: int, kind: str = "elevation", bins: int = 20):
    """逐像元统计裸冰/表碛在地形因子上的面积分布与密度。

    与分带统计（zonal）的区别：这里按像元值直接分箱，输出概率密度，
    能回答"分布形态/集中区间"这类分带柱状图答不了的问题。
    面积口径仍走 row_pixel_area_m2，与全平台一致。
    """
    import uuid as _uuid

    import numpy as np
    import rasterio
    from rasterio.warp import Resampling, reproject, transform_bounds
    from rasterio.windows import from_bounds

    from .stats.area import row_pixel_area_m2

    if kind not in ("elevation", "slope"):
        raise HTTPException(400, "kind 只支持 elevation / slope")
    bins = max(5, min(int(bins), 60))

    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "成果不存在")
    r = dict(row)
    if not r.get("class_tif") or not Path(r["class_tif"]).exists():
        raise HTTPException(404, "分类栅格不存在")
    t = db.get_task(r["task_id"])
    img = db.get_imagery(t["imagery_id"]) if t and t.get("imagery_id") else None
    if not img or not Path(img["path"]).exists():
        raise HTTPException(404, "关联影像不存在")
    idx_local = C.IDX_DEM if kind == "elevation" else C.IDX_SLOPE
    tmp = Path(r["class_tif"]).parent / f"_dist_{rid}_{kind}_{_uuid.uuid4().hex[:6]}.tif"
    try:
        with rasterio.open(r["class_tif"]) as cs:
            H, W = cs.height, cs.width
            cls = cs.read(1)
            dst_t, dst_crs, prof = cs.transform, cs.crs, cs.profile.copy()
            with rasterio.open(img["path"]) as src:
                if src.count == C.IN_CHANNELS:
                    idx = idx_local + 1
                elif src.count >= 16:
                    idx = C.SRC_IDX16[idx_local] + 1
                else:
                    raise HTTPException(400, "源影像波段数无法定位地形通道")
                wb = transform_bounds(str(dst_crs), str(src.crs), *cs.bounds)
                win = from_bounds(*wb, transform=src.transform)
                arr = src.read(idx, window=win).astype(np.float32)
                src_t, src_crs = src.window_transform(win), src.crs
            val = np.full((H, W), np.nan, dtype=np.float32)
            reproject(arr, val, src_transform=src_t, src_crs=src_crs,
                      dst_transform=dst_t, dst_crs=dst_crs,
                      resampling=Resampling.bilinear)
        with rasterio.open(r["class_tif"]) as cs_area:
            area_per_px = row_pixel_area_m2(cs_area)   # 传 dataset，不是路径字符串
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(500, f"分布统计失败: {e}")
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass

    valid = np.isfinite(val)
    # 坡度栅格可能含 inf（DEM 派生副产物），必须取有限值的 min/max，
    # 否则 np.linspace(inf, ...) 产生非有限数，FastAPI JSON 序列化会 500
    finite = val[valid]
    lo = float(np.min(finite)) if finite.size else 0.0
    hi = float(np.max(finite)) if finite.size else 1.0
    if hi <= lo:
        hi = lo + 1.0
    edges = np.linspace(lo, hi, bins + 1)
    width = float(edges[1] - edges[0])
    centers = [(float(edges[i]) + float(edges[i + 1])) / 2 for i in range(bins)]

    # 按行广播面积（km²）
    area_grid = np.repeat(area_per_px[:, None] / 1e6, W, axis=1)
    out = {"kind": kind, "unit": "m" if kind == "elevation" else "°",
           "bins": bins, "bin_width": width, "range": [lo, hi],
           "centers": centers, "area_method": "latitude_band_sphere_integral"}

    for cls_val, key in ((1, "bare_ice"), (2, "debris")):
        mask = valid & (cls == cls_val)
        idxs = np.clip(np.digitize(val[mask], edges) - 1, 0, bins - 1)
        a = area_grid[mask]
        area_bins = np.bincount(idxs, weights=a, minlength=bins)
        px_bins = np.bincount(idxs, minlength=bins)
        total = float(area_bins.sum())
        density = (area_bins / (total * width)).tolist() if total > 0 else [0.0] * bins
        out[key] = [{"center": round(float(centers[i]), 2),
                     "area_km2": round(float(area_bins[i]), 6),
                     "pixels": int(px_bins[i]),
                     "density": round(float(density[i]), 8)} for i in range(bins)]
        out[key + "_total_km2"] = round(total, 6)
    return out


# ---------------- 模型不确定性（归一化熵） ----------------
@app.get("/api/results/{rid}/uncertainty")
def result_uncertainty(rid: int):
    """预测不确定性统计（U = H/log3）。熵不是错误率，界面需注明。"""
    from . import uncertainty as UN
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    p = UN.prob_path_for(r["task_id"])
    if not p.exists():
        raise HTTPException(
            400, "该成果没有概率栅格（旧版本推理未保存概率）。重跑该任务即可生成。")
    try:
        return UN.stats(p, r.get("class_tif"))
    except Exception as e:
        raise HTTPException(500, f"不确定性统计失败: {e}")


@app.get("/api/results/{rid}/uncertainty.png")
def result_uncertainty_thumb(rid: int):
    """整幅熵缩略图（分析页展示用，免起瓦片服务）。"""
    from . import uncertainty as UN
    from fastapi.responses import Response
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    p = UN.prob_path_for(r["task_id"])
    if not p.exists():
        raise HTTPException(400, "该成果没有概率栅格，请先重跑任务")
    try:
        png = UN.thumb_png(p, class_tif=r.get("class_tif"))
    except Exception as e:
        raise HTTPException(500, f"熵图渲染失败: {e}")
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=600"})


@app.get("/tiles/uncertainty/{rid}/{z}/{x}/{y}.png")
def uncertainty_tile(rid: int, z: int, x: int, y: int):
    """不确定性瓦片：蓝=低熵（确定），红=高熵（模型犹豫）。"""
    from io import BytesIO

    from fastapi.responses import Response
    from PIL import Image

    from . import uncertainty as UN

    _check_tile_xyz(z, x, y)
    with db.get_conn() as conn:
        r = conn.execute(
            "SELECT task_id, class_tif FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    p = UN.prob_path_for(r["task_id"])
    if not p.exists():
        raise HTTPException(404, "该成果没有概率栅格")
    w, s, e, n = _tile_bounds_lonlat(z, x, y)
    try:
        rgba = UN.render_u_rgba(
            p, (w, s, e, n), shape=(256, 256), class_tif=r.get("class_tif"))
    except Exception as ex:
        raise HTTPException(500, f"熵瓦片读取失败: {ex}")
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=600"})


# ---------------- 验证样本库（跨成果持久积累） ----------------
@app.post("/api/validate/submit")
def validate_submit(payload: dict):
    """提交/更新一个人工判读点位。lat/lon/annotator 唯一，重复即更新。"""
    from . import validate as VAL
    try:
        out = VAL.submit(
            payload.get("lat"), payload.get("lon"), payload.get("truth"),
            pred=payload.get("pred"), result_id=payload.get("result_id"),
            annotator=(payload.get("annotator") or "anonymous")[:40],
            note=(payload.get("note") or "")[:200])
        return out
    except (TypeError, ValueError) as e:
        raise HTTPException(400, f"参数无效: {e}")


@app.get("/api/validate/inventory")
def validate_inventory(annotator: str = None):
    from . import validate as VAL
    return VAL.inventory(annotator)


@app.get("/api/validate/accuracy")
def validate_accuracy(annotator: str = None):
    from . import validate as VAL
    return VAL.accuracy(annotator)


@app.get("/api/validate/near")
def validate_near(lat: float, lon: float, radius_m: float = 200):
    from . import validate as VAL
    return {"near": VAL.near(lat, lon, radius_m)}


# ---------------- 专题监测报告（PDF） ----------------
@app.get("/api/results/{rid}/report.pdf")
def result_report(rid: int):
    """生成/返回该成果的 PDF 专题报告。

    缓存策略：报告文件比对成果创建时间更新的，直接复用（避免每次点都重算 3-5 秒）。
    """
    from fastapi.responses import FileResponse
    from . import report as RP

    with db.get_conn() as conn:
        r = conn.execute("SELECT id, created_at FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    out = RP.RESULTS_DIR / f"report_{rid}.pdf"
    try:
        fresh = out.exists() and out.stat().st_mtime > 0
        if fresh:
            import datetime as _dt
            # 报告模板/代码更新后应重生成：以成果创建时间与 report.py 修改时间的较大者为基准
            try:
                created = _dt.datetime.fromisoformat(str(r["created_at"])).timestamp()
            except Exception:
                created = 0
            try:
                src_mtime = Path(RP.__file__).stat().st_mtime
            except Exception:
                src_mtime = 0
            # 后补的精度核验也应触发重生成（否则报告缺该次核验）
            acc_ts = 0
            try:
                _mj = db.get_result_meta(rid) or {}
                _ev = ((_mj.get("accuracy") or {}).get("evaluated_at"))
                if _ev:
                    acc_ts = _dt.datetime.fromisoformat(str(_ev)).timestamp()
            except Exception:
                acc_ts = 0
            fresh = out.stat().st_mtime >= max(created, src_mtime, acc_ts)
        if not fresh:
            RP.build_report(rid, out)
    except Exception as e:
        raise HTTPException(500, f"报告生成失败: {e}")
    return FileResponse(str(out), media_type="application/pdf",
                        filename=f"冰川监测报告_{rid}.pdf")


# ---------------- 变化斑块（连通域 + 面积对账） ----------------
def _patch_ctx(rid):
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    if not r.get("change_tif") or not Path(r["change_tif"]).exists():
        raise HTTPException(404, "该成果没有变化栅格（仅变化监测成果支持斑块提取）")
    return r


@app.get("/api/results/{rid}/patches")
def result_patches(rid: int, min_pixels: int = 9):
    """变化斑块清单（按面积降序）。面积口径与转移矩阵一致，可逐类型对账。"""
    from . import change_patches as CP
    r = _patch_ctx(rid)
    min_pixels = max(1, min(int(min_pixels), 1000))
    try:
        out = CP.extract_patches(r["change_tif"], min_pixels=min_pixels)
    except Exception as e:
        raise HTTPException(500, f"斑块提取失败: {e}")
    # 附上矩阵，便于前端展示"斑块 vs 矩阵"对账
    extra = db.get_stat_extra(rid, "change_matrix_json")
    if extra:
        out["matrix"] = extra.get("matrix")
        out["matrix_labels"] = extra.get("matrix_labels")
    out["result_id"] = rid
    return out


@app.get("/api/results/{rid}/patches.geojson")
def result_patches_geojson(rid: int, min_pixels: int = 9):
    """斑块 GeoJSON 下载（可直接拖进 QGIS）。"""
    from . import change_patches as CP
    from fastapi.responses import Response
    r = _patch_ctx(rid)
    try:
        fc = CP.patches_geojson(r["change_tif"], min_pixels=max(1, int(min_pixels)))
    except Exception as e:
        raise HTTPException(500, f"矢量导出失败: {e}")
    import json as _json
    return Response(content=_json.dumps(fc, ensure_ascii=False),
                    media_type="application/geo+json",
                    headers={"Content-Disposition":
                             f'attachment; filename="patches_{rid}.geojson"'})


# ---------------- 精度核验（分层抽样 + 目视判读） ----------------
# 抽样点按 seed 确定性生成，前后端用同一 seed 即可定位到同一批点，
# 无需在服务端存抽样状态（判读结果只需回传逐点真值）。
def _accuracy_ctx(rid):
    from . import accuracy as ACC
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    if not r.get("class_tif") or not Path(r["class_tif"]).exists():
        raise HTTPException(404, "该成果的分类栅格不存在，无法核验")
    t = db.get_task(r["task_id"])
    img = db.get_imagery(t["imagery_id"]) if t and t.get("imagery_id") else None
    return ACC, r, (img["path"] if img else None)


@app.get("/api/results/{rid}/accuracy/samples")
def accuracy_samples(rid: int, n: int = 20, seed: int = 42):
    """分层抽样：按预测类别（裸冰/表碛/背景）各抽 n 个点。"""
    ACC, r, _ = _accuracy_ctx(rid)
    n = max(3, min(int(n), 60))
    pts = ACC.sample_points(r["class_tif"], n_per_class=n, seed=seed)
    # 行列号 → 经纬度（验证样本库按地理位置去重，跨成果复用）
    import rasterio as _rio
    with _rio.open(r["class_tif"]) as cs:
        for pt in pts:
            lon, lat = cs.transform * (pt["col"] + 0.5, pt["row"] + 0.5)
            pt["lat"], pt["lon"] = round(float(lat), 6), round(float(lon), 6)
    return {"result_id": rid, "n_per_class": n, "seed": seed,
            "count": len(pts),
            "classes": {str(k): v for k, v in ACC.CLASS_CN.items()},
            "points": pts}


@app.get("/api/results/{rid}/accuracy/sample/{idx}.png")
def accuracy_sample_img(rid: int, idx: int, n: int = 20, seed: int = 42):
    """单个样本的并排图（左：影像真彩色，右：预测分类）。"""
    from fastapi.responses import Response
    ACC, r, img_path = _accuracy_ctx(rid)
    pts = ACC.sample_points(r["class_tif"], n_per_class=max(3, min(int(n), 60)), seed=seed)
    if idx < 0 or idx >= len(pts):
        raise HTTPException(404, "样本序号越界")
    pt = pts[idx]
    try:
        png = ACC.render_sample(r["class_tif"], img_path, pt["row"], pt["col"])
    except Exception as e:
        raise HTTPException(500, f"样本图生成失败: {e}")
    return Response(content=png, media_type="image/png",
                    headers={"Cache-Control": "public, max-age=600"})


@app.post("/api/results/{rid}/accuracy")
def accuracy_submit(rid: int, payload: dict):
    """提交判读结果：{seed, n_per_class, labels: [{idx, pred, truth}]}"""
    ACC, r, _ = _accuracy_ctx(rid)
    labels = payload.get("labels") or []
    if not labels:
        raise HTTPException(400, "没有判读记录")
    # 各类别图幅像元数（用于面积加权 OA，按预测类别分层）
    class_areas = None
    try:
        import numpy as _np
        import rasterio as _rio
        with _rio.open(r["class_tif"]) as _cs:
            _arr = _cs.read(1)
        class_areas = {c: int((_arr == c).sum()) for c in (0, 1, 2)}
    except Exception:
        class_areas = None
    m = ACC.metrics(labels, class_areas=class_areas)
    if not m.get("n"):
        raise HTTPException(400, "有效判读记录为 0（truth 需为 0/1/2）")
    body = {"oa": m["oa"], "oa_weighted": m.get("oa_weighted"),
            "class_weights": m.get("class_weights"),
            "kappa": m["kappa"], "n": m["n"],
            "per_class": m["per_class"], "matrix": m["matrix"],
            "seed": payload.get("seed"), "n_per_class": payload.get("n_per_class"),
            "labels": [{"idx": x.get("idx"), "pred": x.get("pred"),
                        "truth": x.get("truth")} for x in labels],
            "method": "stratified_random_sampling + visual_interpretation",
            "oa_weighted_method": "area_weighted_by_map_class",
            "evaluated_at": db.now()}
    with db.get_conn() as conn:
        ACC.save_accuracy(conn, rid, body)
    return body


@app.get("/api/results/{rid}/accuracy")
def accuracy_get(rid: int):
    """读取已保存的核验结果。未核验返回 200 + exists=false（避免前端 404 被当成资源错误）。"""
    extra = db.get_stat_extra(rid, "accuracy_json")
    if not extra:
        return {"exists": False, "result_id": rid}
    return dict(extra, exists=True)


@app.get("/api/results/{rid}/meta")
def result_meta(rid: int):
    """单独的追溯元数据端点（历史成果可能没有 meta，返回 null）。"""
    meta = db.get_result_meta(rid)
    if not meta:     # db 层无 meta 时返回空 dict
        raise HTTPException(404, "该成果没有追溯元数据（历史成果未记录）")
    return meta


ZONAL_ZONES = {
    "elevation": [(0, 3000), (3000, 3500), (3500, 4000), (4000, 4500),
                  (4500, 5000), (5000, 5500), (5500, 9000)],
    "slope": [(0, 5), (5, 15), (15, 25), (25, 35), (35, 45), (45, 91)],
}


@app.get("/api/results/{rid}/zonal")
def result_zonal(rid: int, kind: str = "elevation", step: int = 0):
    """按高程/坡度分区统计（真实栅格计算，非估算）。

    高程默认固定按 100m 动态分箱，避免 500m 粗档掩盖区间形态；
    坡度可按 step 细分（如 5°）。step>0 时按该步长动态分箱。
    为什么需要：5km 级研究区高程跨度常只有 1–2km，粗档会只剩 2–3 档，
    不足以画出高程—面积曲线（Hypsometry）的形态。
    """
    import numpy as np
    from rasterio.warp import reproject, Resampling
    from rasterio.windows import from_bounds
    from .stats import zonal_stats

    if kind not in ZONAL_ZONES:
        raise HTTPException(400, "kind 只支持 elevation / slope")
    step = int(step or 0)
    # 高程分带的统一展示/摘要口径：未显式传 step 时也按 100m。
    if kind == "elevation" and step <= 0:
        step = 100
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "成果不存在")
    r = dict(row)
    t = db.get_task(r["task_id"])
    img = db.get_imagery(t["imagery_id"]) if t else None
    if not img:
        raise HTTPException(404, "关联影像不存在")

    idx_local = C.IDX_DEM if kind == "elevation" else C.IDX_SLOPE
    import uuid as _uuid
    tmp = RESULTS_DIR / f"_zonal_{rid}_{kind}_{_uuid.uuid4().hex[:8]}.tif"
    try:
        with rasterio.open(r["class_tif"]) as cs:
            H, W = cs.height, cs.width
            dst_t, dst_crs, profile = cs.transform, cs.crs, cs.profile.copy()
            with rasterio.open(img["path"]) as src:
                from rasterio.warp import transform_bounds
                # 源影像可能是 16 波段（历史影像），也可能是当前 profile 的 N 波段（GEE 产物）
                if src.count == C.IN_CHANNELS:
                    idx = idx_local + 1                 # 1-based
                elif src.count >= 16:
                    idx = C.SRC_IDX16[idx_local] + 1    # 映射回 16 波段源的位置
                else:
                    raise HTTPException(
                        400, f"源影像波段数 {src.count} 无法定位 DEM/坡度通道")
                wb = transform_bounds(str(dst_crs), str(src.crs), *cs.bounds)
                win = from_bounds(*wb, transform=src.transform)
                arr = src.read(idx, window=win).astype(np.float32)
                src_t = src.window_transform(win)
                src_crs = src.crs
            dst = np.full((H, W), np.nan, dtype=np.float32)
            reproject(arr, dst, src_transform=src_t, src_crs=src_crs,
                      dst_transform=dst_t, dst_crs=dst_crs,
                      resampling=Resampling.bilinear)
            profile.update(count=1, dtype="float32", nodata=np.nan, compress="deflate")
            with rasterio.open(tmp, "w", **profile) as d:
                d.write(dst, 1)
        if step and step > 0:
            lo_lim, hi_lim = (50, 500) if kind == "elevation" else (1, 15)
            st = max(lo_lim, min(int(step), hi_lim))
            with rasterio.open(tmp) as zs:
                a = zs.read(1, masked=True).compressed()
            # 坡度通道可能存在 inf（原始 DEM 异常/重采样产生），必须剔除后再取 min/max，
            # 否则 floor(inf/step) 直接 OverflowError
            a = a[np.isfinite(a)]
            if a.size == 0:
                raise HTTPException(400, "地形通道无有效值（DEM/坡度全为 NoData）")
            lo = float(np.floor(float(a.min()) / st) * st)
            hi = float(np.ceil(float(a.max()) / st) * st)
            n = int(round((hi - lo) / st))
            if n <= 0:
                raise HTTPException(400, f"地形范围过窄（{a.min():.0f}–{a.max():.0f}），"
                                         f"无法按 {st} 分箱")
            n = min(n, 60)                      # 上限保护
            zones = [(lo + i * st, lo + (i + 1) * st) for i in range(n)]
            unit = "m" if kind == "elevation" else "°"
            rows = zonal_stats(r["class_tif"], tmp, zones)
            return {"kind": kind, "unit": unit, "step": st, "zones": rows,
                    "range": [lo, hi]}
        zones = ZONAL_ZONES[kind]
        rows = zonal_stats(r["class_tif"], tmp, zones)
        return {"kind": kind, "unit": "m" if kind == "elevation" else "°", "zones": rows}
    finally:
        try:
            tmp.unlink(missing_ok=True)
        except Exception:
            pass


@app.get("/api/dashboard")
def dashboard():
    return db.dashboard_summary()


# ---------------- 下载 ----------------
def _ensure_geojson(r):
    """确保该成果的 GeoJSON 已生成并落盘，返回路径。"""
    from .vector import vectorize
    p = r.get("vector_geojson")
    if p and Path(p).exists() and Path(p).stat().st_size > 10:
        return Path(p)
    ct = r.get("class_tif")
    if not ct or not Path(ct).exists():
        raise HTTPException(404, "分类栅格不存在，无法生成矢量")
    out = RESULTS_DIR / f"task_{r['task_id']}_class.geojson"
    try:
        fc, vstats = vectorize(ct, out_path=out)
    except ValueError as e:
        # 投影坐标成果不支持矢量化 → 400 说明原因，而不是 500 堆栈
        raise HTTPException(400, f"无法矢量化: {e}")
    with db.get_conn() as conn:
        conn.execute("UPDATE result SET vector_geojson=? WHERE id=?", (str(out), r["id"]))
    return out


@app.post("/api/results/{rid}/vectorize")
def vectorize_result(rid: int, simplify_ratio: float = 0.25, min_area_km2: float = 0.0):
    """生成/刷新矢量化 GeoJSON，返回几何统计（用于核对面积一致性）。"""
    from .vector import vectorize
    simplify_ratio = max(0.0, min(float(simplify_ratio), 100.0))
    min_area_km2 = max(0.0, float(min_area_km2))
    with db.get_conn() as conn:
        row = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "成果不存在")
    r = dict(row)
    out = RESULTS_DIR / f"task_{r['task_id']}_class.geojson"
    try:
        fc, vstats = vectorize(r["class_tif"], out_path=out,
                               simplify_ratio=simplify_ratio, min_area_km2=min_area_km2)
    except ValueError as e:
        # 投影坐标成果暂不支持矢量化：返回 400 说明原因，而不是 500
        raise HTTPException(400, f"无法矢量化: {e}")
    with db.get_conn() as conn:
        conn.execute("UPDATE result SET vector_geojson=? WHERE id=?", (str(out), rid))
    vstats["path"] = str(out)
    vstats["bytes"] = out.stat().st_size
    return vstats


@app.get("/api/results/{rid}/download")
def download_result(rid: int, type: str = "tif"):
    with db.get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE id=?", (rid,)).fetchone()
    if not r:
        raise HTTPException(404, "成果不存在")
    r = dict(r)
    if type == "geojson":
        p = _ensure_geojson(r)
        return FileResponse(str(p), media_type="application/geo+json",
                            filename=f"glacier_task{r['task_id']}.geojson")
    key = {"tif": "class_tif", "csv": "csv_path"}.get(type)
    if not key or not r.get(key):
        raise HTTPException(400, f"不支持的下载类型: {type}")
    p = Path(r[key])
    if not p.exists():
        raise HTTPException(404, "文件不存在")
    return FileResponse(str(p), filename=p.name)


# ---------------- 瓦片（MVP 自写，P1 换 TiTiler） ----------------
from functools import lru_cache as _lru_cache


@_lru_cache(maxsize=128)
def _tile_global_range(path_str: str, mtime: float):
    """整幅影像 2/98 分位拉伸范围（模块级缓存，key=路径+修改时间）。

    必须定义在模块级：若定义在请求函数内部，每次请求都会新建缓存对象，
    命中率为 0，地图平移时几十个瓦片会各自重读整幅影像。
    """
    import numpy as np
    with rasterio.open(path_str) as s:
        scale = max(1, max(s.width, s.height) // 1200)
        h = max(1, s.height // scale)
        w = max(1, s.width // scale)
        arr = s.read([1, 2, 3], out_shape=(3, h, w)).astype(np.float32)
    out = []
    for i in range(3):
        v = arr[i][arr[i] > 0]
        out.append(tuple(float(x) for x in np.percentile(v, [2, 98]))
                   if v.size > 50 else (0.0, 4000.0))
    return out


def _check_tile_xyz(z, x, y):
    """瓦片坐标校验：越界返回 400 而不是 200 空白瓦片。"""
    if z < 0 or z > 24:
        raise HTTPException(400, f"zoom 越界: z={z}")
    n = 1 << z
    if not (0 <= x < n and 0 <= y < n):
        raise HTTPException(400, f"瓦片坐标越界: z={z} x={x} y={y}（合法范围 0..{n-1}）")


def _tile_bounds_lonlat(z, x, y):
    import numpy as np
    n = 2 ** z
    lon1 = x / n * 360.0 - 180.0
    lon2 = (x + 1) / n * 360.0 - 180.0
    lat1 = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * y / n))))
    lat2 = np.degrees(np.arctan(np.sinh(np.pi * (1 - 2 * (y + 1) / n))))
    return lon1, lat2, lon2, lat1  # west, south, east, north


@app.get("/tiles/{result_id}/{z}/{x}/{y}.png")
def tile(result_id: int, z: int, x: int, y: int):
    """分类结果瓦片（蓝=裸冰, 橙=表碛, 背景透明）。"""
    from io import BytesIO
    import numpy as np
    from PIL import Image
    from rasterio.windows import from_bounds
    from rasterio.warp import transform_bounds
    from fastapi.responses import Response

    _check_tile_xyz(z, x, y)
    with db.get_conn() as conn:
        r = conn.execute("SELECT class_tif FROM result WHERE id=?", (result_id,)).fetchone()
    if not r or not r["class_tif"]:
        raise HTTPException(404, "成果不存在")
    tif = Path(r["class_tif"])
    if not tif.exists():
        raise HTTPException(404, "栅格不存在")

    w, s, e, n = _tile_bounds_lonlat(z, x, y)
    with rasterio.open(tif) as src:
        if src.crs is None:
            raise HTTPException(400, "分类图缺少坐标系，无法生成瓦片")
        try:
            b = transform_bounds("EPSG:4326", src.crs, w, s, e, n)
            win = from_bounds(*b, transform=src.transform)
            arr = src.read(1, window=win, out_shape=(256, 256), boundless=True, fill_value=0)
        except Exception as e:
            # 不再把任何异常都吞成"200+全透明瓦片并缓存1小时"（会掩盖真实故障）
            raise HTTPException(500, f"瓦片读取失败: {e}")

    rgba = np.zeros((256, 256, 4), dtype=np.uint8)
    rgba[arr == 1] = C.CLASS_COLORS[1]
    rgba[arr == 2] = C.CLASS_COLORS[2]
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


# 变化图 9 类配色：稳定类低饱和、变化类高亮
CHANGE_COLORS = {
    0: (0, 0, 0, 0),          # 背景→背景 透明
    1: (56, 189, 248, 210),   # 背景→裸冰 蓝（新增冰）
    2: (251, 146, 60, 210),   # 背景→表碛 橙（新增碛）
    3: (220, 38, 38, 220),    # 裸冰→背景 深红（冰消失）
    4: (56, 189, 248, 100),   # 裸冰稳定 淡蓝
    5: (250, 204, 21, 235),   # 裸冰→表碛 黄（碛化）
    6: (153, 27, 27, 220),    # 表碛→背景 暗红（碛消失）
    7: (168, 85, 247, 235),   # 表碛→裸冰 紫（去碛化）
    8: (251, 146, 60, 100),   # 表碛稳定 淡橙
}


@app.get("/tiles/change/{rid}/{z}/{x}/{y}.png")
def change_tile(rid: int, z: int, x: int, y: int):
    """变化类型图瓦片（值 0-8 对应 9 类转移）。"""
    from io import BytesIO
    import numpy as np
    from PIL import Image
    from rasterio.windows import from_bounds
    from rasterio.warp import transform_bounds
    from fastapi.responses import Response

    _check_tile_xyz(z, x, y)
    with db.get_conn() as conn:
        r = conn.execute("SELECT change_tif FROM result WHERE id=?", (rid,)).fetchone()
    if not r or not r["change_tif"] or not Path(r["change_tif"]).exists():
        raise HTTPException(404, "变化图不存在")
    w, s, e, n = _tile_bounds_lonlat(z, x, y)
    with rasterio.open(r["change_tif"]) as src:
        try:
            b = transform_bounds("EPSG:4326", src.crs, w, s, e, n)
            win = from_bounds(*b, transform=src.transform)
            arr = src.read(1, window=win, out_shape=(256, 256),
                           boundless=True, fill_value=255)
        except Exception:
            arr = np.full((256, 256), 255, dtype=np.uint8)

    rgba = np.zeros((256, 256, 4), dtype=np.uint8)
    for code, color in CHANGE_COLORS.items():
        rgba[arr == code] = color
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


@app.get("/tiles/imagery/{iid}/{z}/{x}/{y}.png")
def imagery_tile(iid: int, z: int, x: int, y: int):
    """原始 16 波段影像真彩色瓦片（B4/B3/B2 合成，全局固定拉伸+gamma），作为地图底图。
    使用整幅影像的 2/98 分位数做全局拉伸，避免相邻瓦片亮度跳变（接缝）。"""
    from io import BytesIO
    import numpy as np
    from PIL import Image
    from rasterio.windows import from_bounds
    from rasterio.warp import transform_bounds
    from fastapi.responses import Response

    _check_tile_xyz(z, x, y)
    img = db.get_imagery(iid)
    if not img:
        raise HTTPException(404, "影像不存在")
    tif = Path(img["path"])
    if not tif.exists():
        raise HTTPException(404, "影像文件不存在")

    try:
        rng = _tile_global_range(str(tif), tif.stat().st_mtime)
    except Exception:
        rng = [(0.0, 4000.0)] * 3

    w, s, e, n = _tile_bounds_lonlat(z, x, y)
    with rasterio.open(tif) as src:
        if src.count < 4:
            raise HTTPException(400, "影像波段不足，无法合成真彩色")
        try:
            b = transform_bounds("EPSG:4326", src.crs, w, s, e, n)
            win = from_bounds(*b, transform=src.transform)
            # 真彩色：read(3)=B4 红, read(2)=B3 绿, read(1)=B2 蓝
            r = src.read(3, window=win, out_shape=(256, 256), boundless=True, fill_value=0).astype(np.float32)
            g = src.read(2, window=win, out_shape=(256, 256), boundless=True, fill_value=0).astype(np.float32)
            bl = src.read(1, window=win, out_shape=(256, 256), boundless=True, fill_value=0).astype(np.float32)
        except Exception:
            r = g = bl = np.zeros((256, 256), dtype=np.float32)

    def stretch(a, rng_pair, gamma=0.95):
        lo, hi = rng_pair
        if hi <= lo:
            hi = lo + 1
        a = np.clip((a - lo) / (hi - lo), 0, 1)
        return (np.power(a, gamma) * 255).astype(np.uint8)

    rgb = np.dstack([stretch(r, rng[0]), stretch(g, rng[1]), stretch(bl, rng[2])])
    alpha = np.where((r > 0) | (g > 0) | (bl > 0), 255, 0).astype(np.uint8)
    rgba = np.dstack([rgb, alpha])
    buf = BytesIO()
    Image.fromarray(rgba, "RGBA").save(buf, format="PNG")
    return Response(content=buf.getvalue(), media_type="image/png",
                    headers={"Cache-Control": "public, max-age=3600"})


# ---------------- 前端静态（MVP） ----------------
WEB_DIR = Path(__file__).resolve().parents[1] / "web"
if WEB_DIR.exists():
    # 根路径必须走服务端重定向：浏览器会缓存 index.html 的旧版大屏，
    # 单靠前端 location.replace 不可靠。这里用 302 直接落到工作台。
    @app.get("/")
    def root_entry():
        return RedirectResponse(url="/workbench.html", status_code=302)

    app.mount("/", StaticFiles(directory=str(WEB_DIR), html=True), name="web")
