# -*- coding: utf-8 -*-
"""生成手机端项目展示页所需的压缩图片、视频封面和二维码。"""
from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import cv2
from PIL import Image, ImageDraw, ImageFont


ROOT = Path(__file__).resolve().parents[1]
IMAGES = ROOT / "docs" / "images"
OUT = ROOT / "docs" / "assets" / "showcase"
PUBLIC_URL = "https://gitee.com/wqi876/glacier-ai-studio"


def save_webp(source: Path, target: Path, width: int, quality: int = 84) -> None:
    image = Image.open(source).convert("RGB")
    if image.width > width:
        height = round(image.height * width / image.width)
        image = image.resize((width, height), Image.Resampling.LANCZOS)
    image.save(target, "WEBP", quality=quality, method=6)


def crop_square(source: Image.Image, box: tuple[int, int, int, int],
                target: Path, size: int = 900) -> None:
    image = source.crop(box).convert("RGB")
    image = image.resize((size, size), Image.Resampling.LANCZOS)
    image.save(target, "WEBP", quality=88, method=6)


def run_ffmpeg(args: list[str]) -> None:
    ffmpeg = shutil.which("ffmpeg")
    if not ffmpeg:
        raise RuntimeError("找不到 ffmpeg")
    subprocess.run([ffmpeg, "-y", "-hide_banner", "-loglevel", "error", *args],
                   check=True)


def font(size: int) -> ImageFont.FreeTypeFont:
    path = Path(r"C:\Windows\Fonts\NotoSansSC-VF.ttf")
    if path.exists():
        return ImageFont.truetype(str(path), size)
    return ImageFont.load_default()


def make_qr(url: str, png_path: Path, svg_path: Path, card_path: Path) -> None:
    params = cv2.QRCodeEncoder_Params()
    params.correction_level = cv2.QRCodeEncoder_CORRECT_LEVEL_H
    matrix = cv2.QRCodeEncoder_create(params).encode(url)

    # 打印版二维码：白底、深蓝码点、四模块静区。
    quiet = 4
    scale = 16
    size = (matrix.shape[0] + quiet * 2) * scale
    image = Image.new("RGB", (size, size), "#ffffff")
    draw = ImageDraw.Draw(image)
    for y, row in enumerate(matrix):
        for x, value in enumerate(row):
            if value < 128:
                x0 = (x + quiet) * scale
                y0 = (y + quiet) * scale
                draw.rectangle((x0, y0, x0 + scale - 1, y0 + scale - 1),
                               fill="#0b3752")
    image.save(png_path, "PNG", optimize=True)

    # SVG 更适合简历排版和打印，不会因缩放发虚。
    modules = matrix.shape[0] + quiet * 2
    cells = []
    for y in range(quiet, quiet + matrix.shape[0]):
        for x in range(quiet, quiet + matrix.shape[0]):
            if matrix[y - quiet, x - quiet] < 128:
                cells.append(f'<rect x="{x}" y="{y}" width="1" height="1"/>')
    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" '
        f'viewBox="0 0 {modules} {modules}" shape-rendering="crispEdges">'
        '<rect width="100%" height="100%" fill="#fff"/>'
        f'<g fill="#0b3752">{"".join(cells)}</g></svg>'
    )
    svg_path.write_text(svg, encoding="utf-8")

    # 简历可直接使用的二维码卡片，二维码本体仍保留标准静区。
    card = Image.new("RGB", (1200, 1420), "#ffffff")
    draw = ImageDraw.Draw(card)
    mark_x, mark_y = 92, 76
    draw.rounded_rectangle(
        (mark_x, mark_y, mark_x + 60, mark_y + 60), radius=12,
        fill="#0b3752")
    draw.line((mark_x + 30, mark_y + 14, mark_x + 30, mark_y + 46),
              fill="#5bc9e8", width=4)
    draw.line((mark_x + 14, mark_y + 30, mark_x + 46, mark_y + 30),
              fill="#f2a15c", width=4)
    draw.text((172, 90), "Glacier AI Studio", font=font(38), fill="#0b3752")
    draw.text((94, 178), "遥感影像 · 冰川表碛智能解译",
              font=font(25), fill="#52687d")

    qr_size = 840
    usable = qr_size - quiet * scale * 2
    qr_image = image.crop((
        quiet * scale, quiet * scale,
        size - quiet * scale, size - quiet * scale,
    )).resize((usable, usable), Image.Resampling.NEAREST)
    qr_x = (1200 - qr_size) // 2
    qr_y = 258
    draw.rectangle(
        (qr_x - 18, qr_y - 18, qr_x + qr_size + 18, qr_y + qr_size + 18),
        outline="#dce8ef", width=2)
    card.paste(qr_image, (qr_x + quiet * scale, qr_y + quiet * scale))
    draw.text((600, 1140), "扫码查看项目演示",
              font=font(38), fill="#0b3752", anchor="mm")
    draw.text((600, 1212), "wq876.github.io/Glacier-AI-Studio/",
              font=font(21), fill="#687d90", anchor="mm")
    draw.text((600, 1332), "Desktop Remote Sensing Workbench",
              font=font(18), fill="#8295a5", anchor="mm")
    card.save(card_path, "PNG", optimize=True)


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    save_webp(IMAGES / "workbench.png", OUT / "workbench.webp", 1200)
    save_webp(IMAGES / "analysis.png", OUT / "analysis.webp", 1200)
    save_webp(IMAGES / "check.png", OUT / "check.webp", 1100)
    save_webp(IMAGES / "change.png", OUT / "change.webp", 1100)

    # 方案 A 抽查图的 TS-01 原图与预测图，用于首屏拖动对比。
    contact = Image.open(IMAGES / "plan_a_contact_sheet.png").convert("RGB")
    crop_square(contact, (3, 35, 217, 249), OUT / "input.webp")
    crop_square(contact, (241, 35, 455, 249), OUT / "prediction.webp")

    # 手机端演示使用较短边控制体积，仍保留完整桌面界面。
    run_ffmpeg([
        "-i", str(IMAGES / "demo.mp4"),
        "-vf", "scale=960:-2:flags=lanczos",
        "-c:v", "libx264", "-preset", "slow", "-crf", "25",
        "-pix_fmt", "yuv420p", "-an", "-movflags", "+faststart",
        str(OUT / "demo-mobile.mp4"),
    ])
    run_ffmpeg([
        "-i", str(OUT / "demo-mobile.mp4"),
        "-vf", (
            "fps=6,scale=600:-1:flags=lanczos,split[s0][s1];"
            "[s0]palettegen=max_colors=96:stats_mode=diff[p];"
            "[s1][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle"
        ),
        "-loop", "0",
        str(OUT / "demo-loop.gif"),
    ])
    poster_png = OUT / "_poster.png"
    run_ffmpeg([
        "-ss", "6.2", "-i", str(IMAGES / "demo.mp4"),
        "-frames:v", "1", "-vf", "scale=960:-2:flags=lanczos",
        str(poster_png),
    ])
    Image.open(poster_png).convert("RGB").save(
        OUT / "demo-poster.webp", "WEBP", quality=82, method=6)
    poster_png.unlink(missing_ok=True)

    make_qr(
        PUBLIC_URL,
        OUT / "showcase-qr.png",
        OUT / "showcase-qr.svg",
        OUT / "showcase-qr-resume.png",
    )
    print(f"showcase assets: {OUT}")
    for path in sorted(OUT.iterdir()):
        print(f"  {path.name:24s} {path.stat().st_size / 1024:8.1f} KB")


if __name__ == "__main__":
    main()
