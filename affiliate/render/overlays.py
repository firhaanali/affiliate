from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any, NamedTuple

from PIL import Image

from config.logging_config import get_logger
from config.settings import BASE_DIR
from db.models import Platform
from affiliate.render.cuts import map_interval, total
from affiliate.render.karaoke import build_track
from affiliate.planner.schema import CtaOverlay, HookOverlay, LowerThirdOverlay, format_price
from affiliate.render.text import render_text_png
from affiliate.specs import BrandSpec, PlatformSpec

log = get_logger(__name__)

_TS_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{1,3})"
)


class Cue(NamedTuple):
    start: float
    end: float
    text: str


@dataclass
class _OverlayItem:
    png_path: Path
    x: int
    y: int
    start_t: float
    end_t: float


def _parse_timestamp(h: str, m: str, s: str, ms: str) -> float:
    ms_val = int(ms.ljust(3, "0")[:3])
    return int(h) * 3600 + int(m) * 60 + int(s) + ms_val / 1000.0


def srt_cues(srt: str, segments: list[tuple[float, float]]) -> list[Cue]:
    cues: list[Cue] = []

    normalized_srt = srt.replace("\r\n", "\n").replace("\r", "\n")
    blocks = re.split(r"\n\s*\n", normalized_srt.strip())

    for block in blocks:
        if not block.strip():
            continue
        lines = [line.strip() for line in block.split("\n") if line.strip()]
        ts_idx = -1
        m = None
        for idx, line in enumerate(lines):
            m = _TS_RE.search(line)
            if m:
                ts_idx = idx
                break
        if not m or ts_idx == -1:
            continue

        start_sec = _parse_timestamp(m.group(1), m.group(2), m.group(3), m.group(4))
        end_sec = _parse_timestamp(m.group(5), m.group(6), m.group(7), m.group(8))

        text_lines = lines[ts_idx + 1 :]
        text = " ".join(text_lines).strip()
        if not text:
            continue

        mapped = map_interval(start_sec, end_sec, segments)
        if mapped is None or mapped[1] - mapped[0] < 0.2:
            continue

        cues.append(Cue(start=mapped[0], end=mapped[1], text=text))

    return cues[:40]


def escape_ffmpeg_path(path: Path | str) -> str:
    s = str(path)
    s = s.replace("\\", "\\\\")
    s = s.replace(":", r"\:")
    s = s.replace("'", r"\'")
    return s


