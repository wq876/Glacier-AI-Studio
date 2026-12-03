# -*- coding: utf-8 -*-
"""T3 API 测试：年份校验规则 + 变化矩阵核心集成。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_change_api.py
（需服务已启动；年份校验通过 HTTP，核心已在 test_change.py 覆盖）
"""
import sys
import urllib.error
import urllib.request
import json

BASE = "http://127.0.0.1:8011"


def post(path, payload):
    data = json.dumps(payload).encode()
    req = urllib.request.Request(BASE + path, data=data,
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.load(r)
    except urllib.error.HTTPError as e:
        return e.code, json.load(e)


def main():
    cases = [
        ("年份早于2016", {"bbox": [85, 43, 85.01, 43.01], "year_t1": 2015, "year_t2": 2020}, 400),
        ("T2不晚于T1", {"bbox": [85, 43, 85.01, 43.01], "year_t1": 2020, "year_t2": 2020}, 400),
        ("T2晚于今年", {"bbox": [85, 43, 85.01, 43.01], "year_t1": 2024, "year_t2": 2030}, 400),
        ("缺区域", {"year_t1": 2020, "year_t2": 2025}, 400),
        # 合法用例用 dry_run：走相同校验逻辑但不创建任务，不污染真实库
        # （曾因此把 bbox=[85,43,85.01,43.01] 测试任务真实跑完并落库）
        ("合法1年间距", {"bbox": [85, 43, 85.01, 43.01], "year_t1": 2024,
                        "year_t2": 2025, "dry_run": True}, 200),
    ]
    ok = 0
    for name, payload, expect in cases:
        code, body = post("/api/change/run", payload)
        passed = code == expect
        print(("  ✅ " if passed else "  ❌ ") + f"{name}: {code} (期望 {expect})"
              + (f" — {body.get('detail', '')[:60]}" if isinstance(body, dict) else ""))
        ok += passed
    # dry_run 返回结构校验
    code, body = post("/api/change/run", cases[-1][1])
    if code == 200:
        passed = body.get("dry_run") is True and body.get("task_id") is None
        print(("  ✅ " if passed else "  ❌ ") + "dry_run 不创建任务")
        ok += passed
    print(f"\n{ok}/{len(cases)} 通过")
    if ok != len(cases):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
