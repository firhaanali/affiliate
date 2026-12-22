from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from sqlalchemy import create_engine

import db.session
from config.settings import settings
from db.models import Base, EditPlan, JobEvent, Platform, Product, Render, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.publish import packs


@pytest.fixture()
def env(tmp_path, monkeypatch):
    eng = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
    Base.metadata.create_all(eng)
    monkeypatch.setattr(db.session, "SessionLocal", sessionmaker(bind=eng, autoflush=False, expire_on_commit=False))
    monkeypatch.setattr(settings, "media_dir", str(tmp_path / "media"))
    monkeypatch.setattr(settings, "telegram_approver_chat_ids", "123")
    sent = []
    monkeypatch.setattr(packs, "send_video", lambda *a, **k: sent.append(a))
    monkeypatch.setattr(packs, "send_message", lambda *a, **k: sent.append(a))

    render = tmp_path / "shopee.mp4"
    render.write_bytes(b"video")
    with get_session() as s:
        s.add(Product(sku="NIKI-1", name="Niki Dress", price=177000, product_url="https://shopee.example/p"))
        s.add(Video(id=1, drive_file_id="d", checksum="c", source_type=SourceType.final, sku="NIKI-1",
                    file_name="NIKI-1.mp4", status=VideoStatus.approved))
        s.flush()
        s.add(EditPlan(video_id=1, version=1, llm_provider="t", llm_model="t", plan_json={
            "platforms": {"shopee": {"caption": "Adem seharian", "hashtags": ["#dress"]}}}))
        s.add(Render(video_id=1, platform=Platform.shopee, plan_version=1, file_path=str(render), duration_s=20.0))
    return {"tmp_path": tmp_path, "sent": sent}


def test_exports_pack_once(env):
    assert packs.export_packs() == 1
    folder = env["tmp_path"] / "media" / "shopee_ready" / "1-NIKI-1"
    assert (folder / "v1.mp4").read_bytes() == b"video"
    text = (folder / "v1.txt").read_text()
    assert "Adem seharian" in text and "#dress" in text and "Rp177.000" in text and "https://shopee.example/p" in text
    assert len(env["sent"]) == 2

    assert packs.export_packs() == 0
    with get_session() as s:
        assert s.scalar(select(JobEvent.id).where(JobEvent.step == "shopee_pack")) is not None


def test_tiktok_pack_has_sound_hint_and_no_shopee_side_effects(env):
    with get_session() as s:
        plan = s.scalars(select(EditPlan)).first()
        plan.plan_json = {"platforms": {"tiktok": {
            "caption": "Siapa mau?", "hashtags": ["#fyp"], "sound_hint": "santai tempo sedang"}}}
        s.add(Render(video_id=1, platform=Platform.tiktok, plan_version=1,
                     file_path=str(env["tmp_path"] / "shopee.mp4"), duration_s=20.0))
        for r in s.scalars(select(Render).where(Render.platform == Platform.shopee)):
            s.delete(r)
    assert packs.export_packs() == 1
    text = (env["tmp_path"] / "media" / "tiktok_ready" / "1-NIKI-1" / "v1.txt").read_text()
    assert "Siapa mau?" in text and "#fyp" in text and "santai tempo sedang" in text
    assert packs.export_packs() == 0


def test_skips_unapproved_videos(env):
    with get_session() as s:
        s.get(Video, 1).status = VideoStatus.awaiting_approval
    assert packs.export_packs() == 0


def test_pack_without_price_shows_name_only(env):
    with get_session() as s:
        s.get(Product, "NIKI-1").price = None
    assert packs.export_packs() == 1
    text = (env["tmp_path"] / "media" / "shopee_ready" / "1-NIKI-1" / "v1.txt").read_text()
    assert "Niki Dress" in text and "Rp" not in text and "https://shopee.example/p" in text


def _all_platform_plan(env):
    with get_session() as s:
        s.scalars(select(EditPlan)).first().plan_json = {"platforms": {
            "shopee": {"caption": "Adem seharian", "hashtags": ["#dress"], "sound_hint": "ceria"},
            "youtube": {"title": "Review dress", "description": "Dipakai seminggu", "hashtags": ["#review"]},
        }}
        s.add(Render(video_id=1, platform=Platform.youtube, plan_version=1,
                     file_path=str(env["tmp_path"] / "shopee.mp4"), duration_s=20.0))


