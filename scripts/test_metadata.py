# -*- coding: utf-8 -*-
"""阶段B 红-绿：成果元数据追溯测试。

要求字段（用户列）：AOI/影像来源与获取时间/输入波段/预处理版本/模型名称版本/
权重SHA256/推理参数/后处理参数/面积统计方法/输出路径/创建时间/任务ID。

运行：D:/Miniconda_3/envs/gee/python.exe scripts/test_metadata.py
"""
import sys
import hashlib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app import db
from app.ml import config as C

# 服务启动时会调用 init_db 做轻量迁移；独立脚本需显式触发
db.init_db()

issues = []


def check(name, ok, detail=""):
    print(("  ✅ " if ok else "  ❌ ") + name + (("  → " + detail) if detail else ""))
    if not ok:
        issues.append(name)


def main():
    # 1 schema 有 meta_json 列
    with db.get_conn() as c:
        cols = [r[1] for r in c.execute("PRAGMA table_info(result)")]
    check("result 表有 meta_json 列", "meta_json" in cols, str(cols))

    # 2 create_result 支持 meta 参数，并能读回
    tmp_tif = ROOT / "data" / "_test_meta.tif"
    tmp_tif.write_bytes(b"test")
    rid = db.create_result(task_id=9999, class_tif=str(tmp_tif), model_profile=C.MODEL_PROFILE)
    meta = {
        "model": {"name": "UNet++", "profile": C.MODEL_PROFILE, "mIoU": C.MODEL_MIOU,
                  "weight_path": str(C.CKPT_PATH),
                  "weight_sha256": hashlib.sha256(str(C.CKPT_PATH).encode()).hexdigest()},
        "input": {"bands": C.BAND_NAMES, "in_channels": C.IN_CHANNELS,
                  "source": "gee", "capture_date": "2025"},
        "params": {"auto_rgi": True, "apply_post": True},
        "preprocess_version": "v1",
        "area_method": "latitude_band_sphere_integral",
        "quality": {"verdict": "PASS"},
    }
    db.set_result_meta(rid, meta)
    got = db.get_result_meta(rid)
    check("元数据可写入读回", got.get("model", {}).get("profile") == C.MODEL_PROFILE,
          str(got.get("model", {})))
    check("权重SHA256已记录", "weight_sha256" in got.get("model", {}), "")
    check("波段配置已记录", got.get("input", {}).get("in_channels") == C.IN_CHANNELS, "")

    # 3 追溯字段完整性（用刚才写入的 meta 检查）
    required = ["model", "input", "params", "preprocess_version", "area_method", "quality"]
    check("追溯字段齐全", all(k in got for k in required),
          f"缺 {[k for k in required if k not in got]}")

    # 清理测试数据
    with db.get_conn() as c:
        c.execute("DELETE FROM result WHERE task_id=9999")
    tmp_tif.unlink(missing_ok=True)

    print("\n" + "=" * 55)
    if issues:
        print(f"发现 {len(issues)} 个问题：" + "、".join(issues))
        raise SystemExit(1)
    print("成果元数据追溯测试通过")


if __name__ == "__main__":
    main()
