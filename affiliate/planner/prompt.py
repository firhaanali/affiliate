from __future__ import annotations

import json

from db.models import Platform
from affiliate.planner.schema import EditPlan
from affiliate.specs import BrandSpec, PlatformSpec

SYSTEM_PROMPT = """\
Kamu editor video pendek untuk akun pribadi seorang afiliator yang mereview produk yang \
ia beli dan coba sendiri. Tugasmu membuat rencana edit dan teks untuk memposting satu \
video review ke beberapa platform.

Gaya: review jujur. Hook = masalah yang dialami penonton atau kesan pertama pemilik, lalu \
demo pemakaian, lalu kesimpulan (verdict) yang adil, termasuk kekurangan kalau disebut di \
transkrip.

Aturan:
- Keluarkan HANYA satu objek JSON yang sesuai skema. Tanpa teks lain, tanpa markdown.
- Tulis dalam Bahasa Indonesia santai, hangat, dan sopan. Jangan berlebihan atau menyesatkan.
- JANGAN memakai klaim berlebihan atau mutlak seperti "terbaik", "100% original", \
"pasti cocok", "dijamin", atau "paling murah".
- JANGAN menulis harga, diskon nominal, atau angka rupiah di teks apa pun. Nama produk \
boleh disebut secara natural, harga ditambahkan sistem sendiri.
- JANGAN mengarang fakta produk (bahan, ukuran, fitur, promo) yang tidak ada di transkrip \
atau data produk.
- JANGAN menulis pengungkapan afiliasi (#ad, #affiliate, "link afiliasi") atau tautan/URL \
apa pun. Sistem menambahkannya sendiri ke setiap caption.
- trim: [mulai, selesai] dalam detik di video sumber. Pilih bagian terbaik: hook kuat di \
awal, berakhir di titik wajar (jangan memotong kalimat). Patuhi batas durasi platform \
(dihitung setelah cuts dibuang).
- cuts: daftar [mulai, selesai] di dalam trim yang dibuang, misalnya take yang salah, kalimat \
yang diulang, atau bagian yang keluar topik. Potong di batas kalimat sesuai waktu transkrip. \
Kosongkan kalau tidak perlu. Jeda diam pendek dan kata pengisi ("eee", "emm") dibuang sistem \
sendiri, jadi tidak perlu dimasukkan ke cuts.
- Setiap platform memakai teks berbeda sesuai gayanya: YouTube = judul + deskripsi, \
Instagram = caption ringkas, Shopee = caption fokus manfaat produk, TikTok = caption pendek \
yang memancing komentar dengan hashtag campuran (niche dan luas). Untuk setiap platform isi \
juga sound_hint berupa gaya lagu trending yang cocok (tanpa judul lagu): video dikirim tanpa \
musik dan pemilik memilih lagunya sendiri di aplikasi saat mengunggah.
- Overlay: tepat satu "hook" (teks pendek di awal), satu "lower_third" (sistem mengisi \
nama dan harga produk; kamu hanya menentukan waktunya), satu "cta" (start negatif = detik \
sebelum akhir klip; sistem mengisi teksnya). Waktu overlay relatif terhadap awal klip hasil trim.
- subtitles.highlight: kata penting dari transkrip yang perlu ditonjolkan.
- ai_disclosure selalu false untuk synthetic_voice dan generated_visuals.
"""


def build_user_prompt(
    *,
    transcript: str,
    duration_s: float,
    product_name: str,
    platforms: list[Platform],
    specs: dict[Platform, PlatformSpec],
    brand: BrandSpec,
    reviewer_note: str | None = None,
    moods: list[str] | None = None,
    has_narration: bool = True,
) -> str:
    limits = {
        p.value: {
            "durasi_detik": [specs[p].min_duration_s, specs[p].max_duration_s],
            "jumlah_hashtag": [specs[p].hashtags.min, specs[p].hashtags.max],
        }
        for p in platforms
    }
    parts = [
        f"Produk: {product_name}",
        f"Durasi video sumber: {duration_s:.1f} detik",
        f"Platform tujuan: {', '.join(p.value for p in platforms)}",
        f"Batas per platform: {json.dumps(limits, ensure_ascii=False)}",
        f"Hook harus selesai sebelum detik {brand.hook_window_s}. "
        f"CTA start antara -{brand.cta_window_s} dan 0.",
        *([f"audio.bgm_mood harus salah satu dari: {', '.join(moods)}."] if moods else []),
        f"look.lut harus \"{brand.lut.name}\" dengan intensity maksimal {brand.lut.max_intensity}.",
        f"Transkrip:\n{transcript}" if has_narration else (
            "Video ini tidak memiliki narasi; audionya lagu. Jangan mengutip lirik. "
            "Buat hook dan teks hanya dari nama produk dan durasinya."
        ),
    ]
    if reviewer_note:
        parts.append(f"Catatan penyetuju dari rencana sebelumnya (wajib diikuti):\n{reviewer_note}")
    parts.append(
        "Skema JSON:\n" + json.dumps(EditPlan.model_json_schema(), ensure_ascii=False)
    )
    return "\n\n".join(parts)
