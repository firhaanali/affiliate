# Rencana Dashboard Web

Status: tahap 0–7 selesai, ditambah sinkron produk D'Busana, rekomendasi harian, dan audit keamanan · 2026-12-23

## Tujuan

Semua pekerjaan harian bisa dilakukan dari browser di laptop, tanpa menyunting CSV, menamai file dengan SKU, atau bergantung pada batas 49 MB Telegram. Telegram tetap dipakai untuk notifikasi dan persetujuan cepat dari HP. Keduanya memakai fungsi yang sama (`decide`, `mark_uploaded`), jadi tidak ada logika ganda.

## Keputusan teknis

| Hal | Pilihan | Alasan |
| --- | --- | --- |
| Rendering | FastAPI + Jinja2 (HTML dari server) | Satu proyek, satu proses, tanpa build frontend |
| Interaksi | Form biasa (POST lalu redirect) + sedikit JavaScript untuk salin caption dan refresh antrian | Sederhana, mudah dites dengan `TestClient` |
| Tampilan | Satu file CSS sendiri, tema terang/gelap mengikuti sistem | Tanpa CDN, tetap jalan offline |
| Login | Password dari `DASHBOARD_PASSWORD` di `.env`, cookie HttpOnly + SameSite=Strict berisi HMAC | Tidak ada akun/DB user; kosong = dashboard mati |
| Akses | Default hanya `127.0.0.1` | Data dan video tidak terbuka ke jaringan |
| Sumber data produk | Tabel `products` jadi sumber utama; CSV menjadi fitur impor/ekspor | Edit di dashboard tidak tertimpa sinkronisasi CSV |
| Upload lokal | `drive_file_id = "local:<md5>"`, file disimpan di `media/incoming/<id>.<ext>` seperti hasil unduhan Drive | Langkah analisis/render tidak perlu diubah; dedup tetap lewat checksum |
| Dependensi baru | `jinja2`, `python-multipart` | Dibutuhkan FastAPI untuk template dan upload |

## Tahapan

Setiap tahap: kode + tes, `ruff` dan `pytest` hijau, commit terpisah, push, cek CI.

| Tahap | Isi | Kriteria selesai |
| --- | --- | --- |
| 0. Perbaikan logika | Caption TikTok/Shopee tanpa link (produk lewat keranjang, link di caption tidak bisa diklik dan berisiko melanggar aturan postingan shoppable); judul API masih "Sebar" | Tes caption per platform |
| 1. Fondasi | Paket `affiliate/web/`: layout, CSS, login/logout, halaman Ringkasan (jumlah video per status) | Tanpa login → diarahkan ke login; password salah ditolak; password kosong = 404 |
| 2. Produk | Daftar, tambah, ubah, hapus produk; impor CSV (memakai `sync_products`), ekspor CSV | Validasi SKU/harga sama dengan impor CSV; produk yang dipakai video tidak bisa dihapus |
| 3. Upload | Seret video, pilih 1–5 produk dari daftar; file disimpan streaming (tidak dimuat ke RAM), md5 dihitung, video duplikat ditolak; pipeline langsung jalan | Upload video yang sama dua kali → ditolak; arsip Drive melewati video lokal |
| 4. Antrian | Semua video dengan status, langkah terakhir, error terakhir; refresh otomatis; tombol "Coba lagi" untuk video gagal | Video gagal bisa diulang dari langkah yang gagal |
| 5. Review | Putar render per platform, baca rencana edit dan caption; Setujui / Tolak dengan alasan | Hasil sama dengan tombol Telegram; versi kedaluwarsa ditolak |
| 6. Paket unggah | Per video dan platform: unduh video & cover, salin caption sekali klik, daftar produk keranjang + link, tombol "Sudah diunggah" | Status `completed` saat semua platform ditandai |
| 7. Penutup | README/SETUP diperbarui, uji manual di browser (Playwright), review kode menyeluruh | Semua halaman dicek di layar lebar dan HP |

## Perbaikan logika yang ditemukan selama pengerjaan

| Prioritas | Masalah | Perbaikan |
| --- | --- | --- |
| High | Folder paket dinamai SKU saja, padahal versi rencana edit selalu mulai dari v1 per video. Video kedua untuk produk yang sama menimpa `v1.mp4` milik video pertama | Folder paket menjadi `<ID>-<SKU>` |
| High | Caption TikTok/Shopee berisi link produk, padahal produk ditautkan lewat keranjang dan link di caption tidak bisa diklik | Link hanya di caption YouTube/Instagram; TikTok/Shopee tetap mendapat hashtag pengungkapan |
| Medium | Status "Selesai" berarti paket sudah dibuat, bukan sudah diunggah, sehingga video yang belum diunggah terlihat selesai | Dashboard menghitung "Siap unggah" dari platform yang belum ditandai diunggah |
| Medium | Setelah disetujui, paket baru dibuat oleh jadwal 5 menit | Ekspor paket langsung dijalankan setelah persetujuan (Telegram maupun web); jadwal tetap sebagai cadangan |
| Medium | Port API di Docker terbuka ke semua jaringan | Diikat ke `127.0.0.1` |
| Low | Link produk di CSV tidak divalidasi | Hanya `http(s)://`, maksimal 500 karakter; nama produk maksimal 200 karakter |

