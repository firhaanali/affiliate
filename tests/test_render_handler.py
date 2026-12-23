import copy
import shutil
import subprocess

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from config.settings import settings
from db.models import (
    Asset, AssetType, Base, EditPlan, Product, Render, SourceType, Transcript, Video, VideoStatus,
)
from db.session import get_session
from affiliate.handlers import render as render_module
from affiliate.specs import load_brand
from tests.test_overlays import find_system_font
from tests.test_planner import VALID

pytestmark = pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")

PLAN = copy.deepcopy(VALID)
PLAN["platforms"]["youtube"]["trim"] = [0.0, 5.0]
PLAN["platforms"]["instagram"]["trim"] = [0.0, 16.0]

SRT = "1\n00:00:00,000 --> 00:00:02,000\nhalo semua\n"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    brand = load_brand().model_copy(update={"font": str(find_system_font()), "logo": "nope.png"})
    monkeypatch.setattr(render_module, "load_brand", lambda: brand)

    incoming = tmp_path / "media" / "incoming"
    incoming.mkdir(parents=True)
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=960x540:rate=30:duration=20",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=20", "-shortest", str(incoming / "1.mp4")],
        check=True,
    )
    lut = tmp_path / "id.cube"
    lut.write_text("LUT_3D_SIZE 2\n" + "\n".join(
        f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1)) + "\n")

    with get_session() as s:
        s.add(Product(sku="DEMO-001", name="Demo Gamis", price=189000))
        s.add(Video(drive_file_id="d1", checksum="c1", source_type=SourceType.final,
                    sku="DEMO-001", file_name="DEMO-001.mp4", status=VideoStatus.planned))
        s.flush()
        s.add(Transcript(video_id=1, language="id", srt=SRT, words_json={"duration_s": 20.0, "words": []}))
        s.add(EditPlan(video_id=1, version=1, plan_json=PLAN, llm_provider="x", llm_model="y"))
        s.add(Asset(type=AssetType.lut, tags=[brand.lut.name], path=str(lut)))


@pytest.mark.slow
def test_render_creates_row_per_platform_and_is_idempotent(env):
    assert render_module.render(1) is None
    with get_session() as s:
        rows = s.scalars(select(Render)).all()
        assert {r.platform.value for r in rows} == {"youtube", "instagram"}
        by = {r.platform.value: r for r in rows}
        assert by["youtube"].duration_s == pytest.approx(5.0, abs=0.3)
        assert by["instagram"].duration_s == pytest.approx(16.0, abs=0.3)
    render_module.render(1)
    with get_session() as s:
        assert len(s.scalars(select(Render)).all()) == 2


def test_missing_lut_asset_raises(env):
    with get_session() as s:
        for a in s.scalars(select(Asset)):
            s.delete(a)
    with pytest.raises(FileNotFoundError):
        render_module.render(1)


@pytest.mark.slow
def test_music_only_video_skips_subtitles_bgm_and_trim(env, monkeypatch):
    with get_session() as s:
        s.get(Video, 1).has_narration = False
    seen = {}
    real_chain, real_graph = render_module.build_overlay_chain, render_module.render_graph

    def spy_chain(**kw):
        seen["srt"], seen["with_logo"] = kw["srt"], kw["with_logo"]
        return real_chain(**kw)

    def spy_graph(**kw):
        seen["segments"], seen["bgm"] = kw["segments"], kw["bgm"]
        return real_graph(**kw)

    monkeypatch.setattr(render_module, "build_overlay_chain", spy_chain)
    monkeypatch.setattr(render_module, "render_graph", spy_graph)
    render_module.render(1)
    assert seen == {"srt": "", "with_logo": False, "segments": [(0.0, 20.0)], "bgm": None}


def test_edited_video_keeps_its_own_look_and_can_drop_sound(env, monkeypatch):
    with get_session() as s:
        video = s.get(Video, 1)
        video.pre_edited, video.mute_audio = True, True
    seen = {}
    real_graph = render_module.render_graph

    def spy_graph(**kw):
        seen.update(segments=kw["segments"], overlays=kw["overlays"], grade=kw["grade"], keep_audio=kw["keep_audio"])
        return real_graph(**kw)

    monkeypatch.setattr(render_module, "build_overlay_chain", lambda **kw: pytest.fail("overlays on edited video"))
    monkeypatch.setattr(render_module, "render_graph", spy_graph)
    render_module.render(1)
    assert seen == {"segments": [(0.0, 20.0)], "overlays": None, "grade": False, "keep_audio": False}


@pytest.mark.slow
@pytest.mark.parametrize("auto_publish", [False, True])
def test_manual_platforms_render_without_bgm(env, tmp_path, monkeypatch, auto_publish):
    monkeypatch.setattr(settings, "auto_publish", auto_publish)
    music = tmp_path / "bgm.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "sine=frequency=220:duration=20",
                    str(music)], check=True)
    plan = copy.deepcopy(PLAN)
    plan["platforms"] = {
        "youtube": {**plan["platforms"]["youtube"]},
        "shopee": {"trim": [0.0, 5.0], "caption": "c", "hashtags": [], "sound_hint": "santai"},
        "tiktok": {"trim": [0.0, 5.0], "caption": "c", "hashtags": ["#a"], "sound_hint": "santai"},
    }
    with get_session() as s:
        s.scalars(select(EditPlan)).one().plan_json = plan
        s.add(Asset(type=AssetType.music, tags=["ceria"], path=str(music)))
    seen = {}
    real_graph = render_module.render_graph

    def spy_graph(**kw):
        seen[kw["out"].name] = kw["bgm"]
        return real_graph(**kw)

    monkeypatch.setattr(render_module, "render_graph", spy_graph)
    render_module.render(1)
    by_platform = {name.split("_")[0].split(".")[0]: bgm for name, bgm in seen.items()}
    assert (by_platform["youtube"] is not None) is auto_publish
    assert by_platform["shopee"] is None and by_platform["tiktok"] is None
