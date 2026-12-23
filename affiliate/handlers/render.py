from __future__ import annotations

import json
import subprocess
from pathlib import Path

from sqlalchemy import select

from config.logging_config import get_logger
from config.settings import BASE_DIR, settings
from db.models import (
    Asset, AssetType, EditPlan, Platform, Product, Render, Transcript, Video, VideoStatus,
)
from db.session import get_session
from affiliate.engine import PermanentError, register_step
from affiliate.planner.schema import EditPlan as Plan
from affiliate.render.graph import render as render_graph
from affiliate.publish.packs import manual_platforms
from affiliate.render.cover import cover_path, make_cover
from affiliate.render.cuts import clip_segments
from affiliate.render.overlays import build_overlay_chain
from affiliate.specs import load_brand, load_platforms


log = get_logger(__name__)


def _resolve(path: str) -> Path:
    p = Path(path)
    return p if p.is_absolute() else BASE_DIR / p


def probe_duration(path: Path) -> float:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "json", str(path)],
        check=True, capture_output=True, text=True,
    ).stdout
    return float(json.loads(out)["format"]["duration"])


def _asset_path(session, kind: AssetType, tag: str) -> Path | None:
    for asset in session.scalars(select(Asset).where(Asset.type == kind)):
        if tag in (asset.tags or []):
            return _resolve(asset.path)
    return None


@register_step("render", requires=VideoStatus.planned, produces=VideoStatus.rendered)
def render(video_id: int) -> VideoStatus | None:
    specs, brand = load_platforms(), load_brand()
    with get_session() as session:
        row = session.scalars(
            select(EditPlan).where(EditPlan.video_id == video_id).order_by(EditPlan.version.desc())
        ).first()
        video = session.get(Video, video_id)
        transcript = session.get(Transcript, video_id)
        product = session.get(Product, video.sku) if video and video.sku else None
        if row is None or video is None or transcript is None or product is None:
            raise PermanentError(f"video {video_id} is missing plan, transcript or product")
        plan = Plan.model_validate(row.plan_json)
        version = row.version
        file_name, srt = video.file_name, transcript.srt
        has_narration, words_json = video.has_narration and not video.pre_edited, transcript.words_json
        pre_edited, keep_audio = video.pre_edited, not video.mute_audio
        product_name, price = product.name, None if product.price is None else float(product.price)
        lut = _asset_path(session, AssetType.lut, brand.lut.name)
        bgm = _asset_path(session, AssetType.music, plan.audio.bgm_mood)
        done = set(session.scalars(
            select(Render.platform).where(Render.video_id == video_id, Render.plan_version == version)
        ))

    if lut is None or not lut.is_file():
        raise FileNotFoundError(f"LUT asset {brand.lut.name!r} is not registered or missing on disk")
    if not has_narration:
        srt, bgm = "", None
    elif bgm is None or not bgm.is_file():
        log.warning("No music asset for mood %r; rendering without BGM", plan.audio.bgm_mood)
        bgm = None

    src = Path(settings.media_dir) / "incoming" / f"{video_id}{Path(file_name).suffix}"
    if not src.is_file():
        raise FileNotFoundError(f"Source file for video {video_id} not found at {src}")

    overlays = {o.type: o for o in plan.overlays}
    for name, p in plan.platforms:
        if p is None or Platform(name) in done:
            continue
        platform, spec = Platform(name), specs[Platform(name)]
        segments = clip_segments(
            p.model_dump(), words_json=words_json, has_narration=has_narration,
            max_s=spec.max_duration_s, min_s=spec.min_duration_s,
        )
        out = Path(settings.media_dir) / "renders" / str(video_id) / f"v{version}" / f"{name}.mp4"
        chain = None if pre_edited else build_overlay_chain(
            platform=platform, segments=segments, srt=srt, highlight=plan.subtitles.highlight,
            hook=overlays["hook"], lower_third=overlays["lower_third"], cta=overlays["cta"],
            product_name=product_name, price=price, spec=spec, brand=brand,
            workdir=Path(settings.media_dir) / "work" / str(video_id) / name,
            with_logo=has_narration,
            words=words_json.get("words") if has_narration else None,
        )
        render_graph(
            src=src, out=out, segments=segments, spec=spec, look=plan.look, audio=plan.audio,
            brand=brand, lut=lut, bgm=None if platform in manual_platforms() else bgm, overlays=chain,
            grade=not pre_edited, keep_audio=keep_audio,
        )
        make_cover(
            src=src, segments=segments, spec=spec, brand=brand, hook_text="" if pre_edited else overlays["hook"].text,
            font_path=_resolve(brand.font), out=cover_path(out),
        )
        with get_session() as session:
            session.add(Render(
                video_id=video_id, platform=platform, plan_version=version,
                file_path=str(out), duration_s=probe_duration(out),
            ))
    return None
