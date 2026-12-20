"""Rasterise a cvpr-figure SVG with headless Edge and fit it onto the exact
canvas the Word document expects (no SVG->PNG converter is installed).

usage: python svg2png.py in.svg out.png [target_width_px] [target_height_px]
"""
from __future__ import annotations

import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from PIL import Image

EDGE = Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe")


def svg_size(svg: str) -> tuple[float, float]:
    head = svg[:2000]
    w = re.search(r"<svg[^>]*\swidth=['\"]([0-9.]+)(?:pt|px)?['\"]", head)
    h = re.search(r"<svg[^>]*\sheight=['\"]([0-9.]+)(?:pt|px)?['\"]", head)
    if not w or not h:
        raise SystemExit("cannot read svg size")
    return float(w.group(1)), float(h.group(1))


def main() -> None:
    src = Path(sys.argv[1]).resolve()
    dst = Path(sys.argv[2]).resolve()
    width = int(sys.argv[3]) if len(sys.argv) > 3 else 2520
    want_h = int(sys.argv[4]) if len(sys.argv) > 4 else None

    sw, sh = svg_size(src.read_text(encoding="utf-8"))
    height = round(width * sh / sw)

    tmp = Path(tempfile.mkdtemp(prefix="svgshot_"))
    try:
        html = tmp / "page.html"
        html.write_text(
            "<!doctype html><html><head><meta charset='utf-8'><style>"
            "html,body{margin:0;padding:0;background:#fff;}"
            "img{display:block;width:%dpx;height:%dpx;}"
            "</style></head><body><img src='%s'></body></html>"
            % (width, height, src.as_uri()),
            encoding="utf-8",
        )
        shot = tmp / "shot.png"
        prof = tmp / "edge-profile"
        cmd = [
            str(EDGE),
            "--headless=new",
            "--disable-gpu",
            "--hide-scrollbars",
            "--no-first-run",
            "--force-device-scale-factor=1",
            f"--window-size={width},{height}",
            f"--user-data-dir={prof}",
            "--virtual-time-budget=4000",
            f"--screenshot={shot}",
            html.as_uri(),
        ]
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        deadline = time.time() + 15
        while not shot.exists() and time.time() < deadline:
            time.sleep(0.3)
        if not shot.exists():
            raise SystemExit(f"no screenshot: {r.stderr[-2000:]}")
        img = Image.open(shot).convert("RGB")
        if want_h and img.height != want_h:
            if img.height < want_h:
                canvas = Image.new("RGB", (img.width, want_h), "white")
                canvas.paste(img, (0, (want_h - img.height) // 2))
                img = canvas
            else:
                nh = want_h
                nw = round(img.width * nh / img.height)
                img = img.resize((nw, nh), Image.LANCZOS)
                canvas = Image.new("RGB", (img.width, nh), "white")
                canvas.paste(img, (0, 0))
                img = canvas
        dst.parent.mkdir(parents=True, exist_ok=True)
        img.save(dst, "PNG", optimize=True)
        print(f"{dst.name}: {img.width}x{img.height} (svg {sw:.1f}x{sh:.1f})")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    main()
