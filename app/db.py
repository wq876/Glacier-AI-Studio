# -*- coding: utf-8 -*-
"""SQLite 数据层。MVP 单用户本地，无需 PostGIS。
表：aoi / imagery / model / task / result / stat。
几何暂存 GeoJSON 文本（WKT），后续需要空间查询时再换 SpatiaLite/PostGIS。
"""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path

DB_PATH = Path(__file__).resolve().parents[1] / "data" / "glacier.db"
_lock = threading.Lock()

SCHEMA = """
CREATE TABLE IF NOT EXISTS aoi (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    geom_geojson TEXT,
    bounds TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS imagery (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    aoi_id INTEGER,
    name TEXT NOT NULL,
    source TEXT,
    path TEXT NOT NULL,
    band_count INTEGER,
    crs TEXT,
    width INTEGER,
    height INTEGER,
    resolution REAL,
    capture_date TEXT,
    cloud_cover REAL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(aoi_id) REFERENCES aoi(id)
);
CREATE TABLE IF NOT EXISTS model (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    version TEXT,
    weight_path TEXT NOT NULL,
    arch TEXT,
    input_bands INTEGER,
    note TEXT,
    created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS task (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    aoi_id INTEGER,
    imagery_id INTEGER,
    model_id INTEGER,
    type TEXT DEFAULT 'local',
    status TEXT NOT NULL DEFAULT 'queued',
    stage TEXT,
    progress REAL DEFAULT 0,
    params_json TEXT,
    log_path TEXT,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    error_msg TEXT,
    FOREIGN KEY(aoi_id) REFERENCES aoi(id),
    FOREIGN KEY(imagery_id) REFERENCES imagery(id),
    FOREIGN KEY(model_id) REFERENCES model(id)
);
CREATE TABLE IF NOT EXISTS result (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    task_id INTEGER NOT NULL,
    class_tif TEXT,
    preview_png TEXT,
    vector_geojson TEXT,
    csv_path TEXT,
    model_profile TEXT,
    created_at TEXT NOT NULL,
    FOREIGN KEY(task_id) REFERENCES task(id)
);
CREATE TABLE IF NOT EXISTS stat (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    result_id INTEGER NOT NULL,
    metric TEXT NOT NULL,
    value REAL,
    unit TEXT,
    extra_json TEXT,
    FOREIGN KEY(result_id) REFERENCES result(id)
);
"""


def now():
    return datetime.now(timezone.utc).isoformat()


def get_conn():
    conn = sqlite3.connect(str(DB_PATH), check_same_thread=False, timeout=10)
    conn.row_factory = sqlite3.Row
    # WAL：读写不互相阻塞（worker 线程写作进度 + 前端读列表时避免 database is locked）
    # busy_timeout：拿到锁前的等待时间（默认 5s 偏短，长任务明显）
    try:
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
    except Exception:
        pass
    return conn


def init_db():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock, get_conn() as conn:
        conn.executescript(SCHEMA)
        # 轻量迁移：为历史库补 model_profile 列
        cols = {r["name"] for r in conn.execute("PRAGMA table_info(result)")}
        if "model_profile" not in cols:
            conn.execute("ALTER TABLE result ADD COLUMN model_profile TEXT")
        if "change_tif" not in cols:
            conn.execute("ALTER TABLE result ADD COLUMN change_tif TEXT")
        if "meta_json" not in cols:
            conn.execute("ALTER TABLE result ADD COLUMN meta_json TEXT")
        # 默认注册/同步本地权重为模型（反映当前 MODEL_PROFILE）
        cur = conn.execute("SELECT id FROM model WHERE name='UNet++' LIMIT 1")
        from .ml.config import CKPT_PATH, BAND_NAMES, MODEL_PROFILE, MODEL_DESC, MODEL_MIOU
        row = cur.fetchone()
        if row is None:
            conn.execute(
                "INSERT INTO model(name,version,weight_path,arch,input_bands,note,created_at) VALUES(?,?,?,?,?,?,?)",
                ("UNet++", f"{MODEL_PROFILE}", str(CKPT_PATH), "UNetPPDeep-none", len(BAND_NAMES),
                 f"{MODEL_DESC}，论文 mIoU={MODEL_MIOU}", now()),
            )
        else:
            conn.execute(
                """UPDATE model SET version=?, weight_path=?, input_bands=?, note=?
                   WHERE name='UNet++'""",
                (f"{MODEL_PROFILE}", str(CKPT_PATH), len(BAND_NAMES),
                 f"{MODEL_DESC}，论文 mIoU={MODEL_MIOU}"),
            )
    return DB_PATH