## Audit keamanan dan kerapian (2026-12-23)

| Prioritas | Temuan | Perbaikan |
| --- | --- | --- |
| High | starlette, Pillow, cryptography, dan python-dotenv punya CVE yang diketahui | FastAPI 0.168.4 / starlette 1.11.2, Pillow 13, cryptography 51, python-dotenv 1.2.4; venv lokal pindah ke Python 3.11 seperti Docker dan CI |
| Medium | Script tak terpakai membaca `DATABASE_URL` produksi proyek lain | Dihapus |
| Medium | Sesi login 30 hari dan tidak bisa dicabut | 7 hari, ditandatangani dengan `SESSION_SECRET` + password; ganti salah satunya untuk mengeluarkan semua sesi. Cookie `Secure` saat HTTPS |
| Medium | Halaman Upload menampilkan semua produk sebagai checkbox, batas 4 produk baru dicek setelah video terkirim | Pilihan dengan pencarian, saran hari ini di atas, produk stok habis di bawah, batas dicek di browser |
| Low | `/docs` dan `/openapi.json` terbuka, tanpa header keamanan | Dimatikan; CSP, X-Frame-Options, nosniff, Referrer-Policy |
| Low | Kredensial database tertulis di kode dan compose | Default tanpa kredensial; compose memakai `POSTGRES_PASSWORD` dari `.env` |
| Low | Video gagal menahan produk dari rekomendasi selama 14 hari | Video gagal diabaikan |
| Low | Kode mati dan tidak rapi (`parse_sku`, konstanta Instagram, `except: pass`, MD5 tanpa tanda) | Dibersihkan |

## Di luar cakupan

- Multi-user dan hak akses berbeda.
- Mengunggah langsung ke TikTok/Shopee dari dashboard (tidak ada API resmi untuk affiliate; tetap manual).
- Deploy ke internet. Jika nanti dibutuhkan dari HP, gunakan tunnel privat (Tailscale) daripada membuka port.

## Temuan riset

| Temuan | Dampak ke proyek |
| --- | --- |
| Postingan shoppable TikTok harus menampilkan produk yang ditautkan secara akurat, tanpa link/CTA keluar TikTok Shop, dan tanpa klaim berlebihan | Tahap 0: link dihapus dari caption TikTok/Shopee. Prompt sudah melarang klaim berlebihan |
| Video dengan link produk melewati review tambahan sebelum keranjang muncul | Dicantumkan sebagai catatan di halaman paket unggah |
| Panduan TikTok Shop menyarankan hook dalam 3 detik pertama | Prompt sudah meminta hook di awal; tidak perlu perubahan |
| WhisperX (faster-whisper + wav2vec2 alignment) memberi timestamp kata lebih presisi daripada faster-whisper saja | Kandidat peningkatan karaoke dan jump cut. Ditunda: menambah PyTorch besar; evaluasi setelah uji video asli |
| Batas caption dan durasi Shopee Video / TikTok affiliate Indonesia tidak dipublikasikan jelas | Batas tetap di `config/` agar mudah diubah; cek Seller/Creator Center sebelum produksi |

## Referensi repo

| Repo | Kegunaan | Keputusan |
| --- | --- | --- |
| [WyattBlue/auto-editor](https://github.com/WyattBlue/auto-editor) | Pemotong jeda/silence otomatis | Pembanding hasil jump cut; tidak dipakai sebagai dependensi karena pemotongan sudah berbasis transkrip |
| [m-bain/whisperX](https://github.com/m-bain/whisperX) | Timestamp kata presisi | Kandidat peningkatan (lihat di atas) |
| [jianfch/stable-ts](https://github.com/jianfch/stable-ts) | Penyesuaian timestamp kata berbasis VAD, bisa memakai faster-whisper | Alternatif WhisperX yang lebih ringan |
| [volfpeter/fastapi-htmx-tailwind-example](https://github.com/volfpeter/fastapi-htmx-tailwind-example) | Contoh dashboard FastAPI + Jinja | Referensi struktur template |
| fasthx-admin (PyPI) | Admin panel FastAPI siap pakai | Tidak dipakai: generik (CRUD tabel), alur review dan paket tetap harus dibuat sendiri |

Kesimpulan: pipeline inti sudah cukup lengkap. Repo di atas berguna sebagai pembanding atau peningkatan kualitas, bukan pengganti.
