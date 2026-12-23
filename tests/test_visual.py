import shutil
import subprocess

import pytest

from affiliate.analysis import visual
from affiliate.llm.adapter import LLMResponse


class FakeProvider:
    def __init__(self, text):
        self.text, self.calls = text, []

    def complete(self, system, user, images=None):
        self.calls.append((system, user, images))
        return LLMResponse(self.text, "fake", "fake", 0, 0, 0.0)


def test_notes_are_trimmed_to_known_keys(monkeypatch, tmp_path):
    monkeypatch.setattr(visual, "sample_frames", lambda path, duration_s: [b"a", b"b"])
    provider = FakeProvider('{"ringkasan": " Model berputar ", "produk": "' + "x" * 900 + '", "kesan": ["anggun", "rapi"], "lain": "abaikan"}')
    notes = visual.describe_video(tmp_path / "v.mp4", 10.0, "Refi One Set", provider=provider)
    assert notes["ringkasan"] == "Model berputar"
    assert len(notes["produk"]) == visual.LIMITS["produk"]
    assert set(notes) == set(visual.LIMITS) and notes["latar"] == "" and notes["kesan"] == "anggun, rapi"
    assert provider.calls[0][1].endswith("Refi One Set") and provider.calls[0][2] == [b"a", b"b"]


def test_bad_answer_raises(monkeypatch, tmp_path):
    monkeypatch.setattr(visual, "sample_frames", lambda path, duration_s: [b"a"])
    with pytest.raises(ValueError):
        visual.describe_video(tmp_path / "v.mp4", 10.0, "X", provider=FakeProvider("maaf"))


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg missing")
def test_sample_frames_reads_jpegs(tmp_path):
    src = tmp_path / "src.mp4"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "lavfi", "-i",
                    "testsrc=size=1080x1920:rate=30:duration=3", str(src)], check=True)
    frames = visual.sample_frames(src, 3.0, count=3)
    assert len(frames) == 3 and all(f.startswith(b"\xff\xd8") for f in frames)
