# -*- coding: utf-8 -*-
"""行政区划检索（研究区定位用）。

数据源：阿里 DataV.GeoAtlas 标准行政区划边界（本地 D:\\Xirang_data\\boundaries）。
边界仅用于「研究区定位/裁剪」，不改变地图底图（底图始终为自有遥感影像），
不渲染完整国界/领土要素，避免地图表达合规风险。
"""
import json
from pathlib import Path

INDEX_PATH = Path(__file__).resolve().parents[1] / "data" / "regions_index.json"
SRC_DIR = Path(r"D:\Xirang_data\boundaries")

_index = None


def load_index():
    global _index
    if _index is None:
        if not INDEX_PATH.exists():
            _index = []
        else:
            _index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    return _index


def search(q, limit=20):
    """按名称模糊检索。完全匹配 > 前缀 > 包含；同级按 adcode 升序。"""
    q = (q or "").strip()
    if not q:
        return []
    rows = load_index()
    hits = []
    for r in rows:
        nm = r["name"]
        if nm == q:
            score = 0
        elif nm.startswith(q):
            score = 1
        elif q in nm:
            score = 2
        else:
            continue
        hits.append((score, r["adcode"], r))
    hits.sort(key=lambda x: (x[0], x[1]))
    return [h[2] for h in hits[:limit]]


def get(adcode):
    for r in load_index():
        if r["adcode"] == int(adcode):
            return r
    return None


def children(parent):
    """返回某级行政区的直接子级，用于省/市/区县联动。"""
    parent = int(parent)
    return sorted(
        [r for r in load_index() if int(r.get("parent") or 0) == parent],
        key=lambda x: x["adcode"],
    )


def overlap_ratio(adcode, img_bounds_4326):
    """判断行政区多边形与影像范围的**实际**重叠（非 bbox 近似）。

    返回 {has_overlap, ratio(影像被覆盖比例), intersection_bbox}。
    用于避免"bbox 相交但多边形不相交"的误判（如边境/境外影像）。
    """
    from shapely.geometry import shape, box
    from shapely.ops import unary_union

    fc = boundary(adcode)
    if not fc:
        return None
    geoms = [shape(f["geometry"]) for f in fc["features"] if f.get("geometry")]
    if not geoms:
        return None
    union = unary_union(geoms)
    ib = box(*img_bounds_4326)
    if not ib.intersects(union):
        return {"has_overlap": False, "ratio": 0.0, "intersection_bbox": None}
    inter = ib.intersection(union)
    if inter.is_empty:
        return {"has_overlap": False, "ratio": 0.0, "intersection_bbox": None}
    ratio = inter.area / ib.area if ib.area else 0.0
    return {
        "has_overlap": ratio > 1e-9,
        "ratio": round(float(ratio), 6),
        "intersection_bbox": [round(v, 6) for v in inter.bounds],
    }


def boundary(adcode):
    """返回该行政区的 GeoJSON FeatureCollection（单个 feature）。"""
    meta = get(adcode)
    if not meta:
        return None
    f = SRC_DIR / meta["file"]
    if not f.exists():
        return None
    d = json.loads(f.read_text(encoding="utf-8"))
    feas = d.get("features") or []
    if meta["fi"] < len(feas) and (feas[meta["fi"]].get("properties") or {}).get("adcode") == meta["adcode"]:
        feat = feas[meta["fi"]]
    else:
        feat = None
        for ft in feas:
            if (ft.get("properties") or {}).get("adcode") == meta["adcode"]:
                feat = ft
                break
    if not feat:
        return None
    return {
        "type": "FeatureCollection",
        "features": [feat],
    }
