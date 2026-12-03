# -*- coding: utf-8 -*-
"""推理服务：加载模型 + 16 波段校验 + 归一化 + 滑窗/TTA + 后处理 + 统计。

设计约束：
- 不在 FastAPI 请求线程中推理；本类由后台任务调用。
- 模型单例；GPU/CPU 自动选择。
- 每个阶段通过 progress_cb(stage, pct, msg) 上报真实进度。
- 大影像分块读取（避免一次性载入 3GB COG）。
"""
import gc
import os
import time
from pathlib import Path

import numpy as np
import rasterio
import torch

from . import config as C
from .models import load_model
from .postprocess import hanning_window_2d, run_postprocess, pick_rgi_shp


class InferenceService:
    def __init__(self, ckpt_path=None, device=None, lazy=False):
        self.ckpt_path = Path(ckpt_path) if ckpt_path else C.CKPT_PATH
        self.device = torch.device(device) if device else torch.device("cuda" if torch.cuda.is_available() else "cpu")
        self.model = None
        self._loaded = False
        if not lazy:
            self.load()

    def load(self):
        if self._loaded:
            return
        t0 = time.time()
        self.model, self.device = load_model(self.ckpt_path, self.device)
        self._loaded = True
        self.load_seconds = time.time() - t0
        return self

    @staticmethod
    def _band_indices(n_bands):
        """决定从影像读取哪些通道（1-based）。

        - 影像波段数 == 模型输入数：直接全读
        - 影像为 16 波段源影像：按 profile 的 SRC_IDX16 抽取子集
        """
        if n_bands == C.IN_CHANNELS:
            return list(range(1, C.IN_CHANNELS + 1))
        if n_bands >= 16:
            return [i + 1 for i in C.SRC_IDX16]
        raise ValueError(
            f"波段数不匹配：影像 {n_bands} 波段，模型需要 {C.IN_CHANNELS} 波段"
            f"（或 16 波段源影像，按 {C.MODEL_PROFILE} 抽取）")

    def validate(self, src):
        """检查坐标系、分辨率、波段数与数据范围。返回报告 dict。"""
        report = {
            "bands": src.count,
            "size": [src.width, src.height],
            "crs": str(src.crs),
            "resolution": list(src.res),
            "dtype": src.dtypes[0],
            "nodata": src.nodata,
        }
        problems = []
        if src.count < C.IN_CHANNELS and src.count < 16:
            problems.append(f"波段数不足：{src.count}（需要 {C.IN_CHANNELS} 或 16）")
        if not src.crs:
            problems.append("缺少坐标系")
        report["problems"] = problems
        return report

    def predict_tile(self, img_norm, progress_cb=None, stage_offset=0.0, stage_span=1.0):
        """对一个 (16,H,W) 归一化数组做滑窗 + TTA，返回概率图 (3,H,W)。
        img_norm 已裁剪到有效区域（去 padding 前）。此处完成 padding/滑窗/裁剪。"""
        _, H, W = img_norm.shape
        IS, ST = C.INPUT_SIZE, C.STRIDE
        pad_m = IS // 2
        extra_h = ST - ((H + 2 * pad_m) % ST) if (H + 2 * pad_m) % ST != 0 else 0
        extra_w = ST - ((W + 2 * pad_m) % ST) if (W + 2 * pad_m) % ST != 0 else 0
        pt, pb = pad_m, pad_m + extra_h
        pl, pr = pad_m, pad_m + extra_w
        # 反射填充：让边缘像素的滑窗上下文来自真实影像（0 填充相当于"平均影像"，
        # 会在影像四周造成人造边界的分类偏差）。numpy 的 reflect 支持 pad 超过维度，
        # 但要求维度 >= 2，极窄影像退化为常量填充。
        pad_mode = "reflect" if min(H, W) >= 2 else "constant"
        pad_kw = {} if pad_mode == "reflect" else {"constant_values": 0}
        img_pad = np.pad(img_norm, ((0, 0), (pt, pb), (pl, pr)), mode=pad_mode, **pad_kw)
        _, Hp, Wp = img_pad.shape

        prob_map = np.zeros((3, Hp, Wp), dtype=np.float32)
        weight_map = np.zeros((Hp, Wp), dtype=np.float32)
        wk = hanning_window_2d(IS)
        ys = list(range(0, Hp - IS + 1, ST))
        xs = list(range(0, Wp - IS + 1, ST))
        total = len(ys) * len(xs)

        with torch.no_grad():
            for i, y in enumerate(ys):
                for j, x in enumerate(xs):
                    patch = torch.from_numpy(img_pad[:, y:y + IS, x:x + IS]).unsqueeze(0).to(self.device)
                    p1 = torch.softmax(self.model(patch)[0], 1)
                    p2 = torch.flip(torch.softmax(self.model(torch.flip(patch, [3]))[0], 1), [3])
                    p3 = torch.flip(torch.softmax(self.model(torch.flip(patch, [2]))[0], 1), [2])
                    avg = (p1 * C.TTA_WEIGHTS[0] + p2 * C.TTA_WEIGHTS[1] + p3 * C.TTA_WEIGHTS[2]).cpu().numpy()[0]
                    prob_map[:, y:y + IS, x:x + IS] += avg * wk
                    weight_map[y:y + IS, x:x + IS] += wk
                    if progress_cb and (i * len(xs) + j) % max(1, total // 20) == 0:
                        frac = (i * len(xs) + j) / max(1, total)
                        progress_cb("inference", stage_offset + stage_span * 0.8 * frac,
                                    f"滑窗 {i*len(xs)+j+1}/{total}")

        weight_map[weight_map == 0] = 1e-6
        final_prob = (prob_map / weight_map)[:, pt:pt + H, pl:pl + W]

        # 阈值过滤 + 边缘裁剪
        pt_t = torch.from_numpy(final_prob).to(self.device)
        pred = torch.argmax(pt_t, dim=0).byte()
        pred[(pred == 1) & (pt_t[1] <= C.ICE_CONF_THRESH)] = 0
        pred[(pred == 2) & (pt_t[2] <= C.DEBRIS_CONF_THRESH)] = 0
        pred = pred.cpu().numpy()

        # 说明：这里原先会再裁掉四周 EC(=32) 像素。但 padding 已用 pad_m=IS//2(=128)
        # 保证原图每个像素都被某个 256×256 窗口以"中心附近"覆盖（Hanning 权重充足），
        # 再裁边等于丢掉影像边缘一整圈的合法预测——表现为地图上分类图比影像小一圈。
        # 现改为保留全部像素（配合反射填充保证边缘质量）；EDGE_CROP 保留仅用于
        # 兼容旧成果与 CROP_MARGIN 语义，不再参与裁剪。

        del prob_map, weight_map, img_pad, pt_t
        gc.collect()
        if self.device.type == "cuda":
            torch.cuda.empty_cache()
        return pred, final_prob

    def infer(self, input_tif, output_tif=None, rgi_shp=None, crop=None,
              apply_post=True, auto_rgi=False, mask_geoms=None, progress_cb=None):
        """完整推理。
        crop=(y0,y1,x0,x1) 用于只测局部（大影像快速验证）。
        auto_rgi=True 时按影像经纬度范围自动选覆盖它的 RGI shp。
        mask_geoms: shapely geometry 列表；非空时区外像元置 0（按行政区解译）。"""
        self.load()
        t0 = time.time()
        input_tif = Path(input_tif)
        with rasterio.open(input_tif) as src:
            report = self.validate(src)
            if report["problems"]:
                raise ValueError("; ".join(report["problems"]))
            if crop:
                y0, y1, x0, x1 = [int(v) for v in crop]
                # 区域大小限制：防止误选超大范围导致 OOM / 超长耗时
                if (x1 - x0) > C.MAX_REGION_SIDE or (y1 - y0) > C.MAX_REGION_SIDE:
                    raise ValueError(
                        f"解译区域过大：{x1-x0}×{y1-y0} 像元，单边上限 {C.MAX_REGION_SIDE}"
                        f"（约 80km @10m），请缩小范围或按行政区/子区分块解译")
                # 外扩读取：让「用户框内」像素获得充分滑窗覆盖，
                # 推理后只丢弃外扩部分，框内结果完整保留（不丢边缘）
                ry0 = max(0, y0 - C.CROP_MARGIN)
                ry1 = min(src.height, y1 + C.CROP_MARGIN)
                rx0 = max(0, x0 - C.CROP_MARGIN)
                rx1 = min(src.width, x1 + C.CROP_MARGIN)
                if ry1 - ry0 < 8 or rx1 - rx0 < 8:
                    raise ValueError(f"解译范围过小（{rx1-rx0}×{ry1-ry0} 像元）")
                idxs = self._band_indices(src.count)
                img = src.read(idxs, window=((ry0, ry1), (rx0, rx1))).astype(np.float32)
                profile = src.profile.copy()
                profile.update(height=ry1 - ry0, width=rx1 - rx0)
                base_transform = src.transform
                read_win = (ry0, rx0)
            else:
                if src.width > C.MAX_REGION_SIDE or src.height > C.MAX_REGION_SIDE:
                    raise ValueError(
                        f"整幅影像过大：{src.width}×{src.height}，单边上限 {C.MAX_REGION_SIDE}，"
                        f"请改用框选区域或行政区分区解译")
                idxs = self._band_indices(src.count)
                img = src.read(idxs).astype(np.float32)
                profile = src.profile.copy()
                base_transform = src.transform
                read_win = (0, 0)
            crs = src.crs
            bounds = tuple(src.bounds)
        if auto_rgi and rgi_shp is None and crs is not None:
            from rasterio.warp import transform_bounds
            if str(crs) != "EPSG:4326":
                bounds = transform_bounds(crs, "EPSG:4326", *bounds)
            rgi_shp = pick_rgi_shp(bounds)
        if progress_cb:
            progress_cb("load", 0.05,
                        f"读取 {input_tif.name} {img.shape[1]}x{img.shape[2]} | "
                        f"RGI={'自动:'+rgi_shp.name if rgi_shp else '无'}")

        img = np.nan_to_num(img, nan=0.0, posinf=1e6, neginf=-1e6)
        norm = np.clip((img - C.GLOBAL_MEAN) / C.GLOBAL_STD, C.CLIP_MIN, C.CLIP_MAX).astype(np.float32)
        slope = img[C.IDX_SLOPE].copy()
        dem = img[C.IDX_DEM].copy()
        del img
        gc.collect()

        H0, W0 = norm.shape[1], norm.shape[2]
        pred, final_prob = self.predict_tile(norm, progress_cb, stage_offset=0.05, stage_span=0.75)
        del norm
        gc.collect()

        # 1) 抵消 predict_tile 内部的 EC 边缘裁剪（slope/dem 同步对齐，否则坡度高程错位）
        H, W = pred.shape
        ec_y = (H0 - H) // 2
        ec_x = (W0 - W) // 2
        slope = slope[ec_y:ec_y + H, ec_x:ec_x + W]
        dem = dem[ec_y:ec_y + H, ec_x:ec_x + W]
        # pred[0,0] 对应的原图行列
        out_y0 = read_win[0] + ec_y
        out_x0 = read_win[1] + ec_x

        # 2) 框选区域：再裁到用户框内 —— 外扩部分丢弃，框内完整保留
        if crop:
            cy0 = max(0, y0 - out_y0)
            cy1 = min(H, y1 - out_y0)
            cx0 = max(0, x0 - out_x0)
            cx1 = min(W, x1 - out_x0)
            if cy1 <= cy0 or cx1 <= cx0:
                raise ValueError("所选区域与影像有效数据范围无重叠")
            pred = pred[cy0:cy1, cx0:cx1]
            final_prob = final_prob[:, cy0:cy1, cx0:cx1]
            slope = slope[cy0:cy1, cx0:cx1]
            dem = dem[cy0:cy1, cx0:cx1]
            out_y0 += cy0
            out_x0 += cx0
            H, W = pred.shape

        # 3) 用「实际输出区域」重算 transform 与 profile（地理参考必须与裁剪严格同步）
        T = base_transform
        profile["transform"] = rasterio.transform.from_origin(
            T.c + out_x0 * T.a, T.f + out_y0 * T.e, abs(T.a), abs(T.e))
        profile.update(height=H, width=W)

        if apply_post:
            if progress_cb:
                progress_cb("post", 0.82, "后处理开始")
            pred, post_log = run_postprocess(pred, final_prob, slope, dem, self.device,
                                             rgi_shp=rgi_shp,
                                             profile=profile if rgi_shp else None, verbose=False)
        else:
            post_log = ["后处理未启用（apply_post=False）"]
        if progress_cb:
            progress_cb("done", 0.98, "后处理完成")

        # 行政区/多边形 mask：区外像元置 0（仅保留区内结果与统计）
        if mask_geoms:
            from rasterio.features import rasterize
            from shapely.geometry import mapping
            geoms = list(mask_geoms)
            # mask 几何通常为 EPSG:4326；若影像不是 4326，需先投影对齐
            if crs is not None and str(crs) != "EPSG:4326":
                try:
                    from shapely.ops import transform as shp_transform
                    from pyproj import Transformer
                    tr = Transformer.from_crs("EPSG:4326", str(crs), always_xy=True)
                    geoms = [shp_transform(tr.transform, g) for g in geoms]
                except Exception:
                    pass
            m = rasterize(
                [(mapping(g), 1) for g in geoms if g is not None and not g.is_empty],
                out_shape=pred.shape, transform=profile["transform"],
                fill=0, dtype=np.uint8, all_touched=True,
            )
            pred = np.where(m == 1, pred, 255).astype(pred.dtype)
            if progress_cb:
                progress_cb("mask", 0.99,
                            f"区域裁剪：保留 {int((m == 1).sum()):,}/{m.size:,} 像元")

        elapsed = time.time() - t0
        stats = self.compute_stats(pred)
        result = {
            "pred": pred,
            "final_prob": final_prob,
            "stats": stats,
            "elapsed_seconds": elapsed,
            "model": str(self.ckpt_path),
            "device": str(self.device),
            "post_log": post_log,
            "rgi_used": str(rgi_shp) if rgi_shp else None,
            "validation": report,
            "output_shape": [H, W],
        }

        if output_tif:
            output_tif = Path(output_tif)
            output_tif.parent.mkdir(parents=True, exist_ok=True)
            out_profile = profile.copy()
            # 语义约定：0=背景、1=裸冰、2=表碛、255=无效（mask 外），
            # 与 app.change / stats.area 的 255 判定保持一致
            out_profile.update(dtype=rasterio.uint8, count=1, compress="lzw", nodata=255,
                               height=H, width=W)
            # 原子写：先写 .part 再 os.replace 到最终路径。
            # 直接写最终路径时，瓦片/下载/分区统计等读端可能读到半写文件
            # （地图出现撕裂色块、下载到截断 GeoTIFF），重跑时更会截断旧成果。
            tmp_tif = output_tif.with_name(output_tif.name + ".part")
            try:
                with rasterio.open(tmp_tif, "w", **out_profile) as dst:
                    dst.write(pred.astype(np.uint8), 1)
                os.replace(tmp_tif, output_tif)
            except Exception:
                try:
                    Path(tmp_tif).unlink(missing_ok=True)
                except Exception:
                    pass
                raise
            result["output_tif"] = str(output_tif)

            # 概率栅格（3 波段 uint8 = round(p*255)），供不确定性（熵）分析。
            # 只存最终融合概率，不存 TTA 三份（内存/存储 ×3，换来的只是未验证的一致性代理）。
            prob_tif = output_tif.with_name(output_tif.name.replace("_class", "_prob"))
            if str(prob_tif) != str(output_tif):
                pprof = out_profile.copy()
                pprof.update(count=3, dtype=rasterio.uint8, nodata=None)
                tmp_prob = prob_tif.with_name(prob_tif.name + ".part")
                try:
                    with rasterio.open(tmp_prob, "w", **pprof) as dst:
                        dst.write(np.clip(final_prob * 255.0, 0, 255).astype(np.uint8))
                    os.replace(tmp_prob, prob_tif)
                    result["prob_tif"] = str(prob_tif)
                except Exception:
                    try:
                        Path(tmp_prob).unlink(missing_ok=True)
                    except Exception:
                        pass
        return result

    @staticmethod
    def compute_stats(pred):
        """像元统计（面积需外部按投影计算；此处先给像素数与比例）。

        pred 语义：0=背景 1=裸冰 2=表碛 255=无效（mask 外），
        total_pixels 只计有效像元（不含 255）。
        """
        valid = pred != 255
        total = int(valid.sum())
        counts = {i: int(((pred == i) & valid).sum()) for i in range(3)}
        ice, deb = counts[1], counts[2]
        glacier = ice + deb
        return {
            "pixel_counts": counts,
            "total_pixels": total,
            "bare_ice_pixels": ice,
            "debris_pixels": deb,
            "glacier_pixels": glacier,
            "debris_ratio": float(deb / glacier) if glacier else 0.0,
        }
