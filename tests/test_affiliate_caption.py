import datetime as dt

import pytest
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import db.session
from config.settings import settings
from db.models import (
    Base, EditPlan, Platform, Post, Product, QcStatus, Render, SourceType, Video, VideoStatus,
)
from db.session import get_session
from affiliate.approval.notify import format_caption
from affiliate.publish import packs, runner
from affiliate.publish.affiliate import affiliate_footer, with_footer
from affiliate.publish.instagram import MAX_CAPTION_LEN
from affiliate.specs import BrandSpec, load_brand

DISCLOSURE = load_brand().disclosure
LINK = "https://example.com/aff/demo-shoe"
PRODUCT = Product(sku="DEMO-SHOE-001", name="Demo Sepatu Kulit", price=350000, product_url=LINK)


def test_footer_with_link():
    assert affiliate_footer([PRODUCT], "#ad") == f"#ad\n{LINK}"


def test_footer_without_link_keeps_disclosure():
    product = Product(sku="X", name="X", price=1, product_url=None)
    assert affiliate_footer([product], "#ad") == "#ad"


def test_footer_without_product_keeps_disclosure():
    assert affiliate_footer([], "#ad") == "#ad"


def test_footer_lists_every_product_link_once():
    other = Product(sku="SOCK-1", name="Kaos Kaki", price=None, product_url="https://example.com/aff/sock")
    assert affiliate_footer([PRODUCT, other, PRODUCT], "#ad") == f"#ad\n{LINK}\nhttps://example.com/aff/sock"


def test_with_footer_trims_body_never_footer():
    footer = f"#ad\n{LINK}"
    out = with_footer("x" * 500, footer, 100)
    assert len(out) <= 100 and out.endswith(footer) and out.startswith("x")
    assert with_footer("short", footer, 100) == f"short\n\n{footer}"
    assert with_footer("", footer, 100) == footer
    assert with_footer("body", footer, 10) == footer


def test_brand_rejects_blank_disclosure():
    data = load_brand().model_dump()
    for blank in ("", "   "):
        with pytest.raises(ValidationError):
            BrandSpec.model_validate({**data, "disclosure": blank})
    data.pop("disclosure")
    with pytest.raises(ValidationError):
        BrandSpec.model_validate(data)


@pytest.fixture()
def env(monkeypatch, tmp_path):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(settings, "dry_run", True)
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "telegram_approver_chat_ids", "123")
    return tmp_path


def _seed(tmp_path, plan_platforms, status=VideoStatus.approved):
    render = tmp_path / "r.mp4"
    render.write_bytes(b"video")
    with get_session() as s:
        s.add(Product(sku=PRODUCT.sku, name=PRODUCT.name, price=PRODUCT.price, product_url=LINK))
        s.add(Video(id=1, drive_file_id="d", checksum="c", source_type=SourceType.final, sku=PRODUCT.sku,
                    file_name=f"{PRODUCT.sku}.mp4", status=status))
        s.flush()
        s.add(EditPlan(video_id=1, version=1, llm_provider="x", llm_model="y",
                       plan_json={"platforms": plan_platforms}))
        for i, p in enumerate(plan_platforms, start=1):
            s.add(Render(id=i, video_id=1, platform=Platform(p), plan_version=1, file_path=str(render),
                         qc_status=QcStatus.passed, duration_s=20.0))
            s.add(Post(video_id=1, render_id=i, platform=Platform(p),
                       scheduled_at=dt.datetime.now(dt.timezone.utc) - dt.timedelta(minutes=1)))


def test_publishers_receive_disclosure_and_link(env, monkeypatch):
    seen = {}
    monkeypatch.setattr(runner, "upload_short", lambda **kw: seen.setdefault("youtube", kw) and "DRYRUN")
    monkeypatch.setattr(runner, "publish_reel", lambda **kw: seen.setdefault("instagram", kw) and "DRYRUN")
    _seed(env, {
        "youtube": {"title": "t", "description": "Review jujur", "hashtags": ["#sepatu"]},
        "instagram": {"caption": "Cobain seminggu", "hashtags": ["#sepatu"]},
    })
    assert runner.publish_due() == 2
    desc, caption = seen["youtube"]["description"], seen["instagram"]["caption"]
    assert desc == f"Review jujur\n\n{DISCLOSURE}\n{LINK}"
    assert caption == f"Cobain seminggu\n\n{DISCLOSURE}\n{LINK}"


def test_long_text_keeps_footer_within_platform_limits(env, monkeypatch):
    seen = {}
    monkeypatch.setattr(runner, "upload_short", lambda **kw: seen.setdefault("youtube", kw) and "DRYRUN")
    monkeypatch.setattr(runner, "publish_reel", lambda **kw: seen.setdefault("instagram", kw) and "DRYRUN")
    tags = [f"#tag{i}" for i in range(20)]
    _seed(env, {
        "youtube": {"title": "t", "description": "y" * 6000, "hashtags": tags},
        "instagram": {"caption": "i" * 3000, "hashtags": tags},
    })
    runner.publish_due()
    footer = f"{DISCLOSURE}\n{LINK}"
    tag_len = len(" ".join(tags)) + 2
    assert seen["youtube"]["description"].endswith(footer)
    assert len(seen["youtube"]["description"]) + tag_len + len(" #Shorts") <= runner.YOUTUBE_DESC_LEN
    assert seen["instagram"]["caption"].endswith(footer)
    assert len(seen["instagram"]["caption"]) + tag_len <= MAX_CAPTION_LEN


@pytest.mark.parametrize("platform,folder", [("shopee", "shopee_ready"), ("tiktok", "tiktok_ready")])
def test_cart_pack_has_disclosure_in_caption_and_link_in_product_list(env, monkeypatch, platform, folder):
    monkeypatch.setattr(packs, "send_video", lambda *a, **k: None)
    monkeypatch.setattr(packs, "send_message", lambda *a, **k: None)
    _seed(env, {platform: {"caption": "Enak dipakai", "hashtags": ["#sepatu"]}})
    assert packs.export_packs() == 1
    text = (env / "media" / folder / f"1-{PRODUCT.sku}" / "v1.txt").read_text()
    assert f"CAPTION (salin semua):\nEnak dipakai\n\n{DISCLOSURE}\n\n#sepatu" in text
    assert f"PRODUK DI KERANJANG KUNING:\n1. Demo Sepatu Kulit - Rp350.000 (SKU {PRODUCT.sku})\n   {LINK}" in text


def test_approval_caption_shows_footer_even_when_truncated():
    footer = f"{DISCLOSURE}\n{LINK}"
    text = format_caption("instagram", 20.0, PRODUCT.name, PRODUCT.sku,
                          {"caption": "c" * 2000, "hashtags": ["#sepatu"]}, is_last=True, footer=footer)
    assert len(text) <= 1000 and footer in text
    assert text.endswith("Keputusan berlaku untuk semua platform.")
