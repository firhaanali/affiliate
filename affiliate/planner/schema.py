from __future__ import annotations

import re
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from db.models import Platform
from affiliate.engine import PermanentError
from affiliate.render.cuts import subtract, total
from affiliate.specs import BrandSpec, PlatformSpec


class InvalidPlan(PermanentError):
    pass


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


Trim = Annotated[list[float], Field(min_length=2, max_length=2)]
Hashtags = list[Annotated[str, Field(pattern=r"^#\w+$")]]
MAX_CUTS = 20


class _Clip(_Strict):
    trim: Trim
    cuts: list[Trim] = Field(default_factory=list, max_length=MAX_CUTS)


class YouTubePlan(_Clip):
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=4900)
    hashtags: Hashtags
    sound_hint: str = Field(default="", max_length=120)


class InstagramPlan(_Clip):
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: Hashtags
    sound_hint: str = Field(default="", max_length=120)


class ShopeePlan(_Clip):
    caption: str = Field(min_length=1, max_length=1000)
    hashtags: Hashtags = []
    sound_hint: str = Field(default="", max_length=120)


class TikTokPlan(_Clip):
    caption: str = Field(min_length=1, max_length=2200)
    hashtags: Hashtags
    sound_hint: str = Field(default="", max_length=120)


class Platforms(_Strict):
    youtube: YouTubePlan | None = None
    instagram: InstagramPlan | None = None
    shopee: ShopeePlan | None = None
    tiktok: TikTokPlan | None = None


class Subtitles(_Strict):
    style: Literal["brand-default"]
    highlight: list[str] = Field(default_factory=list, max_length=8)


class HookOverlay(_Strict):
    type: Literal["hook"]
    text: str = Field(min_length=1, max_length=80)
    start: float
    end: float


class LowerThirdOverlay(_Strict):
    type: Literal["lower_third"]
    start: float
    end: float


class CtaOverlay(_Strict):
    type: Literal["cta"]
    start: float


Overlay = Annotated[
    HookOverlay | LowerThirdOverlay | CtaOverlay, Field(discriminator="type")
]


class Audio(_Strict):
    bgm_mood: str = Field(min_length=1, max_length=40)
    duck_under_speech: bool


class Look(_Strict):
    lut: str
    intensity: float = Field(ge=0.0, le=1.0)


class AiDisclosure(_Strict):
    synthetic_voice: Literal[False]
    generated_visuals: Literal[False]


class EditPlan(_Strict):
    platforms: Platforms
    subtitles: Subtitles
    overlays: list[Overlay]
    audio: Audio
    look: Look
    ai_disclosure: AiDisclosure


_PRICE = re.compile(r"(?i)\brp\.?\s*\d|\d\s*(?:rb|ribu|k)\b|\d{1,3}(?:\.\d{3})+")


def _texts(name: str, p) -> list[tuple[str, str]]:
    fields = ("title", "description", "caption")
    return [(f"{name}.{f}", getattr(p, f)) for f in fields if hasattr(p, f)]


def validate_plan(
    raw: dict,
    *,
    duration_s: float,
    platforms: list[Platform],
    specs: dict[Platform, PlatformSpec],
    brand: BrandSpec,
    moods: list[str] | None = None,
) -> EditPlan:
    try:
        plan = EditPlan.model_validate(raw)
    except ValidationError as e:
        raise InvalidPlan(f"schema: {e}") from e

    problems: list[str] = []
    wanted = {p.value for p in platforms}
    present = {n for n, v in plan.platforms if v is not None}
    if present != wanted:
        problems.append(f"platforms {sorted(present)} != requested {sorted(wanted)}")

    shortest = duration_s
    for name in sorted(present & wanted):
        p = getattr(plan.platforms, name)
        spec = specs[Platform(name)]
        start, end = p.trim
        length = total(subtract((start, end), [tuple(c) for c in p.cuts]))
        bad_cuts = [c for c in p.cuts if not start <= c[0] < c[1] <= end]
        if not 0 <= start < end <= duration_s:
            problems.append(f"{name}.trim {p.trim} outside video 0..{duration_s}")
        elif bad_cuts:
            problems.append(f"{name}.cuts {bad_cuts} must sit inside trim {p.trim} with start < end")
        elif not spec.min_duration_s <= length <= spec.max_duration_s:
            problems.append(
                f"{name} length {length:.1f}s not in {spec.min_duration_s}..{spec.max_duration_s}"
            )
        else:
            shortest = min(shortest, length)
        if not spec.hashtags.min <= len(p.hashtags) <= spec.hashtags.max:
            problems.append(
                f"{name} has {len(p.hashtags)} hashtags, need {spec.hashtags.min}..{spec.hashtags.max}"
            )
        for label, text in _texts(name, p):
            if _PRICE.search(text):
                problems.append(f"{label} mentions a price")

    for o in plan.overlays:
        if o.type == "hook":
            if not (0 <= o.start < o.end <= brand.hook_window_s):
                problems.append(f"hook must sit within 0..{brand.hook_window_s}s")
            if _PRICE.search(o.text):
                problems.append("hook mentions a price")
        elif o.type == "lower_third":
            if not (0 <= o.start < o.end <= shortest):
                problems.append(f"lower_third must sit within 0..{shortest:.1f}s")
        elif not -brand.cta_window_s <= o.start < 0:
            problems.append(f"cta start must be in -{brand.cta_window_s}..0")

    kinds = [o.type for o in plan.overlays]
    for kind in ("hook", "lower_third", "cta"):
        if kinds.count(kind) != 1:
            problems.append(f"need exactly one {kind} overlay, got {kinds.count(kind)}")

    if plan.look.lut != brand.lut.name:
        problems.append(f"look.lut must be {brand.lut.name!r}")
    if plan.look.intensity > brand.lut.max_intensity:
        problems.append(f"look.intensity above brand max {brand.lut.max_intensity}")

    if moods and plan.audio.bgm_mood not in moods:
        problems.append(f"audio.bgm_mood must be one of {moods}")

    if problems:
        raise InvalidPlan("; ".join(problems))
    return plan


def format_count(value: float) -> str:
    return f"{int(value):,}".replace(",", ".")


def format_price(price: float) -> str:
    return "Rp" + format_count(price)
