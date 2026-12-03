# -*- coding: utf-8 -*-
"""演示前预检：环境 / 权重 / 依赖 / 数据 / 端口。

用途：start_demo.bat 第一步调用；也可单独运行做体检。
退出码：0 = 全部通过（可能有警告）；1 = 有阻断项。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/preflight.py
"""
import importlib.util
import socket
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

OK, WARN, FAIL = "OK", "WARN", "FAIL"
rows = []


def add(item, status, detail=""):
    rows.append((item, status, detail))
    icon = {OK: "[ OK ]", WARN: "[WARN]", FAIL: "[FAIL]"}[status]
    print(f"  {icon} {item:<22} {detail}")


def main():
    print("=" * 64)
    print("Glacier AI Studio 演示预检")
    print("=" * 64)

    # 1 Python
    v = sys.version_info
    add("Python", OK if v >= (3, 9) else FAIL, f"{v.major}.{v.minor}.{v.micro}")

    # 2 依赖
    need = ["fastapi", "uvicorn", "rasterio", "numpy", "scipy", "torch",
            "matplotlib", "PIL", "shapely", "geopandas"]
    miss = [m for m in need if importlib.util.find_spec(m) is None]
    add("依赖包", OK if not miss else FAIL, "完整" if not miss else f"缺失 {miss}")

    # 3 模型权重
    from app.ml import config as C
    ckpt = Path(str(C.CKPT_PATH))
    if ckpt.exists():
        mb = ckpt.stat().st_size / 1e6
        add("模型权重", OK if mb > 20 else WARN, f"{mb:.1f}MB  {ckpt}")
    else:
        add("模型权重", FAIL, f"不可访问 {ckpt}（F 盘未接或路径变更）")

    # 4 数据目录与数据库
    data = ROOT / "data"
    try:
        data.mkdir(exist_ok=True)
        probe = data / "._write_probe"
        probe.write_text("x", encoding="utf-8")
        probe.unlink()
        add("数据目录可写", OK, str(data))
    except Exception as e:
        add("数据目录可写", FAIL, str(e))

    dbp = data / "glacier.db"
    if dbp.exists():
        try:
            conn = sqlite3.connect(str(dbp))
            n_res = conn.execute("SELECT COUNT(*) FROM result").fetchone()[0]
            n_task = conn.execute("SELECT COUNT(*) FROM task").fetchone()[0]
            conn.close()
            add("数据库", OK, f"{n_task} 任务 / {n_res} 成果")
        except Exception as e:
            add("数据库", FAIL, f"打不开：{e}")
    else:
        add("数据库", WARN, "不存在，首次启动会自动创建（无历史成果）")

    # 5 成果与影像（演示需要有内容）
    if dbp.exists():
        try:
            conn = sqlite3.connect(str(dbp))
            conn.row_factory = sqlite3.Row
            n_img = conn.execute(
                "SELECT COUNT(*) FROM imagery WHERE COALESCE(source,'') NOT LIKE 'archived%'"
            ).fetchone()[0]
            n_single = conn.execute(
                """SELECT COUNT(*) FROM result r JOIN task t ON t.id=r.task_id
                   WHERE t.status='succeeded' AND t.type IN ('local','gee')""").fetchone()[0]
            n_change = conn.execute(
                "SELECT COUNT(*) FROM result WHERE change_tif IS NOT NULL").fetchone()[0]
            conn.close()
            st = OK if (n_img and n_single) else WARN
            add("演示数据", st, f"影像 {n_img} · 单期成果 {n_single} · 变化成果 {n_change}")
        except Exception:
            pass

    # 6 端口
    port = 8011
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        busy = s.connect_ex(("127.0.0.1", port)) == 0
    add("端口 8011", WARN if busy else OK,
        "已被占用（可能已有实例在运行）" if busy else "空闲")

    # 7 GEE 代理（仅演示 GEE 需要）
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        proxy = s.connect_ex(("127.0.0.1", 7897)) == 0
    add("代理 7897（GEE）", OK if proxy else WARN,
        "可用" if proxy else "未开，GEE 相关功能不可用（本地影像解译不受影响）")

    fails = [r for r in rows if r[1] == FAIL]
    warns = [r for r in rows if r[1] == WARN]
    print("-" * 64)
    print(f"结果：{len(rows) - len(fails) - len(warns)} 项通过，"
          f"{len(warns)} 项警告，{len(fails)} 项阻断")
    if fails:
        print("阻断项：" + "；".join(r[0] for r in fails))
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
