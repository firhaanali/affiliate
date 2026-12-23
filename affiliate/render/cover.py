from __future__ import annotations

from pathlib import Path
import subprocess

from PIL import Image, ImageFilter, ImageStat

from affiliate.render.cuts import Segment, to_source, total
from affiliate.render.graph import crop_filter
from affiliate.render.text import render_text_png
from affiliate.specs import BrandSpec, PlatformSpec

CANDIDATES = 6


def cover_path(render_path: Path) -> Path:
    return Path(render_path).with_name(f"{Path(render_path).stem}_cover.jpg")


def _sharpness(path: Path) -> float:
    with Image.open(path) as im:
        return ImageStat.Stat(im.convert("L").filter(ImageFilter.FIND_EDGES)).var[0]


def make_cover(
    *, src: Path, segments: list[Segment], spec: PlatformSpec, brand: BrandSpec, hook_text: str,
    font_path: Path, out: Path,
) -> Path:
    out.parent.mkdir(parents=True, exist_ok=True)
    length = total(segments)
    frames = []
    for i in range(CANDIDATES):
        t = to_source(length * (0.1 + 0.5 * i / (CANDIDATES - 1)), segments)
        frame = out.with_name(f"{out.stem}_cand{i}.png")
        subprocess.run(
            ["ffmpeg", "-y", "-loglevel", "error", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "1",
             "-vf", crop_filter(spec), str(frame)],
            check=True, capture_output=True, text=True,
        )
        if frame.is_file():
            frames.append(frame)
    if not frames:
        raise RuntimeError(f"no frame could be extracted from {src}")
    best = max(frames, key=_sharpness)
    if not hook_text:
        with Image.open(best) as base:
            base.convert("RGB").save(out, format="JPEG", quality=90)
        for path in frames:
            path.unlink(missing_ok=True)
        return out

    text_png = out.with_name(f"{out.stem}_hook.png")
    render_text_png(
        hook_text, font_path=font_path, font_size=int(round(brand.subtitle.font_size * 1.5)),
        max_width=spec.width - 160, max_lines=3, out=text_png,
    )
    with Image.open(best) as base, Image.open(text_png) as text:
        cover = base.convert("RGBA")
        x = (spec.width - text.width) // 2
        y = int(round(spec.height * 0.15))
        cover.paste(text, (x, max(0, min(y, spec.height - text.height))), text.convert("RGBA"))
        cover.convert("RGB").save(out, format="JPEG", quality=90)
    for path in [*frames, text_png]:
        path.unlink(missing_ok=True)
    return out
