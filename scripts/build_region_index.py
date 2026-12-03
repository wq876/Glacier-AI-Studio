# -*- coding: utf-8 -*-
"""构建行政区划检索索引。

数据源：D:\\Xirang_data\\boundaries\\*.json（阿里 DataV.GeoAtlas 标准行政区划边界）
产出：data/regions_index.json
  每条：{adcode, name, level, center, bbox, parent, file, fi}
用于按名称检索 → 定位/裁剪研究区（底图仍是自有遥感影像，边界仅作参考范围）。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/build_region_index.py
"""
import json
from pathlib import Path

SRC = Path(r"D:\Xirang_data\boundaries")
OUT = Path(__file__).resolve().parents[1] / "data" / "regions_index.json"


def geom_bbox(geom):
    """从 GeoJSON geometry 计算 bbox（兼容 Polygon / MultiPolygon）。"""
    xs, ys = [], []
    t = geom.get("type")
    coords = geom.get("coordinates")
    if not coords:
        return None
    if t == "Polygon":
        for ring in coords:
            for c in ring:
                xs.append(c[0]); ys.append(c[1])
    elif t == "MultiPolygon":
        for poly in coords:
            for ring in poly:
                for c in ring:
                    xs.append(c[0]); ys.append(c[1])
    else:
        return None
    if not xs:
        return None
    return [round(min(xs), 6), round(min(ys), 6), round(max(xs), 6), round(max(ys), 6)]


def main():
    index = {}
    files = sorted(SRC.glob("*.json"))
    dup = 0
    for f in files:
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:
            continue
        feas = d.get("features") or []
        for i, ft in enumerate(feas):
            p = ft.get("properties") or {}
            adcode = p.get("adcode")
            name = p.get("name")
            if not adcode or not name:
                continue
            # 优先保留自带 geometry 的条目
            geom = ft.get("geometry")
            if not geom:
                continue
            bb = geom_bbox(geom)
            if not bb:
                continue
            if adcode in index:
                dup += 1
                # 若已有条目无 bbox 则补全
                continue
            index[adcode] = {
                "adcode": int(adcode),
                "name": name,
                "level": p.get("level") or "unknown",
                "center": p.get("center"),
                "bbox": bb,
                "parent": (p.get("parent") or {}).get("adcode"),
                "file": f.name,
                "fi": i,
            }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(list(index.values()), ensure_ascii=False), encoding="utf-8")
    print(f"索引完成：{len(index)} 个行政区，去重 {dup} 条，输出 {OUT}")
    # 统计
    from collections import Counter
    lv = Counter(v["level"] for v in index.values())
    print("级别分布:", dict(lv))
    # 抽样
    for nm in ["新疆维吾尔自治区", "阿克苏地区", "日喀则市", "北京市"]:
        hit = [v for v in index.values() if v["name"] == nm]
        if hit:
            print(f"  {nm}: adcode={hit[0]['adcode']} level={hit[0]['level']} bbox={hit[0]['bbox']}")


if __name__ == "__main__":
    main()
