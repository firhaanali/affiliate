from __future__ import annotations

import subprocess
from pathlib import Path

from affiliate.llm.adapter import LLMProvider, get_provider, parse_json_object

FRAME_COUNT = 6
FRAME_WIDTH = 512

SYSTEM_PROMPT = """\
Kamu membantu afiliator fashion memahami isi video pendeknya dari beberapa frame berurutan. \
Jelaskan hanya yang benar-benar terlihat. Jangan menebak bahan, ukuran, harga, atau merek \
yang tidak tertulis. Tulis semua nilai dalam bahasa Inggris, kecuali teks_di_layar yang disalin \
persis. Keluarkan HANYA satu objek JSON tanpa markdown dengan kunci:
- "ringkasan": 1-2 kalimat tentang apa yang terjadi di video
- "produk": tampilan produk yang terlihat: jenis pakaian, warna, potongan, detail (kancing, \
lipit, motif), dan cara dipakai
- "aksi": apa yang dilakukan orang di video (berpose, berputar, memperlihatkan detail, dsb.)
- "latar": tempat dan suasana
- "teks_di_layar": teks yang tertulis di video persis seperti tertulis, kosongkan kalau tidak ada
- "kesan": 3-5 kata sifat gaya/suasana (misalnya anggun, kasual, cocok untuk kondangan)"""


LIMITS = {"ringkasan": 400, "produk": 400, "aksi": 300, "latar": 200, "teks_di_layar": 200, "kesan": 120}


def sample_frames(path: Path, duration_s: float, count: int = FRAME_COUNT) -> list[bytes]:
    step = duration_s / (count + 1)
    frames = []
    for i in range(1, count + 1):
        result = subprocess.run(
            ["ffmpeg", "-loglevel", "error", "-ss", f"{i * step:.2f}", "-i", str(path), "-frames:v", "1",
             "-vf", f"scale={FRAME_WIDTH}:-2", "-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "-"],
            check=True, capture_output=True,
        )
        if result.stdout:
            frames.append(result.stdout)
    if not frames:
        raise RuntimeError(f"no frames could be read from {path.name}")
    return frames


def describe_video(path: Path, duration_s: float, product_names: str, provider: LLMProvider | None = None) -> dict:
    frames = sample_frames(path, duration_s)
    provider = provider if provider is not None else get_provider()
    response = provider.complete(SYSTEM_PROMPT, f"Produk di video menurut pemilik: {product_names}", images=frames)
    raw = parse_json_object(response.text)
    return {key: _text(raw.get(key))[:limit] for key, limit in LIMITS.items()}


def _text(value) -> str:
    if isinstance(value, list):
        return ", ".join(str(v).strip() for v in value if str(v).strip())
    return str(value or "").strip()