def create_aoi(name, geom_geojson=None, bounds=None):
    with _lock, get_conn() as conn:
        cur = conn.execute(
            "INSERT INTO aoi(name,geom_geojson,bounds,created_at) VALUES(?,?,?,?)",
            (name, json.dumps(geom_geojson) if geom_geojson else None,
             json.dumps(bounds) if bounds else None, now()),
        )
        return cur.lastrowid


def list_aoi():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM aoi ORDER BY id DESC")]


def create_imagery(**kw):
    with _lock, get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO imagery(aoi_id,name,source,path,band_count,crs,width,height,
               resolution,capture_date,cloud_cover,created_at)
               VALUES(:aoi_id,:name,:source,:path,:band_count,:crs,:width,:height,
               :resolution,:capture_date,:cloud_cover,:created_at)""",
            {**{k: kw.get(k) for k in ["aoi_id", "name", "source", "path", "band_count",
                                        "crs", "width", "height", "resolution",
                                        "capture_date", "cloud_cover"]},
             "created_at": now()},
        )
        return cur.lastrowid


def get_imagery(iid):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM imagery WHERE id=?", (iid,)).fetchone()
        return dict(r) if r else None


def list_imagery(include_archived=False):
    """影像列表。默认过滤 source=archived_*：任务重跑/失败遗留的孤儿影像
    会在工作台下拉里堆成一堆同名 GEE_T1/T2 记录，无法辨认。"""
    # 附带 result_count：工作台默认打开时应优先选"有成果"的影像，
    # 否则演示时默认选到变化任务的 T2 影像，页面一片空白
    sql = ("""SELECT i.*,
                     (SELECT COUNT(*) FROM result r JOIN task t ON t.id = r.task_id
                      WHERE t.imagery_id = i.id AND t.status='succeeded'
                        AND t.type IN ('local','gee')) AS result_count
              FROM imagery i""")
    if not include_archived:
        sql += " WHERE COALESCE(i.source,'') NOT LIKE 'archived%'"
    sql += " ORDER BY i.id DESC"
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(sql)]


def get_model(mid=None):
    with get_conn() as conn:
        # 用 is not None：model_id=0 是显式指定了不存在的模型，不能静默回落默认模型
        if mid is not None:
            r = conn.execute("SELECT * FROM model WHERE id=?", (mid,)).fetchone()
        else:
            r = conn.execute("SELECT * FROM model ORDER BY id LIMIT 1").fetchone()
        return dict(r) if r else None


def list_models():
    with get_conn() as conn:
        return [dict(r) for r in conn.execute("SELECT * FROM model")]


def create_task(name, aoi_id=None, imagery_id=None, model_id=None, type_="local", params=None):
    with _lock, get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO task(name,aoi_id,imagery_id,model_id,type,status,progress,params_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (name, aoi_id, imagery_id, model_id, type_, "queued", 0,
             json.dumps(params or {}), now()),
        )
        return cur.lastrowid


def update_task(tid, **kw):
    if not kw:
        return
    sets = ", ".join(f"{k}=?" for k in kw)
    with _lock, get_conn() as conn:
        conn.execute(f"UPDATE task SET {sets} WHERE id=?", (*kw.values(), tid))


def get_task(tid):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM task WHERE id=?", (tid,)).fetchone()
        return dict(r) if r else None


def list_tasks(limit=100):
    limit = max(1, min(int(limit), 500))   # 兜底：负数 LIMIT 在 SQLite 表示不限
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT t.*,
                      (SELECT MAX(id) FROM result WHERE task_id = t.id) AS result_id
               FROM task t ORDER BY t.id DESC LIMIT ?""", (limit,))]


