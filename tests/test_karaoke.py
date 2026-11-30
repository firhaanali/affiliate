import shutil
import subprocess

from PIL import Image
import pytest

from affiliate.planner.schema import Audio, CtaOverlay, HookOverlay, Look, LowerThirdOverlay
from affiliate.render.graph import render
from affiliate.render.karaoke import MAX_WORDS, build_track, word_groups
from affiliate.render.overlays import build_overlay_chain
from affiliate.specs import load_brand
from tests.test_overlays import find_system_font
from tests.test_render_graph import SPEC

SPEC_PLATFORM = "instagram"


def _w(word, start, end):
    return {"word": word, "start": start, "end": end}


WORDS = [
    _w(" Halo", 0.5, 0.9), _w(" eee", 1.0, 1.3), _w(" sepatu", 1.4, 1.9), _w(" ini", 2.0, 2.3),
    _w(" enak", 2.4, 2.8), _w(" banget", 2.9, 3.3), _w(" dipakai", 4.5, 5.0),
]


def test_groups_skip_fillers_and_cut_words_and_split_on_pauses():
    groups = word_groups(WORDS, [(0.0, 3.6), (4.4, 6.0)])
    texts = [[w[0] for w in g] for g in groups]
    assert texts == [["Halo", "sepatu", "ini", "enak"], ["banget", "dipakai"]]
    assert all(len(g) <= MAX_WORDS for g in groups)
    assert groups[1][1][1] == pytest.approx(3.6 + 0.1)
    uncut = word_groups(WORDS, [(0.0, 6.0)])
    assert [[w[0] for w in g] for g in uncut][-1] == ["dipakai"]


def test_track_lists_one_frame_per_spoken_word(tmp_path):
    listing, height = build_track(
        WORDS, [(0.0, 6.0)], prefix="tiktok", workdir=tmp_path, font_path=find_system_font(),
        font_size=64, width=SPEC.width, max_width=SPEC.width - 160, clip_len=6.0,
    )
    body = listing.read_text()
    assert body.startswith("ffconcat version 1.0")
    assert sum(1 for line in body.splitlines() if line.startswith("file 'tiktok_sub_") and "blank" not in line) == 6
    durations = [float(line.split()[1]) for line in body.splitlines() if line.startswith("duration")]
    assert sum(durations) == pytest.approx(6.0, abs=0.01)
    with Image.open(tmp_path / "tiktok_sub_0.png") as im:
        assert im.size == (SPEC.width, height)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_rendered_frame_shows_active_word_in_yellow(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "color=c=0x202020:size=640x360:rate=30:d=6",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=6", "-shortest", str(src)],
        check=True,
    )
    lut = tmp_path / "id.cube"
    lut.write_text("LUT_3D_SIZE 2\n" + "\n".join(
        f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1)) + "\n")
    brand = load_brand().model_copy(update={"font": str(find_system_font()), "logo": "nope.png"})
    segments = [(0.0, 6.0)]
    chain = build_overlay_chain(
        platform=SPEC_PLATFORM, segments=segments, srt="", highlight=[],
        hook=HookOverlay(type="hook", text="Hook", start=0.0, end=0.2),
        lower_third=LowerThirdOverlay(type="lower_third", start=5.8, end=5.9),
        cta=CtaOverlay(type="cta", start=-0.1),
        product_name="Sepatu", price=None, spec=SPEC, brand=brand, workdir=tmp_path / "w", words=WORDS,
    )
    assert "f=concat" in chain
    out = render(src=src, out=tmp_path / "out.mp4", segments=segments, spec=SPEC,
                 look=Look(lut="neutral", intensity=0.0), audio=Audio(bgm_mood="ceria", duck_under_speech=True),
                 brand=brand, lut=lut, overlays=chain)

    def yellow_pixels(t):
        frame = tmp_path / f"f{t}.png"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-ss", str(t), "-i", str(out), "-frames:v", "1",
                        str(frame)], check=True)
        with Image.open(frame) as im:
            rgb = im.convert("RGB")
            band = rgb.crop((0, SPEC.height // 2, SPEC.width, SPEC.height))
            return sum(1 for r, g, b in band.getdata() if r > 200 and 150 < g < 240 and b < 80)

    assert yellow_pixels(1.6) > 200
    assert yellow_pixels(4.1) < 20


