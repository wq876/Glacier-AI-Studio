# -*- coding: utf-8 -*-
"""PDF 专题报告测试（TDD：先写测试）。

核心约束：报告里的每个数字都必须来自数据库/统计接口，不能在报告代码里
出现任何硬编码面积或精度值——否则一旦成果重跑，报告就与平台数据不一致。
"""
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def pdf_page_count(path):
    """不引入 PyPDF2：数 /Type /Page 对象。"""
    data = Path(path).read_bytes()
    return data.count(b"/Type /Page") - data.count(b"/Type /Pages")


def main():
    from app import report as RP
    from app import db

    conn = sqlite3.connect(str(ROOT / "data" / "glacier.db"))
    conn.row_factory = sqlite3.Row
    rid = conn.execute("""SELECT r.id FROM result r JOIN task t ON t.id=r.task_id
                          WHERE t.type IN ('local','gee') AND t.status='succeeded'
                          ORDER BY r.id DESC LIMIT 1""").fetchone()["id"]
    print(f"  测试成果：#{rid}")

    print("\n[1] 数据采集必须来自数据库，不得硬编码")
    data = RP.collect_report_data(rid)
    stats = db.get_stats(rid)
    for k in ("glacier_area_km2", "bare_ice_area_km2", "debris_area_km2", "debris_ratio"):
        got = data["areas"].get(k)
        expect = stats.get(k)
        check(f"{k} 与 stat 一致", got is not None and abs(got - expect) < 1e-9,
              f"报告 {got} vs DB {expect}")
    check("含面积口径说明", bool(data.get("area_method")), str(data.get("area_method"))[:40])
    check("含质量结论", bool(data.get("quality_verdict")), str(data.get("quality_verdict")))
    check("含交叉验证差异", data.get("rel_diff_pct") is not None,
          str(data.get("rel_diff_pct")))
    check("含生成时间", bool(data.get("generated_at")), data.get("generated_at", ""))

    print("\n[2] 缺失 meta 的历史成果要优雅降级")
    legacy = conn.execute("""SELECT r.id FROM result r WHERE r.meta_json IS NULL LIMIT 1""").fetchone()
    if legacy:
        d2 = RP.collect_report_data(legacy["id"])
        check("历史成果不抛异常", d2 is not None, f"result#{legacy['id']}")
        check("历史成果标注无追溯", d2.get("model_sha") in (None, ""),
              str(d2.get("model_sha")))

    print("\n[3] 生成 PDF")
    outdir = ROOT / "data" / "_test_report"
    outdir.mkdir(parents=True, exist_ok=True)
    out = outdir / f"report_{rid}.pdf"
    RP.build_report(rid, out)
    check("PDF 文件已生成", out.exists())
    if out.exists():
        size = out.stat().st_size
        check("文件大小 > 30KB", size > 30_000, f"{size/1024:.0f}KB")
        n = pdf_page_count(out)
        check("页数 >= 6", n >= 6, f"{n} 页")

    print("\n" + "=" * 58)
    if issues:
        print(f"失败 {len(issues)} 项：" + "、".join(issues))
        raise SystemExit(1)
    print("PDF 报告测试通过")


if __name__ == "__main__":
    main()
