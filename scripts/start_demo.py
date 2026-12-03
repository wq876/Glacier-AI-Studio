# -*- coding: utf-8 -*-
"""本地演示启动器：预检 → 起服务 → 等就绪 → 开浏览器。

为什么不用纯 .bat：cmd 的 start/chcp 在非交互环境行为不稳，且中文提示在
GBK 控制台下会乱码。逻辑放 Python 里既能自动化验证，也能保证提示不乱码。

用法：
  双击 start_demo.bat（推荐）
  或 python scripts/start_demo.py
"""
import os
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PORT = int(os.environ.get("GLACIER_PORT", "8011"))
HOST = "127.0.0.1"


def port_open(port=PORT, host=HOST):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.4)
        return s.connect_ex((host, port)) == 0


def main():
    sys.path.insert(0, str(ROOT / "scripts"))
    print("=" * 64)
    print("  Glacier AI Studio  本地演示启动")
    print("=" * 64)

    # 1) 预检
    import preflight
    if preflight.main() != 0:
        print("\n[阻断] 预检未通过，请按上面的提示处理。")
        return 1
    if port_open():
        print(f"\n[提示] 端口 {PORT} 已有服务在运行，直接打开浏览器。")
        webbrowser.open(f"http://{HOST}:{PORT}/")
        return 0

    # 2) 起服务（继承控制台输出，便于看到"模型预热完成"）
    print(f"\n--- 启动服务（模型预加载约 20-40 秒）---")
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PYTHONUTF8="1")
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "app.main:app",
         "--host", HOST, "--port", str(PORT)],
        cwd=str(ROOT), env=env)

    # 3) 等就绪
    for i in range(60):
        if proc.poll() is not None:
            print(f"[错误] 服务进程已退出（退出码 {proc.returncode}），请看上面的报错。")
            return 1
        if port_open():
            print(f"\n服务已就绪：http://{HOST}:{PORT}/")
            if os.environ.get("GLACIER_NO_BROWSER") != "1":
                webbrowser.open(f"http://{HOST}:{PORT}/")
            print("按 Ctrl+C 停止服务。")
            break
        time.sleep(1)
    else:
        print("[错误] 启动超时（60 秒）")
        proc.terminate()
        return 1

    # 4) 守护：Ctrl+C 时优雅退出
    try:
        proc.wait()
    except KeyboardInterrupt:
        print("\n正在停止服务…")
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except Exception:
            proc.kill()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
