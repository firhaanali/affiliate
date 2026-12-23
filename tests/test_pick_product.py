from __future__ import annotations

from db.models import JobEvent, Product, SourceType, Video, VideoStatus
from db.session import get_session
from affiliate.products.catalog import guess_sku


def _products():
    return [Product(sku="REFI", name="Refi One Set"), Product(sku="REFI-ROK", name="Refi Rok Plisket"),
            Product(sku="LUNA", name="Luna Dress")]


def test_guess_matches_the_web_upload_rules():
    products = _products()
    assert guess_sku("Refi set rock.mp4", products) == "REFI"
    assert guess_sku("refi rok plisket.mov", products) == "REFI-ROK"
    assert guess_sku("luna.mp4", products) == "LUNA"
    assert guess_sku("IMG_2041.mp4", products) is None
    assert guess_sku("refi.mp4", [Product(sku="A", name="Refi Satu"), Product(sku="B", name="Refi Dua")]) is None


def _failed_video(vid=1, sku=None):
    return Video(id=vid, drive_file_id=f"d{vid}", checksum=str(vid), source_type=SourceType.final, sku=sku,
                 extra_skus=["GONE"], file_name="IMG_2041.mp4", status=VideoStatus.failed)


def test_video_without_product_shows_the_picker(web):
    with get_session() as s:
        s.add_all([*_products(), _failed_video()])
    html = web.get("/videos/1").text
    assert "Which product is in this video?" in html and 'name="main_sku"' in html and "data-refresh" not in html


def test_choosing_a_product_saves_it_and_retries_from_the_plan(web, monkeypatch):
    retried = []
    monkeypatch.setattr("affiliate.web.videos.retry_failed", lambda vid, by: retried.append((vid, by)) or True)
    with get_session() as s:
        s.add_all([*_products(), _failed_video()])
        s.flush()
        s.add(JobEvent(video_id=1, step="plan", status="failed", message="SKU [None] is not in products"))
    response = web.post("/videos/1/product", data={"main_sku": "REFI"})
    assert response.headers["location"].endswith("m=product_set")
    with get_session() as s:
        video = s.get(Video, 1)
        assert (video.sku, video.extra_skus) == ("REFI", [])
    assert retried == [(1, "web")]


def test_unknown_or_locked_choices_are_refused(web):
    with get_session() as s:
        locked = _failed_video(2, sku="LUNA")
        locked.extra_skus = []
        s.add_all([*_products(), _failed_video(1), locked])
    assert web.post("/videos/1/product", data={"main_sku": "NOPE"}).headers["location"].endswith("m=product_unknown")
    assert web.post("/videos/2/product", data={"main_sku": "REFI"}).headers["location"].endswith("m=product_locked")
    assert web.post("/videos/99/product", data={"main_sku": "REFI"}).status_code == 404
    assert "Which product is in this video?" not in web.get("/videos/2").text
