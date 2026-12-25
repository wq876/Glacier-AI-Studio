# -*- coding: utf-8 -*-
"""跨年月份时间窗回归测试。

覆盖两件事：
1. 后端能把 YYYY 占位日期段按候选年份逐个展开；
2. 前端生成的 GEE 查询日期段不会跨年合并成连续区间。
"""
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "scripts"))


def check(name, ok, detail=""):
    print(("  PASS " if ok else "  FAIL ") + name + (("  -> " + detail) if detail else ""))
    if not ok:
        raise AssertionError(name)


def test_backend_expand():
    from app.gee_fusion import _expand_date_ranges

    got = _expand_date_ranges(
        [["YYYY-06-01", "YYYY-08-31"]],
        [2022, 2023, 2024],
    )
    expect = [
        ["2022-06-01", "2022-08-31"],
        ["2023-06-01", "2023-08-31"],
        ["2024-06-01", "2024-08-31"],
    ]
    check("后端占位日期段按年展开", got == expect, json.dumps(got))

    absolute = [["2025-06-01", "2025-06-30"], ["2025-08-01", "2025-08-31"]]
    check("绝对日期段保持原样", _expand_date_ranges(absolute, [2025]) == absolute)


def test_frontend_ranges():
    from ui_test import BASE, CDP

    c = CDP()
    try:
        c.launch("about:blank")
        c.goto(BASE + "/workbench.html")
        for _ in range(30):
            time.sleep(1)
            if c.eval("typeof windowDateRanges === 'function'"):
                break
        c.eval("geeYear.value='2023';geeYearEnd.value='2026';"
               "document.querySelectorAll('.gee-month').forEach(x=>x.checked=['6','7','8'].includes(x.value));"
               "updateGeeCond()")
        got = c.eval("windowDateRanges(geeTimeWindow())")
        expect_query = [
            [f"{year}-06-01", f"{year}-08-31"]
            for year in range(2023, 2027)
        ]
        check("前端查询段按年生成", got and got.get("query") == expect_query,
              json.dumps(got, ensure_ascii=False))
        check("前端后端占位段只保留月份组",
              got and got.get("placeholder") == [["YYYY-06-01", "YYYY-08-31"]],
              json.dumps(got, ensure_ascii=False))

        c.eval("document.querySelectorAll('.gee-month').forEach(x=>x.checked=['6','8'].includes(x.value));"
               "updateGeeCond()")
        got2 = c.eval("windowDateRanges(geeTimeWindow())")
        expect2 = []
        for year in range(2023, 2027):
            expect2.extend([
                [f"{year}-06-01", f"{year}-06-30"],
                [f"{year}-08-01", f"{year}-08-31"],
            ])
        check("不连续月份按年逐段生成", got2 and got2.get("query") == expect2,
              json.dumps(got2, ensure_ascii=False))
    finally:
        c.close()


def main():
    test_backend_expand()
    test_frontend_ranges()
    print("\nGEE 跨年时间窗测试通过")


if __name__ == "__main__":
    main()
