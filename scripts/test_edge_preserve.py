# -*- coding: utf-8 -*-
"""验证框选推理时，接触选区边界的预测不会被最小连通域规则删掉。"""
import sys
from pathlib import Path

import numpy as np
import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.ml import postprocess as P


def main():
    pred = np.zeros((20, 20), dtype=np.uint8)
    pred[0, 0] = 1             # 接触左上边界
    pred[10, 10] = 1           # 内部单像元，默认应清理
    prob = np.zeros((3, 20, 20), dtype=np.float32)
    prob[1, 0, 0] = 1.0
    prob[1, 10, 10] = 1.0

    removed = P.remove_isolated(
        pred, torch.device("cpu"), final_prob=prob, preserve_edge=True)
    assert removed[0, 0] == 1
    assert removed[10, 10] == 0

    cleaned = P.final_cleanup(
        removed, torch.device("cpu"), preserve_edge=True)
    assert cleaned[0, 0] == 1
    print("PASS edge preserve")


if __name__ == "__main__":
    main()
