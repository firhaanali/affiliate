from __future__ import annotations

import re
from typing import Any

Segment = tuple[float, float]

PAUSE_MAX_S = 0.45
DEMO_SILENCE_S = 3.0
KEEP_PAUSE_S = 0.3
MIN_SEGMENT_S = 0.25
FILLERS = {"e", "ee", "eee", "eh", "em", "emm", "hmm", "hm", "mm", "eum", "uh", "um", "umm", "ehm"}
_WORD = re.compile(r"[^\w]+")


def is_filler(word: str) -> bool:
    return _WORD.sub("", word).lower() in FILLERS


def subtract(window: Segment, removals: list[Segment]) -> list[Segment]:
    keep = [window]
    for r_start, r_end in sorted(removals):
        nxt = []
        for k_start, k_end in keep:
            if r_end <= k_start or r_start >= k_end:
                nxt.append((k_start, k_end))
                continue
            if r_start > k_start:
                nxt.append((k_start, r_start))
            if r_end < k_end:
                nxt.append((r_end, k_end))
        keep = nxt
    return [(round(s, 3), round(e, 3)) for s, e in keep if e - s >= MIN_SEGMENT_S]


def total(segments: list[Segment]) -> float:
    return sum(e - s for s, e in segments)


def pause_removals(words: list[dict[str, Any]], window: Segment) -> list[Segment]:
    spoken = [
        w for w in words
        if not is_filler(str(w.get("word", "")))
        and window[0] <= float(w["start"]) and float(w["end"]) <= window[1]
    ]
    removals = []
    for prev, nxt in zip(spoken, spoken[1:]):
        gap_start, gap_end = float(prev["end"]), float(nxt["start"])
        if PAUSE_MAX_S < gap_end - gap_start <= DEMO_SILENCE_S:
            removals.append((gap_start + KEEP_PAUSE_S / 2, gap_end - KEEP_PAUSE_S / 2))
    return removals


def clip_segments(
    platform_plan: dict[str, Any], *, words_json: dict[str, Any], has_narration: bool, max_s: float, min_s: float
) -> list[Segment]:
    if not has_narration:
        return [(0.0, round(min(float(words_json["duration_s"]), max_s), 3))]
    window = (float(platform_plan["trim"][0]), float(platform_plan["trim"][1]))
    planned = subtract(window, [tuple(c) for c in platform_plan.get("cuts") or []])
    tightened = subtract(window, [*(tuple(c) for c in platform_plan.get("cuts") or []),
                                  *pause_removals(words_json.get("words") or [], window)])
    return tightened if total(tightened) >= min_s else planned


def to_output(t: float, segments: list[Segment]) -> float:
    offset = 0.0
    for s, e in segments:
        if t < s:
            return offset
        if t <= e:
            return offset + t - s
        offset += e - s
    return offset


def to_source(t: float, segments: list[Segment]) -> float:
    for s, e in segments:
        if t <= e - s:
            return s + t
        t -= e - s
    return segments[-1][1]


def map_interval(start: float, end: float, segments: list[Segment]) -> Segment | None:
    out_start, out_end = to_output(start, segments), to_output(end, segments)
    return (round(out_start, 3), round(out_end, 3)) if out_end > out_start else None
