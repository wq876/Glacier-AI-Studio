# -*- coding: utf-8 -*-
"""8 阶段后处理，从原仓库 tools/postprocess.py 移植。

与原脚本的差异（均已记录）：
1. RGI 缓冲区改为可选：无 shp 时跳过 S2 的"缓冲区内/外"分支与 S5/S6，
   改用统一阈值，使非天山区域可用。
2. DEVICE 由参数传入，不再用模块级全局。
3. cupy/cucim 仍为可选加速，缺失时自动 fallback 到 scipy。
"""
from functools import lru_cache
from pathlib import Path

import numpy as np
import rasterio
import torch
import torch.nn.functional as F
from scipy import ndimage as ndi

from . import config as C

try:
    import cupy as cp
    from cucim.skimage.measure import label as cucim_label
    HAS_CUCIM = True
except ImportError:
    HAS_CUCIM = False


# ---------- 基础工具 ----------
def hanning_window_2d(n):
    w = np.hanning(n + 2)[1:-1]
    w2 = np.outer(w, w)
    return (w2 / w2.max()).astype(np.float32)


def label_gpu(binary_mask_np, device=None):
    """连通域标记：cucim(GPU) 优先，fallback scipy(CPU)。返回 int32 numpy。"""
    if HAS_CUCIM and device is not None and device.type == "cuda":
        try:
            mask_cp = cp.asarray(binary_mask_np.astype(np.uint8))
            labeled_cp = cucim_label(mask_cp, connectivity=2)
            num = int(labeled_cp.max())
            out = cp.asnumpy(labeled_cp).astype(np.int32)
            del mask_cp, labeled_cp
            cp.get_default_memory_pool().free_all_blocks()
            return out, num
        except Exception:
            pass
    labeled, num = ndi.label(binary_mask_np, structure=np.ones((3, 3), dtype=bool))
    return labeled.astype(np.int32), int(num)


