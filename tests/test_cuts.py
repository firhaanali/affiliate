import copy
import shutil
import subprocess

import pytest

from affiliate.planner.schema import InvalidPlan, validate_plan
from affiliate.render.cuts import (
    DEMO_SILENCE_S, KEEP_PAUSE_S, clip_segments, map_interval, pause_removals, subtract, to_output, total,
)
from affiliate.render.overlays import srt_cues
from affiliate.specs import load_brand, load_platforms
from tests.test_planner import VALID


def _w(word, start, end):
    return {"word": word, "start": start, "end": end}


def test_subtract_removes_inner_ranges_and_drops_slivers():
    assert subtract((0.0, 10.0), [(2.0, 3.0), (5.0, 6.0)]) == [(0.0, 2.0), (3.0, 5.0), (6.0, 10.0)]
    assert subtract((0.0, 10.0), [(0.1, 9.95)]) == []
    assert subtract((0.0, 10.0), []) == [(0.0, 10.0)]


def test_short_pauses_and_fillers_are_tightened_but_long_demo_silence_is_kept():
    words = [
        _w(" Halo", 0.0, 0.4), _w(" eee", 1.0, 1.4), _w(" ini", 2.0, 2.3),
        _w(" sepatu", 2.4, 2.9), _w(" nah", 2.9 + DEMO_SILENCE_S + 1, 7.2),
    ]
    removals = pause_removals(words, (0.0, 8.0))
    assert removals == [(0.4 + KEEP_PAUSE_S / 2, 2.0 - KEEP_PAUSE_S / 2)]


def test_clip_segments_applies_llm_cuts_and_pauses_and_respects_minimum():
    words = {"duration_s": 30.0, "words": [_w(" a", 0.0, 1.0), _w(" b", 2.0, 3.0), _w(" c", 3.1, 20.0)]}
    plan = {"trim": [0.0, 20.0], "cuts": [[10.0, 12.0]]}
    tight = clip_segments(plan, words_json=words, has_narration=True, max_s=60, min_s=3)
    assert tight == [(0.0, 1.15), (1.85, 10.0), (12.0, 20.0)]
    loose = clip_segments(plan, words_json=words, has_narration=True, max_s=60, min_s=17.5)
    assert loose == [(0.0, 10.0), (12.0, 20.0)]


def test_music_only_video_uses_whole_clip_up_to_max():
    segments = clip_segments({"trim": [5.0, 6.0]}, words_json={"duration_s": 90.0}, has_narration=False,
                             max_s=60, min_s=3)
    assert segments == [(0.0, 60.0)]


def test_time_mapping_across_cuts():
    segments = [(0.0, 2.0), (5.0, 8.0)]
    assert to_output(1.0, segments) == 1.0
    assert to_output(3.0, segments) == 2.0
    assert to_output(6.0, segments) == 3.0
    assert map_interval(2.5, 4.5, segments) is None
    assert map_interval(1.5, 6.0, segments) == (1.5, 3.0)
    srt = "1\n00:00:00,000 --> 00:00:01,500\nsatu\n\n2\n00:00:03,000 --> 00:00:04,000\nbuang\n\n" \
          "3\n00:00:05,500 --> 00:00:07,000\ntiga\n"
    assert [(c.start, c.end, c.text) for c in srt_cues(srt, segments)] == [(0.0, 1.5, "satu"), (2.5, 4.0, "tiga")]


def _validate(raw):
    return validate_plan(raw, duration_s=60.0, platforms=[p for p in load_platforms() if p.value in raw["platforms"]],
                         specs=load_platforms(), brand=load_brand())


def test_plan_cuts_must_sit_inside_trim_and_length_counts_after_cuts():
    raw = copy.deepcopy(VALID)
    yt = raw["platforms"]["youtube"]
    start, end = yt["trim"]
    yt["cuts"] = [[start + 1.0, start + 2.0]]
    assert _validate(raw).platforms.youtube.cuts == [[start + 1.0, start + 2.0]]

    yt["cuts"] = [[end - 1.0, end + 5.0]]
    with pytest.raises(InvalidPlan, match="cuts"):
        _validate(raw)

    ig = copy.deepcopy(VALID)
    s, e = ig["platforms"]["instagram"]["trim"]
    ig["platforms"]["instagram"]["cuts"] = [[s + 0.5, e - 1.0]]
    with pytest.raises(InvalidPlan, match="instagram length"):
        _validate(ig)


@pytest.mark.slow
@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_render_joins_segments_to_expected_length(tmp_path):
    from affiliate.planner.schema import Audio, Look
    from affiliate.render.graph import render
    from tests.test_render_graph import SPEC

    src = tmp_path / "src.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i", "testsrc=size=640x360:rate=30:duration=12",
         "-f", "lavfi", "-i", "sine=frequency=440:duration=12", "-shortest", str(src)],
        check=True,
    )
    lut = tmp_path / "id.cube"
    lut.write_text("LUT_3D_SIZE 2\n" + "\n".join(
        f"{r} {g} {b}" for b in (0, 1) for g in (0, 1) for r in (0, 1)) + "\n")
    segments = [(0.5, 2.5), (4.0, 6.0), (9.0, 11.5)]
    out = render(
        src=src, out=tmp_path / "out.mp4", segments=segments, spec=SPEC,
        look=Look(lut="neutral", intensity=0.3), audio=Audio(bgm_mood="ceria", duck_under_speech=True),
        brand=load_brand(), lut=lut,
    )
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(out)],
        check=True, capture_output=True, text=True,
    ).stdout
    assert float(probe) == pytest.approx(total(segments), abs=0.15)
