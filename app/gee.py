# -*- coding: utf-8 -*-
"""Google Earth Engine 接入（P1 第一步：只做「影像查询」，不做导出）。

设计原则：
1. 密钥不写进代码，只从 configs/gee.yaml 读绝对路径；该配置文件不入库。
2. project_id 优先用配置；为空则从服务账号 JSON 的 project_id 字段自动读取。
3. 初始化是 lazy + 单例；失败返回明确原因（不吞异常），便于前端展示真实状态。
4. 查询必须返回真实结果：无可用影像就返回空列表 + 原因，绝不造数据。
"""
import json
import os
import threading
from datetime import date, datetime, timedelta
from pathlib import Path

_cfg = None
_state = {"ready": False, "error": None, "project": None}
_lock = threading.Lock()

CONFIG_PATH = Path(__file__).resolve().parents[1] / "configs" / "gee.yaml"


def load_config():
    global _cfg
    if _cfg is None:
        if CONFIG_PATH.exists():
            import yaml
            _cfg = yaml.safe_load(CONFIG_PATH.read_text(encoding="utf-8")) or {}
        else:
            _cfg = {}
    return _cfg


def sa_info(key_path):
    """从服务账号 JSON 读取 email / project_id。"""
    d = json.loads(Path(key_path).read_text(encoding="utf-8"))
    return {
        "email": d.get("client_email"),
        "project_id": d.get("project_id"),
        "type": d.get("type"),
    }


def status():
    """返回 GEE 当前可用状态（供前端展示）。"""
    cfg = load_config()
    mode = (cfg.get("auth_mode") or "personal").strip()
    key = (cfg.get("service_account_json") or "").strip()
    if mode == "personal":
        cred = Path.home() / ".config" / "earthengine" / "credentials"
        return {
            "configured": True,
            "auth_mode": "personal",
            "credential_exists": cred.exists(),
            "credential_path": str(cred),
            "ready": _state["ready"],
            "project": _state["project"] or (cfg.get("project_id") or "ee-wqi876340"),
            "error": _state["error"],
            "proxy": cfg.get("proxy") or None,
        }
    return {
        "configured": bool(key),
        "auth_mode": "service",
        "key_exists": bool(key and Path(key).exists()),
        "ready": _state["ready"],
        "project": _state["project"],
        "error": _state["error"],
        "proxy": cfg.get("proxy") or None,
    }


def init_ee():
    """初始化 Earth Engine。支持 personal（本地凭证）/ service（JSON 密钥）。幂等。"""
    if _state["ready"]:
        return True, "ready"
    with _lock:
        if _state["ready"]:
            return True, "ready"
        cfg = load_config()
        mode = (cfg.get("auth_mode") or "personal").strip()
        proxy = (cfg.get("proxy") or "").strip()
        if proxy:
            os.environ["HTTP_PROXY"] = proxy
            os.environ["HTTPS_PROXY"] = proxy
            os.environ["http_proxy"] = proxy
            os.environ["https_proxy"] = proxy
        project = (cfg.get("project_id") or "").strip()
        try:
            import ee
            if mode == "personal":
                # 个人凭证：ee.Authenticate() 生成的 ~/.config/earthengine/credentials
                cred = Path.home() / ".config" / "earthengine" / "credentials"
                if not cred.exists():
                    _state["error"] = "未找到个人凭证，请先运行 ee.Authenticate()"
                    return False, _state["error"]
                if not project:
                    project = "ee-wqi876340"  # 用户已验证的项目
                ee.Initialize(project=project)
                _state.update({"ready": True, "error": None, "project": project})
                return True, f"ok (personal, project={project})"
            # service 模式
            key = (cfg.get("service_account_json") or "").strip()
            if not key:
                _state["error"] = "auth_mode=service 但未配置 service_account_json"
                return False, _state["error"]
            if not Path(key).exists():
                _state["error"] = f"服务账号密钥文件不存在: {key}"
                return False, _state["error"]
            info = sa_info(key)
            project = project or info.get("project_id")
            if not project:
                _state["error"] = "无法确定 project_id"
                return False, _state["error"]
            creds = ee.ServiceAccountCredentials(email=info["email"], key_file=key)
            ee.Initialize(credentials=creds, project=project)
            _state.update({"ready": True, "error": None, "project": project})
            return True, f"ok (service, project={project})"
        except Exception as e:
            msg = f"{type(e).__name__}: {e}"
            _state["error"] = msg[:600]
            return False, _state["error"]