def build_overlay_chain(
    *,
    platform: Platform | str,
    segments: list[tuple[float, float]],
    srt: str,
    highlight: list[str],
    hook: HookOverlay | dict[str, Any],
    lower_third: LowerThirdOverlay | dict[str, Any],
    cta: CtaOverlay | dict[str, Any],
    product_name: str,
    price: float | int | None,
    spec: PlatformSpec,
    brand: BrandSpec,
    workdir: Path,
    with_logo: bool = True,
    words: list[dict[str, Any]] | None = None,
) -> str:
    workdir = Path(workdir)
    workdir.mkdir(parents=True, exist_ok=True)

    p_enum = Platform(platform) if isinstance(platform, str) else platform
    p_name = p_enum.value
    clip_len = total(segments)

    font_path = Path(brand.font)
    if not font_path.is_absolute():
        font_path = BASE_DIR / font_path

    items: list[_OverlayItem] = []

    track = None
    if words and brand.subtitle.karaoke:
        track = build_track(
            words, segments, prefix=p_name, workdir=workdir, font_path=font_path,
            font_size=brand.subtitle.font_size, width=spec.width, max_width=spec.width - 160, clip_len=clip_len,
        )
    cues = [] if track else srt_cues(srt, segments)
    for i, cue in enumerate(cues):
        sub_path = workdir / f"{p_name}_sub_{i}.png"
        render_text_png(
            cue.text,
            font_path=font_path,
            font_size=brand.subtitle.font_size,
            max_width=spec.width - 160,
            max_lines=brand.subtitle.max_lines,
            out=sub_path,
            highlight=highlight,
        )
        with Image.open(sub_path) as im:
            w, h = im.size
        assert w <= spec.width, f"Subtitle {sub_path} width {w} > spec {spec.width}"
        x = (spec.width - w) // 2
        y = spec.height - brand.subtitle.safe_bottom_px - h
        y = max(0, min(y, spec.height - h))
        items.append(_OverlayItem(sub_path, x, y, cue.start, cue.end))

    lt_text = product_name if price is None else f"{product_name}  {format_price(price)}"
    lt_path = workdir / f"{p_name}_lower_third.png"
    render_text_png(
        lt_text,
        font_path=font_path,
        font_size=brand.subtitle.font_size,
        max_width=spec.width - 160,
        max_lines=1,
        out=lt_path,
    )
    with Image.open(lt_path) as im:
        w, h = im.size
    assert (
        w <= spec.width
    ), f"Lower third {lt_path} width {w} > spec {spec.width}"
    x = (spec.width - w) // 2
    y = int(round(spec.height * 0.62))
    y = max(0, min(y, spec.height - h))

    lt_start = getattr(
        lower_third,
        "start",
        lower_third.get("start") if isinstance(lower_third, dict) else 0.0,
    )
    lt_end = getattr(
        lower_third,
        "end",
        lower_third.get("end") if isinstance(lower_third, dict) else 0.0,
    )
    lt_s = max(0.0, float(lt_start))
    lt_e = min(clip_len, float(lt_end))
    if lt_e > lt_s:
        items.append(_OverlayItem(lt_path, x, y, lt_s, lt_e))

    hook_text = getattr(
        hook, "text", hook.get("text") if isinstance(hook, dict) else ""
    )
    hook_start = getattr(
        hook, "start", hook.get("start") if isinstance(hook, dict) else 0.0,
    )
    hook_end = getattr(
        hook, "end", hook.get("end") if isinstance(hook, dict) else 0.0
    )

    hk_path = workdir / f"{p_name}_hook.png"
    render_text_png(
        hook_text,
        font_path=font_path,
        font_size=int(round(brand.subtitle.font_size * 1.3)),
        max_width=spec.width - 160,
        max_lines=brand.subtitle.max_lines,
        out=hk_path,
    )
    with Image.open(hk_path) as im:
        w, h = im.size
    assert w <= spec.width, f"Hook {hk_path} width {w} > spec {spec.width}"
    x = (spec.width - w) // 2
    y = int(round(spec.height * 0.18))
    y = max(0, min(y, spec.height - h))

    hk_s = max(0.0, float(hook_start))
    hk_e = min(clip_len, float(hook_end))
    if hk_e > hk_s:
        items.append(_OverlayItem(hk_path, x, y, hk_s, hk_e))

    cta_text = brand.cta_text[p_enum]
    cta_path = workdir / f"{p_name}_cta.png"
    render_text_png(
        cta_text,
        font_path=font_path,
        font_size=brand.subtitle.font_size,
        max_width=spec.width - 160,
        max_lines=brand.subtitle.max_lines,
        out=cta_path,
    )
    with Image.open(cta_path) as im:
        w, h = im.size
    assert w <= spec.width, f"CTA {cta_path} width {w} > spec {spec.width}"
    x = (spec.width - w) // 2
    y = int(round(spec.height * 0.70))
    y = max(0, min(y, spec.height - h))

    cta_start = getattr(
        cta,
        "start",
        cta.get("start") if isinstance(cta, dict) else -brand.cta_window_s,
    )
    cta_s = max(0.0, clip_len + float(cta_start))
    cta_e = clip_len
    if cta_e > cta_s:
        items.append(_OverlayItem(cta_path, x, y, cta_s, cta_e))

    logo_path = Path(brand.logo)
    if not logo_path.is_absolute():
        logo_path = BASE_DIR / logo_path

    if not with_logo:
        pass
    elif not logo_path.is_file():
        log.warning("Logo file %s does not exist, skipping logo overlay", logo_path)
    else:
        logo_out = workdir / f"{p_name}_logo.png"
        with Image.open(logo_path) as logo_im:
            orig_w, orig_h = logo_im.size
            target_w = 160
            target_h = max(1, int(round(orig_h * (target_w / orig_w))))
            resampling = getattr(Image, "Resampling", Image).LANCZOS
            resized = logo_im.resize((target_w, target_h), resampling)
            resized.save(logo_out, format="PNG")
            w, h = resized.size

        assert w <= spec.width, f"Logo {logo_out} width {w} > spec {spec.width}"
        x = spec.width - 48 - w
        y = 48
        items.append(_OverlayItem(logo_out, x, y, 0.0, clip_len))

    if not items and not track:
        return "[vbase]null[v]"

    chain_parts: list[str] = []
    prev_v = "vbase"
    if track:
        listing, height = track
        out_v = "v" if not items else "vk"
        y = max(0, spec.height - brand.subtitle.safe_bottom_px - height)
        chain_parts.append(
            f"movie='{escape_ffmpeg_path(listing)}':f=concat,format=rgba[tk];"
            f"[vbase][tk]overlay=x=0:y={y}:eof_action=pass[{out_v}]"
        )
        prev_v = out_v
    for idx, item in enumerate(items):
        next_v = "v" if idx == len(items) - 1 else f"ov{idx}"
        esc_path = escape_ffmpeg_path(item.png_path)
        tag = f"t{idx}"
        movie_filter = f"movie='{esc_path}',format=rgba[{tag}]"
        overlay_filter = (
            f"[{prev_v}][{tag}]overlay=x={item.x}:y={item.y}:"
            f"enable='between(t,{item.start_t:.3f},{item.end_t:.3f})'[{next_v}]"
        )
        chain_parts.append(f"{movie_filter};{overlay_filter}")
        prev_v = next_v

    return ";".join(chain_parts)