def test_manual_mode_packs_every_platform_and_completes_video(env, monkeypatch):
    monkeypatch.setattr(settings, "auto_publish", False)
    _all_platform_plan(env)
    assert packs.export_packs() == 2
    media = env["tmp_path"] / "media"
    yt = (media / "youtube_ready" / "1-NIKI-1" / "v1.txt").read_text()
    assert yt.startswith("JUDUL:\nReview dress")
    assert "PRODUK YANG DITAUTKAN:\n1. Niki Dress - Rp177.000 (SKU NIKI-1)" in yt
    shopee = (media / "shopee_ready" / "1-NIKI-1" / "v1.txt").read_text()
    assert "PRODUK DI KERANJANG KUNING:" in shopee and "SARAN GAYA LAGU (pilih di aplikasi):\nceria" in shopee
    with get_session() as s:
        assert s.get(Video, 1).status == VideoStatus.completed
    assert packs.export_packs() == 0


def test_auto_publish_mode_leaves_youtube_to_the_publisher(env, monkeypatch):
    monkeypatch.setattr(settings, "auto_publish", True)
    _all_platform_plan(env)
    assert packs.export_packs() == 1
    assert not (env["tmp_path"] / "media" / "youtube_ready").exists()
    with get_session() as s:
        assert s.get(Video, 1).status == VideoStatus.approved


def test_video_not_completed_until_every_render_is_packed(env, monkeypatch):
    monkeypatch.setattr(settings, "auto_publish", False)
    _all_platform_plan(env)
    calls = {"n": 0}
    real = packs.shutil.copyfile

    def flaky(src, dst):
        calls["n"] += 1
        if calls["n"] == 2:
            raise OSError("disk full")
        return real(src, dst)

    monkeypatch.setattr(packs.shutil, "copyfile", flaky)
    with pytest.raises(OSError):
        packs.export_packs()
    with get_session() as s:
        assert s.get(Video, 1).status == VideoStatus.approved
    assert packs.export_packs() == 1
    with get_session() as s:
        assert s.get(Video, 1).status == VideoStatus.completed


def test_pack_goes_to_drive_and_large_video_is_sent_as_link(env, monkeypatch):
    uploaded = []
    monkeypatch.setattr(packs.drive_export, "enabled", lambda: True)
    monkeypatch.setattr(packs.drive_export, "upload_pack",
                        lambda platform, folder, files: uploaded.append((platform, folder, [f.name for f in files]))
                        or "https://drive.google.com/drive/folders/abc")
    monkeypatch.setattr(packs, "MAX_FILE_BYTES", 1)
    messages = []
    monkeypatch.setattr(packs, "send_message", lambda chat_id, text, **kw: messages.append(text))
    assert packs.export_packs() == 1
    assert uploaded == [("shopee", "1-NIKI-1", ["v1.mp4", "v1.txt"])]
    assert len(messages) == 2
    assert "lebih dari 49 MB" in messages[0] and "https://drive.google.com/drive/folders/abc" in messages[0]
    assert messages[1].startswith("CAPTION (salin semua):")


def test_mark_uploaded_is_idempotent_per_platform_and_version(env):
    assert packs.mark_uploaded(1, 1, "shopee", "123") is True
    assert packs.mark_uploaded(1, 1, "shopee", "456") is False
    assert packs.mark_uploaded(1, 1, "tiktok", "123") is True
    with get_session() as s:
        assert len(s.scalars(select(JobEvent).where(JobEvent.step == "uploaded")).all()) == 2


def test_full_caption_goes_in_its_own_message_with_the_uploaded_button(env, monkeypatch):
    videos, texts = [], []
    monkeypatch.setattr(packs, "send_video", lambda chat_id, path, caption, **kw: videos.append((caption, kw)))
    monkeypatch.setattr(packs, "send_message", lambda chat_id, text, **kw: texts.append((text, kw)))
    with get_session() as s:
        s.scalars(select(EditPlan)).first().plan_json = {"platforms": {"shopee": {
            "caption": "panjang " * 200, "hashtags": ["#dress"]}}}
    packs.export_packs()
    assert videos[0][0].startswith("Paket Shopee Video siap unggah manual") and "reply_markup" not in videos[0][1]
    text, kw = texts[0]
    assert len(text) > 1000 and "https://shopee.example/p" in text and "PRODUK DI KERANJANG KUNING" in text
    assert kw["reply_markup"]["inline_keyboard"][0][0] == {"text": "✅ Sudah diunggah", "callback_data": "u:1:1:shopee"}


def test_pack_lists_every_product_of_the_video(env):
    with get_session() as s:
        s.add(Product(sku="SOCK-1", name="Kaos Kaki", price=None, product_url="https://shopee.example/sock"))
        s.get(Video, 1).extra_skus = ["SOCK-1"]
    packs.export_packs()
    text = (env["tmp_path"] / "media" / "shopee_ready" / "1-NIKI-1" / "v1.txt").read_text()
    assert ("PRODUK DI KERANJANG KUNING:\n1. Niki Dress - Rp177.000 (SKU NIKI-1)\n   https://shopee.example/p\n"
            "2. Kaos Kaki (SKU SOCK-1)\n   https://shopee.example/sock") in text
    caption = text.split("CAPTION (salin semua):\n")[1].split("\n\nPRODUK")[0]
    assert "#affiliate" in caption and "https://" not in caption


