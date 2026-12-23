import shutil
import subprocess

from PIL import Image
import pytest

from affiliate.render.cover import cover_path, make_cover
from affiliate.render.cuts import to_source
from affiliate.specs import load_brand
from tests.test_overlays import find_system_font
from tests.test_render_graph import SPEC


def test_to_source_inverts_output_time():
    segments = [(0.0, 2.0), (5.0, 8.0)]
    assert to_source(1.0, segments) == 1.0
    assert to_source(2.5, segments) == 5.5
    assert to_source(99.0, segments) == 8.0


def test_cover_path_sits_next_to_render(tmp_path):
    assert cover_path(tmp_path / "tiktok.mp4") == tmp_path / "tiktok_cover.jpg"


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_cover_is_portrait_with_hook_text_and_cleans_up(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=1280x720:rate=30:duration=8",
         str(src)],
        check=True,
    )
    out = make_cover(src=src, segments=[(1.0, 7.0)], spec=SPEC, brand=load_brand(), hook_text="Sepatu ini awet?",
                     font_path=find_system_font(), out=tmp_path / "tiktok_cover.jpg")
    with Image.open(out) as im:
        assert im.size == (SPEC.width, SPEC.height)
        top = im.convert("RGB").crop((0, int(SPEC.height * 0.15), SPEC.width, int(SPEC.height * 0.3)))
        assert sum(1 for p in top.getdata() if min(p) > 240) > 500
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.mp4", "tiktok_cover.jpg"]


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_cover_without_hook_is_the_plain_frame(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=black:size=1080x1920:rate=30:duration=3",
         str(src)],
        check=True,
    )
    out = make_cover(src=src, segments=[(0.0, 3.0)], spec=SPEC, brand=load_brand(), hook_text="",
                     font_path=find_system_font(), out=tmp_path / "tiktok_cover.jpg")
    with Image.open(out) as im:
        assert max(max(p) for p in im.convert("RGB").getdata()) < 40
    assert sorted(p.name for p in tmp_path.iterdir()) == ["src.mp4", "tiktok_cover.jpg"]
