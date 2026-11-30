import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from db.models import (
    Base, EditPlan, Product, SourceType, Transcript, Video, VideoStatus,
)
from db.session import get_session
from affiliate.engine import PermanentError
from affiliate.handlers import plan as plan_module
from affiliate.llm.adapter import LLMResponse
from affiliate.planner.schema import EditPlan as PlanModel
from tests.test_planner import VALID


@pytest.fixture()
def seeded(monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    with get_session() as s:
        s.add(Product(sku="DEMO-001", name="Demo Gamis", price=189000))
        s.add(Video(drive_file_id="d1", checksum="c1", source_type=SourceType.final,
                    sku="DEMO-001", file_name="DEMO-001.mp4", status=VideoStatus.analyzed))
        s.add(Video(drive_file_id="d2", checksum="c2", source_type=SourceType.final,
                    sku="NOPE-1", file_name="NOPE-1.mp4", status=VideoStatus.analyzed))
        s.flush()
        for vid in (1, 2):
            s.add(Transcript(video_id=vid, language="id", srt="1\n00:00:00,000 --> 00:00:02,000\nhalo",
                             words_json={"duration_s": 60.0, "words": []}))


@pytest.fixture()
def fake_llm(monkeypatch):
    calls = []

    def fake(**kw):
        calls.append(kw)
        resp = LLMResponse(text="{}", provider="anthropic", model="m", input_tokens=1,
                           output_tokens=1, cost_usd=0.25)
        return PlanModel.model_validate(VALID), [resp, resp]

    monkeypatch.setattr(plan_module, "generate_edit_plan", fake)
    return calls


def test_plan_stores_row_with_cost(seeded, fake_llm):
    assert plan_module.plan(1) is None
    with get_session() as s:
        row = s.scalars(select(EditPlan)).one()
        assert (row.video_id, row.version, row.cost_usd) == (1, 1, 0.5)
        assert row.plan_json["look"]["lut"] == "neutral"
    assert fake_llm[0]["product_name"] == "Demo Gamis"
    assert fake_llm[0]["duration_s"] == 60.0


def test_plan_is_idempotent(seeded, fake_llm):
    plan_module.plan(1)
    plan_module.plan(1)
    assert len(fake_llm) == 1
    with get_session() as s:
        assert len(s.scalars(select(EditPlan)).all()) == 1


def test_unknown_sku_is_permanent(seeded, fake_llm):
    with pytest.raises(PermanentError):
        plan_module.plan(2)
    assert fake_llm == []


def _reject(video_id, version, note=None):
    from db.models import Approval, ApprovalStatus, Platform, Render

    with get_session() as s:
        s.add(Render(video_id=video_id, platform=Platform.youtube, plan_version=version,
                     file_path="x.mp4", duration_s=10.0))
        s.flush()
        s.add(Approval(render_id=s.scalar(select(Render.id).order_by(Render.id.desc())),
                       status=ApprovalStatus.rejected, decided_by="1", note=note))
        s.get(Video, video_id).status = VideoStatus.rejected


def test_replan_adds_next_version_with_note(seeded, fake_llm):
    plan_module.plan(1)
    _reject(1, 1, note="hook kurang kuat")
    assert plan_module.replan(1) is None
    with get_session() as s:
        assert [r.version for r in s.scalars(select(EditPlan).order_by(EditPlan.version))] == [1, 2]
    assert fake_llm[-1]["reviewer_note"] == "hook kurang kuat"


def test_replan_uses_default_note_and_is_idempotent(seeded, fake_llm):
    plan_module.plan(1)
    _reject(1, 1)
    plan_module.replan(1)
    plan_module.replan(1)
    with get_session() as s:
        assert len(s.scalars(select(EditPlan)).all()) == 2
    assert len(fake_llm) == 2
    assert fake_llm[-1]["reviewer_note"] == plan_module.DEFAULT_REPLAN_NOTE


def test_replan_closes_after_max_versions(seeded, fake_llm):
    plan_module.plan(1)
    with get_session() as s:
        for v in (2, 3):
            s.add(EditPlan(video_id=1, version=v, plan_json={}, llm_provider="p", llm_model="m"))
    _reject(1, 3)
    assert plan_module.replan(1) == VideoStatus.closed
    assert len(fake_llm) == 1


def test_plan_passes_registered_moods(seeded, fake_llm):
    from db.models import Asset, AssetType

    with get_session() as s:
        s.add(Asset(type=AssetType.music, tags=["tenang"], path="a.mp3"))
        s.add(Asset(type=AssetType.music, tags=["ceria"], path="b.mp3"))
        s.add(Asset(type=AssetType.lut, tags=["neutral"], path="l.cube"))
    plan_module.plan(1)
    assert fake_llm[0]["moods"] == ["ceria", "tenang"]


def test_plan_names_every_product_and_rejects_unknown_extra_sku(seeded, fake_llm):
    with get_session() as s:
        s.add(Product(sku="SOCK-1", name="Kaos Kaki", price=None))
        s.get(Video, 1).extra_skus = ["SOCK-1"]
        s.get(Video, 2).sku, s.get(Video, 2).extra_skus = "DEMO-001", ["NOPE-2"]
    plan_module.plan(1)
    assert fake_llm[0]["product_name"] == "Demo Gamis, Kaos Kaki"
    with pytest.raises(PermanentError, match="NOPE-2"):
        plan_module.plan(2)