def _geom(aoi):
    """把 adcode / bbox / GeoJSON 统一转成 ee.Geometry。"""
    import ee
    from . import regions
    if aoi.get("adcode"):
        fc = regions.boundary(int(aoi["adcode"]))
        if not fc:
            raise ValueError("未找到行政区边界")
        geoms = [f["geometry"] for f in fc["features"] if f.get("geometry")]
        if not geoms:
            raise ValueError("行政区无有效几何")
        if len(geoms) == 1:
            return ee.Geometry(geoms[0])
        return ee.FeatureCollection([ee.Feature(g) for g in geoms]).geometry()
    if aoi.get("bbox"):
        w, s, e, n = aoi["bbox"]
        return ee.Geometry.Rectangle([w, s, e, n])
    if aoi.get("geojson"):
        return ee.Geometry(aoi["geojson"])
    raise ValueError("需要 adcode、bbox 或 geojson")


def search_s2(aoi, start, end, cloud_max=None, limit=None, date_ranges=None):
    """查询 Sentinel-2 L2A 可用影像（只读，不导出）。返回真实元数据列表。"""
    ok, msg = init_ee()
    if not ok:
        return {"ok": False, "error": msg, "items": []}

    import ee
    cfg = load_config()
    dflt = cfg.get("defaults") or {}
    cloud_max = dflt.get("cloud_max", 15) if cloud_max is None else cloud_max
    limit = dflt.get("max_items", 40) if limit is None else limit
    collection = dflt.get("collection", "COPERNICUS/S2_SR_HARMONIZED")

    geom = _geom(aoi)
    col = ee.ImageCollection(collection).filterBounds(geom)
    if date_ranges:
        # 多个不连续日期段（如 6-8 月）：OR 合并，避免连续范围混入其它月份
        parts = [ee.Filter.date(s, e) for s, e in date_ranges]
        col = col.filter(ee.Filter.Or(*parts))
    else:
        col = col.filterDate(start, end)
    col = col.filter(ee.Filter.lte("CLOUDY_PIXEL_PERCENTAGE", float(cloud_max)))

    total = int(col.size().getInfo())
    if total == 0:
        return {"ok": True, "total": 0, "items": [],
                "note": f"{start} ~ {end} 内无云量≤{cloud_max}% 的可用影像"}

    # 按云量升序取前 limit 条
    col_sorted = col.sort("CLOUDY_PIXEL_PERCENTAGE")
    n = min(total, int(limit))
    lst = col_sorted.toList(n)
    items = []
    for i in range(n):
        img = ee.Image(lst.get(i))
        props = img.toDictionary().getInfo() or {}
        # toDictionary() 不含 system: 属性，需单独取（勾选影像要用它构造 ee.Image）
        try:
            sysidx = img.get("system:index").getInfo()
        except Exception:
            sysidx = None
        pid = props.get("PRODUCT_ID") or sysidx or ""
        ts = props.get("system:time_start")
        # S2 PRODUCT_ID 形如 S2C_MSIL2A_20250924T041601_...，第3段即日期
        import re
        m = re.search(r"_(\d{8})T\d{6}_", str(pid))
        date_str = (m.group(1)[:4] + "-" + m.group(1)[4:6] + "-" + m.group(1)[6:]
                    if m else
                    (props.get("DATE_ACQUIRED")
                     or (datetime.utcfromtimestamp(ts / 1000).strftime("%Y-%m-%d") if ts else "")))
        items.append({
            "index": i,
            "id": pid,
            "system_index": sysidx,
            "date": date_str,
            "cloud": props.get("CLOUDY_PIXEL_PERCENTAGE"),
            "spacecraft": props.get("SPACECRAFT_NAME"),
            "orbit": props.get("SENSING_ORBIT_NUMBER"),
            "mgrs_tile": props.get("MGRS_TILE"),
            "baseline": props.get("PROCESSING_BASELINE"),
            "time_start": props.get("system:time_start"),
        })
    return {
        "ok": True,
        "total": total,
        "returned": len(items),
        "collection": collection,
        "cloud_max": cloud_max,
        "period": [start, end],
        "items": items,
    }
