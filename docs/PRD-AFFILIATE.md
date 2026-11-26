# PRD — Affiliate: Pipeline Konten Produk Afiliasi

Draf 1 · 2026-11-26 · Pemilik: Firhan · Basis kode: salinan Sebar (cabang `sebar`)

## Ringkasan

Pemilik membeli produk, merekam videonya sendiri, lalu menjadi afiliator. Ia tidak bisa mengedit seperti di CapCut. Sistem mengambil video mentah dari Google Drive, menyuruh LLM membuat rencana edit (potongan, hook, subtitle, hashtag), merendernya dengan FFmpeg, meminta persetujuan di Telegram, lalu mengunggah atau menyiapkan paket unggah ke tiap platform.

## Tujuan, non-tujuan, metrik

| Jenis | Isi |
| --- | --- |
| Tujuan | Pemilik cukup merekam dan menaruh video di Drive. Edit, caption, hashtag, dan jadwal diurus sistem |
| Tujuan | Tiap video hanya perlu satu persetujuan di Telegram |
| Non-tujuan | Membuat video dari nol dengan AI atau suara sintetis |
| Non-tujuan | Memilih lagu trending otomatis (tidak ada API, dipilih manual di aplikasi) |
| Non-tujuan | Mengelola banyak akun dalam satu instalasi (tiap akun = salinan sendiri) |
| Metrik | Waktu dari video masuk sampai paket siap kurang dari 30 menit |
| Metrik | Persetujuan tanpa revisi minimal 70% |
| Metrik | Nol video terunggah dua kali |

## Pengguna

| Pengguna | Kebutuhan |
| --- | --- |
| Pemilik (afiliator) | Menaruh video, menyetujui hasil, menambah lagu trending di TikTok |

## Perbedaan dari Sebar dbusana

| Hal | Sebar dbusana | Affiliate |
| --- | --- | --- |
| Produk | Milik sendiri, tabel `products` | Produk orang lain, tabel `products` berisi nama, tautan afiliasi, harga acuan |
| Caption | Ajakan beli di toko sendiri | Wajib ada pengungkapan afiliasi (misalnya "#afiliasi" atau "#ad") dan tautan afiliasi |
| Harga | Dari tabel, tidak dari LLM | Sama. Jangan menyebut harga kalau berubah-ubah (opsional per produk) |
| Platform | YouTube, Instagram, Shopee, TikTok | TikTok (paket manual), YouTube Shorts, Instagram Reels. Shopee opsional |
| Gaya | Brand rapi | Gaya review jujur: hook masalah, demo, kesimpulan |
| Aset | LUT dan musik brand | LUT netral, musik berlisensi, logo pribadi opsional |

## Kebutuhan fungsional

| ID | Kebutuhan | Prioritas |
| --- | --- | --- |
| F1 | Ingest video mentah dari folder Drive khusus affiliate | High |
| F2 | Transkrip Whisper dan rencana edit LLM per platform (sudah ada di Sebar) | High |
| F3 | Pengungkapan afiliasi otomatis di setiap caption, tidak bisa dimatikan oleh LLM | High |
| F4 | Tautan afiliasi dari tabel produk ditempel ke caption oleh kode, bukan LLM | High |
| F5 | Paket TikTok manual: video tanpa musik, caption, hashtag, saran gaya lagu | High |
| F6 | Persetujuan Telegram sebelum paket atau unggahan keluar | High |
| F7 | Jadwal unggah YouTube dan Instagram sesuai jam tayang akun | Medium |
| F8 | Laporan mingguan ringkas: video diproses, disetujui, ditolak | Low |
| F9 | Batas frekuensi (misalnya maksimal 2 video per hari per platform) | Medium |

## Kebutuhan non-fungsional

| Hal | Syarat |
| --- | --- |
| Keamanan | Rahasia hanya di `.env`, tidak ada token di log |
| Keandalan | Setiap langkah idempoten, gagal berarti diulang atau dilaporkan |
| Biaya | Satu panggilan LLM per video (plus satu perbaikan kalau tidak valid) |
| Terpisah | Database, Redis (nomor berbeda), bot Telegram atau chat berbeda, folder Drive berbeda dari dbusana |

## Pekerjaan teknis (di atas salinan Sebar)

| Tahap | Isi |
| --- | --- |
| 1 | Konfigurasi akun: `.env`, database, Redis DB lain, `brand.yaml`, `peak_times.yaml` |
| 2 | Kolom `affiliate_url` dan `disclosure` di `products`; kode memasukkannya ke caption |
| 3 | Prompt planner bergaya review jujur dan larangan klaim berlebihan |
| 4 | Hubungkan akun TikTok, YouTube, dan Instagram milik affiliate |
| 5 | Uji dry run lalu uji upload sungguhan |

## Risiko

| Risiko | Penanganan |
| --- | --- |
| Klaim produk yang tidak benar | Prompt melarang fakta di luar transkrip, persetujuan manual |
| Aturan pengungkapan afiliasi platform | Teks pengungkapan tetap di kode, tidak diserahkan ke LLM |
| Musik berhak cipta | Pustaka berlisensi, lagu TikTok dipilih manual di aplikasi |
| Akun dianggap spam | Batas frekuensi dan variasi konten |
| Perbaikan di Sebar dbusana tidak ikut | `git pull` dari folder asal secara berkala |

## Pertanyaan terbuka

| No | Pertanyaan |
| --- | --- |
| 1 | Niche dan nama akun affiliate |
| 2 | Program afiliasi mana (TikTok Shop, Shopee Affiliate, lainnya) dan format tautannya |
| 3 | Apakah Shopee Video dipakai di akun ini |
| 4 | Bot Telegram yang sama atau baru |
| 5 | Folder Drive dan tabel produk affiliate |