def test_cart_platforms_keep_links_out_of_the_caption_but_youtube_has_them(env, monkeypatch):
    monkeypatch.setattr(packs.settings, "auto_publish", False)
    with get_session() as s:
        s.add(Render(video_id=1, platform=Platform.youtube, plan_version=1,
                     file_path=str(env["tmp_path"] / "shopee.mp4"), duration_s=20.0))
        s.scalars(select(EditPlan)).first().plan_json = {"platforms": {
            "shopee": {"caption": "Adem"}, "youtube": {"title": "Review", "description": "Adem"}}}
    packs.export_packs()

    def caption(folder):
        text = (env["tmp_path"] / "media" / folder / "1-NIKI-1" / "v1.txt").read_text()
        return text.split("CAPTION (salin semua):\n")[1].split("\n\nPRODUK")[0]

    assert "#affiliate" in caption("shopee_ready") and "https://" not in caption("shopee_ready")
    assert "https://shopee.example/p" in caption("youtube_ready")


def test_cover_is_copied_and_sent_before_the_video(env, monkeypatch):
    from affiliate.render.cover import cover_path

    with get_session() as s:
        render_file = Path(s.scalars(select(Render)).first().file_path)
    cover_path(render_file).write_bytes(b"jpeg")
    order = []
    monkeypatch.setattr(packs, "send_photo", lambda chat_id, path, caption="": order.append(("photo", Path(path).name)))
    monkeypatch.setattr(packs, "send_video", lambda *a, **k: order.append(("video", Path(a[1]).name)))
    assert packs.export_packs() == 1
    folder = env["tmp_path"] / "media" / "shopee_ready" / "1-NIKI-1"
    assert (folder / "v1_cover.jpg").read_bytes() == b"jpeg"
    assert order == [("photo", "v1_cover.jpg"), ("video", "v1.mp4")]


def test_two_videos_of_the_same_product_get_their_own_pack_folders(env):
    with get_session() as s:
        s.add(Video(id=2, drive_file_id="d2", checksum="c2", source_type=SourceType.final, sku="NIKI-1",
                    file_name="NIKI-1 lagi.mp4", status=VideoStatus.approved))
        s.flush()
        s.add(EditPlan(video_id=2, version=1, llm_provider="t", llm_model="t", plan_json={
            "platforms": {"shopee": {"caption": "Video kedua"}}}))
        second = env["tmp_path"] / "second.mp4"
        second.write_bytes(b"second")
        s.add(Render(video_id=2, platform=Platform.shopee, plan_version=1, file_path=str(second), duration_s=20.0))
    assert packs.export_packs() == 2
    media = env["tmp_path"] / "media" / "shopee_ready"
    assert (media / "1-NIKI-1" / "v1.mp4").read_bytes() == b"video"
    assert (media / "2-NIKI-1" / "v1.mp4").read_bytes() == b"second"


def test_pack_status_and_waiting_for_upload(env):
    packs.export_packs()
    with get_session() as s:
        video = s.get(Video, 1)
        status = packs.pack_status(s, video)
        assert [(p["platform"], p["exported"], p["uploaded"]) for p in status] == [("shopee", True, False)]
        assert packs.waiting_for_upload(s) == {1}
    packs.mark_uploaded(1, 1, "shopee", "web")
    with get_session() as s:
        assert packs.waiting_for_upload(s) == set()


def test_waiting_for_upload_uses_latest_version_per_platform(env):
    with get_session() as s:
        s.add(EditPlan(video_id=1, version=2, llm_provider="t", llm_model="t", plan_json={}))
        s.add(Render(video_id=1, platform=Platform.shopee, plan_version=2,
                     file_path=str(env["tmp_path"] / "shopee.mp4"), duration_s=20.0))
    packs.mark_uploaded(1, 1, "shopee", "web")
    with get_session() as s:
        assert packs.waiting_for_upload(s) == {1}
    packs.mark_uploaded(1, 2, "shopee", "web")
    with get_session() as s:
        assert packs.waiting_for_upload(s) == set()


def test_cart_list_uses_the_link_of_each_platform():
    from affiliate.publish.packs import pack_parts

    product = Product(sku="CELLIE", name="Cellie", product_url="https://shopee.example/c",
                      links={"tiktok": "https://tiktok.example/c", "shopee": "https://shopee.example/c"})
    assert pack_parts(Platform.tiktok, {}, [product])["products"][0]["url"] == "https://tiktok.example/c"
    assert pack_parts(Platform.shopee, {}, [product])["products"][0]["url"] == "https://shopee.example/c"
    assert pack_parts(Platform.youtube, {}, [product])["products"][0]["url"] == "https://shopee.example/c"