def gpu_dilate(mask_t, ks=3):
    t = mask_t.float().unsqueeze(0).unsqueeze(0)
    out = F.max_pool2d(t, kernel_size=ks, stride=1, padding=ks // 2)
    return out.squeeze() > 0


def _touches_border(mask_t):
    """连通域是否接触当前推理窗口边界。

    框选推理时，窗口边界就是用户选区边界。边缘连通域被保留，
    避免后处理碎片清理造成结果相对选区向内收缩。
    """
    return bool(
        mask_t[0].any().item()
        or mask_t[-1].any().item()
        or mask_t[:, 0].any().item()
        or mask_t[:, -1].any().item()
    )


def fill_internal_holes(mask_t, device, max_hole_size=100):
    hole_t = ~mask_t
    if not hole_t.any():
        return mask_t
    hole_np = hole_t.cpu().numpy()
    labeled, n = ndi.label(hole_np)
    if n == 0:
        return mask_t
    sizes = ndi.sum(hole_np, labeled, range(1, n + 1))
    small_ids = np.where(np.array(sizes) < max_hole_size)[0] + 1
    if len(small_ids) == 0:
        return mask_t
    small_mask = np.isin(labeled, small_ids)
    mask_np = mask_t.cpu().numpy()
    mask_np[small_mask] = True
    return torch.from_numpy(mask_np).to(device)


def rasterize_rgi_buffer(shp_path, profile):
    import geopandas as gpd
    from rasterio.features import rasterize
    from shapely.geometry import mapping, box
    from rasterio.warp import transform_bounds

    H, W = profile["height"], profile["width"]
    img_bounds = rasterio.transform.array_bounds(H, W, profile["transform"])
    # shp 为 EPSG:4326；用 bbox 只读取与影像相交的要素（避免加载全量 2.8 万条）
    if str(profile["crs"]) != "EPSG:4326":
        qbox = transform_bounds(str(profile["crs"]), "EPSG:4326", *img_bounds)
    else:
        qbox = img_bounds
    try:
        gdf = gpd.read_file(str(shp_path), bbox=tuple(qbox))
    except Exception:
        gdf = gpd.read_file(str(shp_path))
    if gdf.crs is None:
        gdf = gdf.set_crs("EPSG:4326")
    if str(gdf.crs) != str(profile["crs"]):
        gdf = gdf.to_crs(profile["crs"])
    if len(gdf) == 0:
        return np.zeros((H, W), dtype=np.uint8)
    return rasterize(
        [(mapping(g), 1) for g in gdf.geometry if g is not None and not g.is_empty],
        out_shape=(H, W), transform=profile["transform"],
        fill=0, dtype=np.uint8, all_touched=True,
    )


@lru_cache(maxsize=16)
def _shp_total_bounds(path_str, mtime):
    """缓存 shp 外接矩形（只读文件头，快），用于快速排除不相关 shp。"""
    try:
        import pyogrio
        return tuple(float(v) for v in pyogrio.read_info(path_str)["total_bounds"])
    except Exception:
        return None


def pick_rgi_shp(bounds, shp_files=None):
    """根据影像经纬度范围 (west,south,east,north) 选覆盖它的 RGI shp。
    先用缓存的外接矩形快速排除，命中后再做精确几何判断。"""
    import geopandas as gpd
    from shapely.geometry import box
    if not shp_files:
        from .config import RGI_SHP_FILES
        shp_files = RGI_SHP_FILES
    w, s, e, n = bounds
    img_box = box(*bounds)
    for p in shp_files:
        p = Path(p) if not isinstance(p, Path) else p
        if not p.exists():
            continue
        bb = _shp_total_bounds(str(p), p.stat().st_mtime)
        if bb:
            # 外接矩形不相交 → 直接跳过（不读文件）
            if bb[2] < w or bb[0] > e or bb[3] < s or bb[1] > n:
                continue
        try:
            gdf = gpd.read_file(str(p), bbox=tuple(bounds))
            if gdf.crs is None:
                gdf = gdf.set_crs("EPSG:4326")
            if str(gdf.crs) != "EPSG:4326":
                gdf = gdf.to_crs("EPSG:4326")
            if len(gdf) and gdf.intersects(img_box).any():
                return p
        except Exception:
            continue
    return None


# ---------- S2: 连通域逻辑过滤 ----------
def remove_isolated(pred_array, device, final_prob=None, rgi_buffer=None,
                    preserve_edge=False):
    ice_np = pred_array == 1
    debris_np = pred_array == 2
    labeled_ice, num_ice = label_gpu(ice_np, device)
    labeled_deb, num_deb = label_gpu(debris_np, device)

    ice_t = torch.from_numpy(ice_np).to(device)
    deb_t = torch.from_numpy(debris_np).to(device)
    lice_t = torch.from_numpy(labeled_ice).to(device)
    ldeb_t = torch.from_numpy(labeled_deb).to(device)
    buf_t = torch.from_numpy(rgi_buffer).to(device) if rgi_buffer is not None else None
    prob_t = torch.from_numpy(final_prob).to(device) if final_prob is not None else None

    ice_t = fill_internal_holes(ice_t, device, C.HOLE_MAX_PIXELS)
    deb_t = fill_internal_holes(deb_t, device, C.HOLE_MAX_PIXELS)
    dil_deb = gpu_dilate(deb_t)

    debris_to_remove, keep_ice = set(), []

    if num_ice > 0:
        ice_sizes = torch.bincount(lice_t[ice_t].flatten(), minlength=num_ice + 1)
        for idx in range(1, num_ice + 1):
            comp = lice_t == idx
            size = int(ice_sizes[idx].item())
            in_buf = bool((comp & (buf_t == 1)).any().item()) if buf_t is not None else True
            min_iso = C.ICE_MIN_PIXELS if in_buf else C.ICE_MIN_PIXELS_OUTSIDE
            touches_d = bool((comp & dil_deb).any().item())
            keep_border = preserve_edge and _touches_border(comp)
            if touches_d:
                contact = ldeb_t[gpu_dilate(comp) & deb_t].unique()
                contact = contact[contact > 0]
                deb_total = sum(int((ldeb_t == d).sum().item()) for d in contact) if len(contact) else 0
                if size + deb_total < C.ICE_MIN_PIXELS:
                    debris_to_remove.update(int(d) for d in contact.cpu().tolist())
                elif keep_border or in_buf or size >= C.ICE_MIN_PIXELS_OUTSIDE:
                    keep_ice.append(idx)
                else:
                    debris_to_remove.update(int(d) for d in contact.cpu().tolist())
            elif keep_border or size >= min_iso:
                keep_ice.append(idx)

    valid_ice = torch.isin(lice_t, torch.tensor(keep_ice, dtype=torch.int32, device=device)) if keep_ice else torch.zeros_like(ice_t)
    dil_ice = gpu_dilate(valid_ice)
    dil_ice_10 = gpu_dilate(valid_ice, ks=21)
    keep_deb = []

    if num_deb > 0:
        deb_sizes = torch.bincount(ldeb_t[deb_t].flatten(), minlength=num_deb + 1)
        for idx in range(1, num_deb + 1):
            if idx in debris_to_remove:
                continue
            comp = ldeb_t == idx
            keep_border = preserve_edge and _touches_border(comp)
            if keep_border or bool((comp & dil_ice).any().item()):
                keep_deb.append(idx)
            elif prob_t is not None and float(prob_t[2][comp].mean().item()) > C.RGI_CONF_THRESH_OUTSIDE:
                keep_deb.append(idx)
            elif prob_t is None and bool((comp & dil_ice_10).any().item()):
                keep_deb.append(idx)

    valid_deb = torch.isin(ldeb_t, torch.tensor(keep_deb, dtype=torch.int32, device=device)) if keep_deb else torch.zeros_like(deb_t)
    result = torch.zeros_like(torch.from_numpy(pred_array).to(device), dtype=torch.uint8)
    result[valid_ice] = 1
    result[valid_deb] = 2

    # 全局最小前景过滤
    fg = (result > 0).cpu().numpy()
    labeled_all, num_all = label_gpu(fg, device)
    if num_all > 0:
        lab_t = torch.from_numpy(labeled_all).to(device)
        fg_t = torch.from_numpy(fg).to(device)
        sizes = torch.bincount(lab_t[fg_t].flatten(), minlength=num_all + 1)
        keep = []
        for i in range(1, num_all + 1):
            comp = lab_t == i
            if preserve_edge and _touches_border(comp):
                keep.append(i)
            elif int(sizes[i].item()) >= C.ICE_MIN_PIXELS:
                keep.append(i)
        if keep:
            result[~torch.isin(lab_t, torch.tensor(keep, dtype=torch.int32, device=device))] = 0
        else:
            result[fg_t] = 0
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return result.cpu().numpy()


# ---------- S3: 表碛坡度/高程过滤 ----------
def filter_debris_by_slope_elevation(pred, slope, dem):
    deb = pred == 2
    bad = deb & ((slope > C.DEBRIS_SLOPE_MAX) | (dem >= C.DEBRIS_ELEV_MAX))
    out = pred.copy()
    out[bad] = 0
    return out


# ---------- S4: 间隙填补 ----------
def fill_gaps(pred, slope, device):
    bg = pred == 0
    labeled, num = label_gpu(bg, device)
    if num == 0:
        return pred
    out = pred.copy()
    lab_t = torch.from_numpy(labeled).to(device)
    slope_t = torch.from_numpy(slope).to(device)
    bg_t = torch.from_numpy(bg).to(device)
    pred_t = torch.from_numpy(pred).to(device)
    sizes = torch.bincount(lab_t[bg_t].flatten(), minlength=num + 1)
    result_t = pred_t.clone()
    for lid in range(1, num + 1):
        area = int(sizes[lid].item())
        if area > C.GAP_MAX_PIXELS:
            continue
        comp = lab_t == lid
        if float(slope_t[comp].max().item()) >= C.GAP_SLOPE_MAX:
            continue
        dil = gpu_dilate(comp)
        bnd = pred_t[dil & ~comp]
        if bnd.numel() == 0:
            continue
        r_ice = float((bnd == 1).sum().item()) / bnd.numel()
        r_deb = float((bnd == 2).sum().item()) / bnd.numel()
        if r_ice < C.GAP_ICE_RATIO or r_deb < C.GAP_DEBRIS_RATIO:
            continue
        result_t[comp] = 2
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return result_t.cpu().numpy()


# ---------- S5: RGI 缓冲区软约束 ----------
def apply_rgi_constraint(pred, final_prob, buf_raster, device):
    pred_t = torch.from_numpy(pred.copy()).to(device)
    prob_t = torch.from_numpy(final_prob).to(device)
    buf_t = torch.from_numpy(buf_raster).to(device)
    H, W = pred.shape
    rows = torch.arange(H, device=device).unsqueeze(1).expand(H, W)
    cols = torch.arange(W, device=device).unsqueeze(0).expand(H, W)
    conf = prob_t[pred_t.long(), rows, cols]
    outside = buf_t == 0
    bad = outside & (pred_t > 0) & (conf <= C.RGI_CONF_THRESH_OUTSIDE)
    pred_t[bad] = 0
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return pred_t.cpu().numpy()


# ---------- S7: 最终全局清理 ----------
def final_cleanup(pred, device, min_pixels=None, preserve_edge=False):
    min_pixels = min_pixels or C.ICE_MIN_PIXELS
    fg = pred > 0
    labeled, num = label_gpu(fg, device)
    if num == 0:
        return pred
    pred_t = torch.from_numpy(pred).to(device)
    fg_t = torch.from_numpy(fg).to(device)
    lab_t = torch.from_numpy(labeled).to(device)
    sizes = torch.bincount(lab_t[fg_t].flatten(), minlength=num + 1)
    keep = []
    for idx in range(1, num + 1):
        comp = lab_t == idx
        if preserve_edge and _touches_border(comp):
            keep.append(idx)
        elif int(sizes[idx].item()) >= min_pixels:
            keep.append(idx)
    keep = torch.tensor(keep, dtype=torch.int64, device=device)
    if len(keep) > 0:
        pred_t[fg_t & ~torch.isin(lab_t, keep)] = 0
    else:
        pred_t[fg_t] = 0
    if device.type == "cuda":
        torch.cuda.empty_cache()
    return pred_t.cpu().numpy()


def run_postprocess(pred, final_prob, slope, dem, device, rgi_shp=None,
                    profile=None, verbose=False, preserve_edge=False):
    """完整 8 阶段后处理。rgi_shp=None 时跳过 RGI 相关步骤。"""
    log = []

    def say(msg):
        log.append(msg)
        if verbose:
            print("  " + msg)

    buf = None
    if rgi_shp is not None and profile is not None:
        say("栅格化 RGI 缓冲区")
        buf = rasterize_rgi_buffer(rgi_shp, profile)

    # S1 形态学闭运算 + 概率补洞
    # ⚠️ 严格对齐用户可运行脚本：MorphoGPU(kernel_size=1)，
    # closing = erosion(dilation(t))，max_pool2d 核=1 时近似恒等。
    # 不得擅自改成 3x3——会额外连接前景、改变分类结果。
    say("S1 形态学闭运算(ks=1) + 概率补洞")
    pred_t = torch.from_numpy(pred).to(device)
    fg = (pred_t > 0).float().unsqueeze(0).unsqueeze(0)

    def _closing(t, ks=1):
        dil = F.max_pool2d(t, ks, 1, ks // 2)
        return -F.max_pool2d(-dil, ks, 1, ks // 2)

    closed = _closing(_closing(fg, 1), 1).squeeze()
    new_px = (closed > 0) & (pred_t == 0)
    p_ice = torch.from_numpy(final_prob[1]).to(device)
    p_deb = torch.from_numpy(final_prob[2]).to(device)
    vf = new_px & (torch.maximum(p_ice, p_deb) > C.MORPH_CONF_THRESH)
    fv = torch.where(p_ice > p_deb, torch.tensor(1, device=device, dtype=torch.uint8), torch.tensor(2, device=device, dtype=torch.uint8))
    pred = torch.where(vf, fv, pred_t).cpu().numpy()
    del pred_t, fg, closed, new_px, vf, fv, p_ice, p_deb

    # S2 连通域逻辑过滤
    say("S2 连通域逻辑过滤")
    pred = remove_isolated(pred, device, final_prob=final_prob, rgi_buffer=buf,
                           preserve_edge=preserve_edge)

    # S3 表碛坡度/高程过滤 + 二次连通域
    say("S3 表碛坡度/高程过滤 + 二次连通域")
    pred = filter_debris_by_slope_elevation(pred, slope, dem)
    pred = remove_isolated(pred, device, final_prob=final_prob, rgi_buffer=buf,
                           preserve_edge=preserve_edge)

    # S4 间隙填补
    say("S4 间隙填补")
    pred = fill_gaps(pred, slope, device)

    # S5/S6 RGI 软约束 + 后清理（可选）
    if buf is not None:
        say("S5 RGI 软约束")
        pred = apply_rgi_constraint(pred, final_prob, buf, device)
        say("S6 软约束后碎片清理")
        pred = remove_isolated(pred, device, final_prob=final_prob, rgi_buffer=buf,
                               preserve_edge=preserve_edge)
    else:
        say("S5/S6 跳过（未提供 RGI shp）")

    # S7 最终全局清理
    say("S7 最终全局清理")
    pred = final_cleanup(pred, device, preserve_edge=preserve_edge)
    return pred, log