def create_result(task_id, class_tif=None, preview_png=None, vector_geojson=None,
                  csv_path=None, model_profile=None, change_tif=None):
    with _lock, get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO result(task_id,class_tif,preview_png,vector_geojson,csv_path,
                                   model_profile,change_tif,created_at)
               VALUES(?,?,?,?,?,?,?,?)""",
            (task_id, class_tif, preview_png, vector_geojson, csv_path, model_profile,
             change_tif, now()),
        )
        return cur.lastrowid


def get_result_by_task(tid):
    with get_conn() as conn:
        r = conn.execute("SELECT * FROM result WHERE task_id=? ORDER BY id DESC LIMIT 1", (tid,)).fetchone()
        return dict(r) if r else None


def list_results(limit=100):
    limit = max(1, min(int(limit), 500))   # 兜底：负数 LIMIT 在 SQLite 表示不限
    with get_conn() as conn:
        return [dict(r) for r in conn.execute(
            """SELECT r.*, t.name AS task_name, t.type AS task_type
               FROM result r LEFT JOIN task t ON t.id = r.task_id
               ORDER BY r.id DESC LIMIT ?""", (limit,))]


def add_stat(result_id, metric, value, unit=None, extra=None):
    with _lock, get_conn() as conn:
        conn.execute(
            "INSERT INTO stat(result_id,metric,value,unit,extra_json) VALUES(?,?,?,?,?)",
            (result_id, metric, value, unit, json.dumps(extra) if extra else None),
        )


def get_stats(result_id):
    with get_conn() as conn:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM stat WHERE result_id=? ORDER BY id", (result_id,))]
    out = {}
    for r in rows:
        out[r["metric"]] = r["value"]
    return out


def set_result_meta(result_id, meta):
    """写入成果的完整追溯元数据（JSON）。"""
    with _lock, get_conn() as conn:
        conn.execute("UPDATE result SET meta_json=? WHERE id=?",
                     (json.dumps(meta, ensure_ascii=False, default=str), result_id))


def create_result_full(task_id, class_tif=None, preview_png=None, vector_geojson=None,
                       csv_path=None, model_profile=None, change_tif=None,
                       meta=None, stats=None, finish_task=True):
    """单事务写入完整成果：result 行 + meta + 全部 stat (+ 任务置成功)。

    为什么需要它：原流程是 create_result → set_result_meta → add_stat×N →
    update_task(succeeded) 五次独立事务，中途任何一步失败（DB 锁/磁盘满）
    都会留下"result 行存在、stat 残缺、任务 failed"的半成品，被 /api/results
    与 dashboard 正常读取。这里整体提交或整体回滚。

    stats: [(metric, value, unit, extra_or_None), ...]
    """
    stats = stats or []
    with _lock, get_conn() as conn:
        cur = conn.execute(
            """INSERT INTO result(task_id,class_tif,preview_png,vector_geojson,csv_path,
                                   model_profile,change_tif,meta_json,created_at)
               VALUES(?,?,?,?,?,?,?,?,?)""",
            (task_id, class_tif, preview_png, vector_geojson, csv_path, model_profile,
             change_tif, json.dumps(meta, ensure_ascii=False, default=str) if meta else None,
             now()),
        )
        rid = cur.lastrowid
        for item in stats:
            metric, value, unit = item[0], item[1], item[2] if len(item) > 2 else None
            extra = item[3] if len(item) > 3 else None
            conn.execute(
                "INSERT INTO stat(result_id,metric,value,unit,extra_json) VALUES(?,?,?,?,?)",
                (rid, metric, value, unit,
                 json.dumps(extra, ensure_ascii=False) if extra else None))
        if finish_task:
            conn.execute(
                "UPDATE task SET status='succeeded', progress=1.0, stage='完成',"
                " finished_at=? WHERE id=?", (now(), task_id))
        return rid


def get_result_meta(result_id):
    """读取成果追溯元数据；无则返回空 dict。"""
    with get_conn() as conn:
        r = conn.execute("SELECT meta_json FROM result WHERE id=?", (result_id,)).fetchone()
    if not r or not r["meta_json"]:
        return {}
    try:
        return json.loads(r["meta_json"])
    except Exception:
        return {}


def get_stat_extra(result_id, metric):
    """取某指标的 extra_json（变化矩阵等结构化数据存在这里）。"""
    with get_conn() as conn:
        r = conn.execute(
            "SELECT extra_json FROM stat WHERE result_id=? AND metric=?",
            (result_id, metric)).fetchone()
    if not r or not r["extra_json"]:
        return {}
    try:
        return json.loads(r["extra_json"])
    except Exception:
        return {}


def _img_bounds_4326(path):
    """影像范围（EPSG:4326），用于判断任务是否真的只解译了子区。"""
    try:
        import rasterio
        from rasterio.warp import transform_bounds
        with rasterio.open(str(path)) as s:
            b = s.bounds
            if s.crs is not None and str(s.crs) != "EPSG:4326":
                return tuple(transform_bounds(str(s.crs), "EPSG:4326",
                                              b.left, b.bottom, b.right, b.top))
            return (b.left, b.bottom, b.right, b.top)
    except Exception:
        return None


def _bbox_is_full(bb, img_bounds, tol=0.002):
    """bbox/外接矩形是否≈整幅影像（每边容差约 0.002°，~200m）。"""
    if not (bb and img_bounds and len(bb) == 4):
        return False
    return all(abs(float(bb[i]) - float(img_bounds[i])) < tol for i in range(4))


def _spatial_scope(params_json, img_bounds=None):
    """任务的空间范围标识（用于 Dashboard 去重键）。

    只认"用户显式选择且确实小于整幅影像"的区域（bbox / polygon / region_adcode）：
    同一影像按不同子区解译时覆盖不同地面，必须分别计入。
    bbox 与影像范围一致（或仅有历史参数写法差异）→ 视为整幅 "full"，
    否则同一区域的两种写法会被误判成两个子区而重复累计。
    """
    try:
        p = json.loads(params_json) if params_json else {}
    except Exception:
        return "full"
    for k in ("bbox", "polygon", "region_adcode"):
        v = p.get(k)
        if not v:
            continue
        if k == "bbox" and _bbox_is_full(v, img_bounds):
            return "full"
        if k == "polygon" and isinstance(v, dict):
            try:
                xs, ys = [], []
                for ring in v.get("coordinates", []):
                    for pt in ring:
                        xs.append(pt[0]); ys.append(pt[1])
                if xs and _bbox_is_full([min(xs), min(ys), max(xs), max(ys)], img_bounds):
                    return "full"
            except Exception:
                pass
        try:
            return f"{k}:{json.dumps(v, sort_keys=True, ensure_ascii=False)}"[:300]
        except Exception:
            return k
    return "full"


def dashboard_summary():
    """首页真实汇总（口径见返回 scope 字段）。

    关键口径（用户明确要求）：
    1. 单期面积：仅 local/gee 成功任务，按 (影像, 模型) 去重取最新成果；
       比率按面积加权，绝不把比率直接相加。
    2. 变化成果：独立分组，不参与单期面积汇总。
    3. 分区统计：不入全局汇总，只在单成果专题分析中展示。
    """
    with get_conn() as conn:
        n_tasks = conn.execute("SELECT COUNT(*) c FROM task").fetchone()["c"]
        n_done = conn.execute("SELECT COUNT(*) c FROM task WHERE status='succeeded'").fetchone()["c"]

        # 单期成果（含类型/影像/模型），按 id DESC 便于去重
        # 归档影像（历史上的示例/重复下载）不计入监测总量：
        # 它们仍可在成果列表浏览，但把不同区域、且已标记归档的成果加进
        # "累计监测面积"会让首页数字无法解释（演示/汇报时会被追问）
        single_rows = conn.execute(
            """SELECT r.id AS result_id, r.task_id, r.model_profile, r.created_at,
                      t.type, t.imagery_id, t.params_json
               FROM result r JOIN task t ON t.id=r.task_id
               LEFT JOIN imagery i ON i.id = t.imagery_id
               WHERE t.status='succeeded' AND t.type IN ('local','gee')
                 AND COALESCE(i.source,'') NOT LIKE 'archived%'
               ORDER BY r.id DESC""").fetchall()
        # 变化成果
        change_rows = conn.execute(
            """SELECT r.id AS result_id, r.task_id, r.change_tif, r.model_profile
               FROM result r JOIN task t ON t.id=r.task_id
               WHERE t.status='succeeded' AND t.type='change' AND r.change_tif IS NOT NULL
               ORDER BY r.id DESC""").fetchall()

        all_stats = conn.execute("SELECT result_id, metric, value FROM stat").fetchall()
        img_paths = {r["id"]: r["path"] for r in
                     conn.execute("SELECT id, path FROM imagery").fetchall()}
        recent = [dict(r) for r in conn.execute(
            """SELECT id,name,status,progress,created_at,finished_at,error_msg
               FROM task ORDER BY id DESC LIMIT 6""")]
        latest_img = conn.execute(
            "SELECT created_at FROM imagery ORDER BY id DESC LIMIT 1").fetchone()

    by_result = {}
    for s in all_stats:
        by_result.setdefault(s["result_id"], {})[s["metric"]] = s["value"]

    # 去重：(影像, 模型, 空间范围) 取最新成果，避免重复累计
    # 空间范围参与键：同一影像的多子区解译必须分别计入（否则总量偏小）；
    # 无统计面积的成果（半成品/from-results）直接跳过（否则最新空成果会挤掉有效值）
    # 去重口径（避免重复计算）：
    # 1) 无面积统计的成果跳过（半成品会挤掉有效值）
    # 2) 同一 (影像, 模型) 若存在"整幅"成果 → 只取最新整幅（覆盖最完整）
    #    因为子区成果是整幅的子集，与整幅相加会重复计算同一片冰川
    # 3) 没有整幅成果时 → 各子区按范围分别计入（覆盖不同地面）
    _bounds_cache = {}

    def _img_bounds_of(iid):
        if iid not in _bounds_cache:
            p = img_paths.get(iid)
            _bounds_cache[iid] = _img_bounds_4326(p) if p else None
        return _bounds_cache[iid]

    groups = {}
    for r in single_rows:            # 已按 id DESC，组内第一个即最新
        st0 = by_result.get(r["result_id"], {})
        if float(st0.get("glacier_area_km2") or 0) <= 0:
            continue
        scope = _spatial_scope(r["params_json"], _img_bounds_of(r["imagery_id"]))
        groups.setdefault((r["imagery_id"], r["model_profile"]), []).append((scope, r))

    picked = []
    for items in groups.values():
        fulls = [r for scope, r in items if scope == "full"]
        if fulls:
            picked.append(fulls[0])
            continue
        seen_scopes = set()
        for scope, r in items:
            if scope in seen_scopes:
                continue
            seen_scopes.add(scope)
            picked.append(r)

    area_fields = ["glacier_area_km2", "bare_ice_area_km2", "debris_area_km2"]
    totals = {k: 0.0 for k in area_fields}
    for r in picked:
        st = by_result.get(r["result_id"], {})
        for k in area_fields:
            totals[k] += float(st.get(k, 0) or 0)

    # 比率按面积加权：Σ表碛 / Σ冰川（禁止比率相加）
    ratio = (totals["debris_area_km2"] / totals["glacier_area_km2"]
             if totals["glacier_area_km2"] > 0 else 0.0)
    metrics = dict(totals)
    metrics["debris_ratio"] = round(ratio, 6)

    # 变化成果：只展示最新"有效"案例 + 计数，不相加不同对比
    # 防护：跳过全零退化案例（如测试 bbox 内无冰川），避免挤掉有信息量的案例
    change_info = {"result_count": len(change_rows), "latest": None}
    change_keys = ["glacier_t1_km2", "glacier_t2_km2", "glacier_net_km2",
                   "ice_to_debris_km2", "debris_to_ice_km2",
                   "stable_ice_km2", "stable_debris_km2"]
    for latest in change_rows:
        st = by_result.get(latest["result_id"], {})
        t2 = float(st.get("glacier_t2_km2", 0) or 0)
        if t2 <= 0:
            continue
        change_info["latest"] = {
            "result_id": latest["result_id"],
            "task_id": latest["task_id"],
            "model_profile": latest["model_profile"],
            "areas": {k: st.get(k, 0) for k in change_keys if k in st},
        }
        break

    # 大屏焦点：当前主成果（地图/图表都以它为准）。
    # 前端不能猜"该显示哪张影像的哪个成果"，否则地图与 KPI 会对不上。
    focus = None
    if picked:
        f = picked[0]
        tb = _img_bounds_of(f["imagery_id"])
        with get_conn() as conn:
            trow = conn.execute("SELECT name FROM task WHERE id=?", (f["task_id"],)).fetchone()
            irow = conn.execute("SELECT name, capture_date FROM imagery WHERE id=?",
                                (f["imagery_id"],)).fetchone()
            mrow = conn.execute("SELECT meta_json FROM result WHERE id=?",
                                (f["result_id"],)).fetchone()
        qv = None
        if mrow and mrow["meta_json"]:
            try:
                qv = (json.loads(mrow["meta_json"]).get("quality") or {}).get("verdict")
            except Exception:
                qv = None
        focus = {
            "result_id": f["result_id"],
            "task_id": f["task_id"],
            "task_name": trow["name"] if trow else None,
            "imagery_id": f["imagery_id"],
            "imagery_name": irow["name"] if irow else None,
            "capture_date": irow["capture_date"] if irow else None,
            "bounds": list(tb) if tb else None,      # 已是 EPSG:4326
            "created_at": f["created_at"],
            "model_profile": f["model_profile"],
            "quality_verdict": qv,
            "glacier_area_km2": by_result.get(f["result_id"], {}).get("glacier_area_km2"),
        }

    return {
        "task_total": n_tasks,
        "task_succeeded": n_done,
        "metrics": metrics,
        "focus": focus,
        "change": change_info,
        "scope": {
            "single_period": "仅成功 local/gee、有面积统计且影像未归档的成果；同一(影像,模型)优先取最新整幅成果，子区不叠加（避免重复计算同一片冰川）；无整幅时按子区分别计入；不做AOI空间并集去重",
            "ratio": "表碛覆盖率=Σ表碛面积/Σ冰川面积（面积加权，非比率相加）",
            "change": "变化成果独立分组，不相加到单期面积；仅展示最新有效案例（全零退化案例跳过）",
            "zonal": "分区统计不入全局汇总，仅在单成果专题分析展示",
            "deduped_results": len(picked),
            "time_range": "全部历史成功成果",
        },
        "recent_tasks": recent,
        "latest_imagery_time": latest_img["created_at"] if latest_img else None,
    }
