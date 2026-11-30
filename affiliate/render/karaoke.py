from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from affiliate.render.cuts import is_filler, map_interval
from affiliate.render.text import load_font, strip_unrenderable

MAX_WORDS = 4
GROUP_GAP_S = 0.6
HOLD_S = 0.3
STROKE = 4
WHITE = (255, 255, 255, 255)
YELLOW = (255, 214, 0, 255)
BLACK = (0, 0, 0, 255)

Word = tuple[str, float, float]


def word_groups(words: list[dict[str, Any]], segments: list[tuple[float, float]]) -> list[list[Word]]:
    mapped: list[Word] = []
    for w in words:
        text = strip_unrenderable(str(w.get("word", ""))).strip()
        if not text or is_filler(text):
            continue
        span = map_interval(float(w["start"]), float(w["end"]), segments)
        if span is not None:
            mapped.append((text, span[0], span[1]))
    groups: list[list[Word]] = []
    current: list[Word] = []
    for item in mapped:
        if current and (len(current) >= MAX_WORDS or item[1] - current[-1][2] > GROUP_GAP_S):
            groups.append(current)
            current = []
        current.append(item)
    if current:
        groups.append(current)
    return groups


def _frame(words: list[str], active: int, *, font_path: Path, font_size: int, width: int, height: int,
           max_width: int, out: Path) -> None:
    probe = ImageDraw.Draw(Image.new("RGBA", (1, 1)))
    size = font_size
    font = load_font(font_path, size)
    while size > font_size * 0.6:
        bbox = probe.textbbox((0, 0), " ".join(words), font=font, stroke_width=STROKE)
        if bbox[2] - bbox[0] <= max_width:
            break
        size -= 2
        font = load_font(font_path, size)
    canvas = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    draw = ImageDraw.Draw(canvas)
    line_box = draw.textbbox((0, 0), " ".join(words), font=font, stroke_width=STROKE)
    x = (width - (line_box[2] - line_box[0])) / 2 - line_box[0]
    y = (height - (line_box[3] - line_box[1])) / 2 - line_box[1]
    space = draw.textlength(" ", font=font)
    for i, word in enumerate(words):
        draw.text((x, y), word, font=font, fill=YELLOW if i == active else WHITE,
                  stroke_width=STROKE, stroke_fill=BLACK)
        x += draw.textlength(word, font=font) + space
    canvas.save(out, format="PNG")


def build_track(
    words: list[dict[str, Any]], segments: list[tuple[float, float]], *, prefix: str, workdir: Path,
    font_path: Path, font_size: int, width: int, max_width: int, clip_len: float,
) -> tuple[Path, int] | None:
    groups = word_groups(words, segments)
    if not groups:
        return None
    height = int(font_size * 1.9) + STROKE * 2
    blank = workdir / f"{prefix}_sub_blank.png"
    Image.new("RGBA", (width, height), (0, 0, 0, 0)).save(blank, format="PNG")

    entries: list[tuple[str, float]] = []
    cursor = 0.0
    index = 0
    for g, group in enumerate(groups):
        next_start = groups[g + 1][0][1] if g + 1 < len(groups) else clip_len
        group_end = min(group[-1][2] + HOLD_S, next_start, clip_len)
        if group[0][1] > cursor:
            entries.append((blank.name, group[0][1] - cursor))
            cursor = group[0][1]
        texts = [w[0] for w in group]
        for k in range(len(group)):
            end = group[k + 1][1] if k + 1 < len(group) else group_end
            if end <= cursor:
                continue
            png = workdir / f"{prefix}_sub_{index}.png"
            _frame(texts, k, font_path=font_path, font_size=font_size, width=width, height=height,
                   max_width=max_width, out=png)
            entries.append((png.name, end - cursor))
            cursor = end
            index += 1
    if index == 0:
        return None
    entries.append((blank.name, max(clip_len - cursor, 0.04)))

    listing = workdir / f"{prefix}_karaoke.ffconcat"
    lines = ["ffconcat version 1.0"]
    for name, duration in entries:
        lines += [f"file '{name}'", f"duration {duration:.3f}"]
    lines.append(f"file '{entries[-1][0]}'")
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return listing, height
