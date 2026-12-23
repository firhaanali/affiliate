# Panduan Setup Affiliate (untuk pemilik)

Kerjakan dari Tahap 1 ke bawah. Centang kotak setiap selesai. Semua nilai rahasia ditulis di file `.env` (bukan di kode, dan tidak masuk git).

Mulai dengan menyalin contoh file pengaturan:

```
cp .env.example .env
```

---

## Tahap 1: Bot Telegram (tempat Anda menyetujui video)

- [ ] **1.1 Buat bot**
  1. Buka Telegram, cari **@BotFather**.
  2. Kirim `/newbot`, lalu jawab pertanyaannya (nama dan username bot).
  3. BotFather membalas dengan token, bentuknya `123456789:AAH...`.
  4. Isi di `.env`: `TELEGRAM_BOT_TOKEN=<token itu>`

- [ ] **1.2 Ambil chat ID orang yang boleh menyetujui**
  1. Orang tersebut chat **@userinfobot**. Bot membalas angka `Id`.
  2. Orang tersebut juga harus membuka bot Anda dan menekan **Start**. Kalau tidak, bot tidak bisa mengirim pesan.
  3. Isi di `.env` (pisah koma kalau lebih dari satu): `TELEGRAM_APPROVER_CHAT_IDS=111111,222222`

- [ ] **1.3 Buat secret webhook** (lihat Tahap 6, nilai ini Anda buat sendiri)
  Isi di `.env`: `TELEGRAM_WEBHOOK_SECRET=<nilai acak>`

- [ ] **1.4 Pasang webhook** (kerjakan setelah server hidup, Tahap 7)
  Buka alamat ini di browser, ganti bagian dalam `< >`:
  ```
  https://api.telegram.org/bot<TOKEN>/setWebhook?url=https://<DOMAIN-ANDA>/telegram/webhook&secret_token=<WEBHOOK_SECRET>
  ```
  Alamat server harus **HTTPS** dan bisa diakses dari internet.

  **Belum punya domain?** Pakai mode polling: `python -m scripts.telegram_poll` (biarkan berjalan). Tombol Approve/Reject bekerja tanpa webhook. Jangan jalankan bersamaan dengan webhook.
  **Menyalakan semua proses lokal:** `scripts/run.sh start` (Redis, worker, beat, poller), `scripts/run.sh status`, `scripts/run.sh stop`.

---

## Tahap 2: Google Drive (video masuk otomatis)

Setiap 15 menit, folder `final` di Google Drive diperiksa. Video baru diunduh, produknya ditebak dari nama file, lalu diproses tanpa perlu membuka dashboard. Setelah selesai, file dipindah ke folder `done` atau `failed`.

- [ ] **2.1 Buat project Google Cloud**
  Buka console.cloud.google.com, buat project baru (misalnya `affiliate`).

- [ ] **2.2 Aktifkan Google Drive API**
  Menu **APIs & Services > Library**, cari **Google Drive API**, klik **Enable**.

- [ ] **2.3 Buat service account** (akun robot yang membaca Drive)
  1. Menu **IAM & Admin > Service Accounts > Create service account**, beri nama bebas, lewati langkah peran.
  2. Klik akunnya, tab **Keys > Add key > Create new key > JSON**.
  3. Simpan file yang terunduh sebagai `credentials/drive_service_account.json` di folder project.
  4. Di `.env`: `DRIVE_SERVICE_ACCOUNT_FILE=credentials/drive_service_account.json`.

- [ ] **2.4 Buat folder di Google Drive**
  Buat folder `final`, `done`, dan `failed`. Kalau perlu, buat juga `music` untuk video tanpa suara bicara (isi ID-nya di `DRIVE_MUSIC_FOLDER_ID`). Bagikan **setiap folder** ke email service account (ada di file JSON, baris `client_email`) dengan peran **Editor**.

- [ ] **2.5 Isi ID folder di `.env`**
  ID adalah bagian akhir alamat folder: `drive.google.com/drive/folders/`**`1AbCdEf...`**
  ```
  DRIVE_FINAL_FOLDER_ID=...
  DRIVE_DONE_FOLDER_ID=...
  DRIVE_FAILED_FOLDER_ID=...
  DRIVE_PRE_EDITED=true
  ```
  `DRIVE_PRE_EDITED=true` (bawaan) berarti video di Drive sudah Anda edit, jadi teks, musik, dan warnanya dibiarkan. Isi `false` kalau yang diunggah video mentah.

- [ ] **2.6 Beri nama file sesuai produk**
  Nama produk di nama file cukup, misalnya `Refi set rock.mp4` → Refi One Set. SKU juga bisa: `REFI.mp4`, atau `REFI+LUNA.mp4` untuk dua produk. Kalau produknya tidak dikenali, video menunggu di dashboard dengan pertanyaan **Which product is in this video?** dan ikut tercantum di email harian.

- [ ] **2.7 Nyalakan otomatis saat login Mac**
  ```
  scripts/autostart.sh on
  ```
  Layanan menyala sendiri setiap Anda login ke Mac, dan dinyalakan lagi dalam 10 menit kalau ada yang mati. Database juga di-backup setiap hari pukul 03:15 ke folder `backups/` (14 hari terakhir disimpan; kalau Mac sedang sleep, backup jalan saat Mac bangun). Matikan dengan `scripts/autostart.sh off`. Video hanya diproses saat Mac tidak sleep; agar tetap jalan saat layar mati, aktifkan **Prevent automatic sleeping when the display is off** di System Settings > Battery > Options (saat dicolok charger).

---

## Tahap 3: YouTube

- [ ] **3.1 Buat OAuth client**
  1. Di Google Cloud: **APIs & Services > Credentials > Create credentials > OAuth client ID**.
  2. Jenis aplikasi: **Desktop app**.
  3. Catat Client ID dan Client Secret. Isi di `.env`:
     ```
     YOUTUBE_CLIENT_ID=...
     YOUTUBE_CLIENT_SECRET=...
     ```
  4. Kalau diminta mengatur layar persetujuan (OAuth consent screen), isi seadanya, lalu tambahkan email Anda sebagai **test user**.

- [ ] **3.2 Ambil refresh token**
  1. Jalankan: `python -m scripts.youtube_oauth`
  2. Browser terbuka. Login dengan akun Google **yang memiliki channel YouTube brand** (bukan akun pemilik project Cloud, kalau berbeda), lalu izinkan. Selama OAuth berstatus Testing, tambahkan akun itu sebagai Test user.
  3. Script mencetak token. Isi di `.env`: `YOUTUBE_REFRESH_TOKEN=...`

- [ ] **3.3 Ajukan audit YouTube API**
  Sebelum diaudit, semua video yang diunggah lewat API dikunci **private** oleh YouTube. Cari formulir **YouTube API Services Audit** di dokumentasi YouTube Data API, lalu ajukan. Selama menunggu, biarkan `YOUTUBE_PRIVACY=private`.

---

## Tahap 4: Anthropic (otak yang menulis caption)

- [ ] **4.1 Kunci API**
  console.anthropic.com > **API Keys > Create Key**.
  Isi di `.env`: `ANTHROPIC_API_KEY=sk-ant-...`

- [ ] **4.2 Harga model** (dipakai untuk menghitung biaya per video)
  Buka halaman harga resmi Anthropic untuk model yang ada di `CLAUDE_MODEL`. Isi harga **USD per 1 juta token**:
  ```
  LLM_INPUT_USD_PER_MTOK=...
  LLM_OUTPUT_USD_PER_MTOK=...
  ```

---

## Tahap 5: Instagram (boleh dikerjakan paralel, persetujuan Meta lama)

- [ ] **5.1** Ubah akun Instagram brand menjadi **Business** atau **Creator** (Pengaturan > Jenis akun).
- [ ] **5.2** Buka developers.facebook.com, buat app baru. App baru hanya mendapat jalur **Unified login** (kasus penggunaan "Kelola pesan & konten di Instagram"); "API setup with Instagram login" tidak tersedia.
- [ ] **5.3** Di Pengaturan bisnis (business.facebook.com/settings): pastikan akun Instagram dan Halaman Facebook yang terhubung ada di portofolio, buat **pengguna sistem** (Admin) `affiliate-uploader`, tambahkan aset app, akun Instagram, dan Halaman (kontrol penuh), lalu **Buat token** dengan kedaluwarsa **Tidak pernah** dan izin `instagram_basic`, `instagram_content_publish`.
- [ ] **5.4** Isi token di `.env` (jangan dibagikan):
  ```
  INSTAGRAM_ACCESS_TOKEN=...
  ```
- [ ] **5.5 Hubungkan akun**
  Jalankan `python -m scripts.instagram_connect` (atau beri ID akun Instagram sebagai argumen). Token tersimpan terenkripsi dan tidak perlu diperpanjang. Script dan publisher memakai `graph.facebook.com`; keduanya baru diuji dengan data tiruan, belum dengan Meta asli.

---

## Tahap 6: Nilai yang Anda buat sendiri

Nilai-nilai ini tidak diambil dari layanan mana pun. Buat di terminal, lalu salin hasilnya ke `.env`.

- [ ] **6.1 `TOKEN_ENCRYPTION_KEY`** (mengunci token Instagram di database)
  ```
  python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
  ```
  **Simpan salinannya di password manager.** Kalau hilang, token yang sudah tersimpan tidak bisa dibuka lagi.

- [ ] **6.2 `STATUS_TOKEN`** (kata sandi untuk melihat halaman status)
  ```
  python -c "import secrets; print(secrets.token_urlsafe(32))"
  ```

- [ ] **6.3 `TELEGRAM_WEBHOOK_SECRET`** (mencegah klik tombol dipalsukan)
  Perintah sama dengan 6.2. Jalankan lagi dan gunakan hasil yang **berbeda** dari `STATUS_TOKEN`.

- [ ] **6.4 `DASHBOARD_PASSWORD`** (password dashboard web)
  Perintah sama dengan 6.2, atau password panjang buatan sendiri. Kosongkan untuk mematikan dashboard.

- [ ] **6.5 `SESSION_SECRET`** (kunci sesi login dashboard)
  Perintah sama dengan 6.2. Login berlaku 7 hari; ganti nilai ini (atau password dashboard) untuk mengeluarkan semua perangkat yang sedang login.

- [ ] **6.6 `CATALOG_API_URL`** (alamat backend D'Busana)
  Alamat backend sales-etl tanpa `/` di akhir. Produk diambil dari katalog publiknya (`/catalog/products`, tanpa login) setiap pagi pukul 05.30; kalau Telegram aktif, saran video hari ini dikirim pukul 07.00 dan lewat tombol **Sinkron sekarang**. Kosongkan kalau semua produk diisi manual.

---

## Tahap 7: Aset brand

Semua file ini ditaruh di folder `assets/` di proyek.

- [ ] **7.1 Font**
  - Fungsi: huruf untuk teks di video (hook, nama dan harga produk, subtitle).
  - Unduh **Roboto Bold** dari fonts.google.com/specimen/Roboto (gratis, lisensi terbuka).
  - Taruh di `assets/fonts/Roboto-Bold.ttf`.
  - Kalau brand punya font sendiri, ganti baris `font:` di `config/brand.yaml`.

- [ ] **7.2 Logo**
  - Fungsi: watermark brand di video.
  - Minta file PNG **transparan** (tanpa latar putih) dari desainer, lebar minimal 500 px.
  - Taruh di `assets/templates/logo.png`.

- [ ] **7.3 LUT (filter warna)**
  - Bawaan repo: `assets/luts/neutral.cube`, LUT identity yang tidak mengubah warna, supaya warna produk di video review tetap asli.
  - Kalau ingin gaya warna sendiri, ganti isi file itu dengan LUT **.cube** lain (lisensi komersial) dan jalankan `python -m affiliate.assets_sync`. Nama file tetap `neutral.cube`, atau ubah `lut.name` di `config/brand.yaml`.

- [ ] **7.4 Musik (tidak perlu disiapkan)**
  Semua video dirender **tanpa musik latar**. Lagu yang sedang tren dipilih sendiri di aplikasi TikTok, Shopee, Instagram, atau YouTube saat mengunggah, karena musik berlisensi bebas biasanya hanya backsound. Paket tiap video berisi saran gaya lagu.
  Musik di `assets/music/<mood>/` hanya dipakai kalau `AUTO_PUBLISH=true`, dan hanya untuk YouTube dan Instagram.

- [ ] **7.6 Daftarkan semua aset ke sistem**
  ```
  python -m affiliate.assets_sync
  ```
  Jalankan lagi setiap kali menambah atau menghapus file di `assets/`.

---

## Tahap 8: Data produk dan jam tayang

- [ ] **8.1 Katalog produk**
  Paling mudah lewat dashboard: menu **Produk** > **Tambah produk**, atau **Impor CSV**. Cara lewat terminal:
  1. Salin `data/products.example.csv` menjadi `data/products.csv`.
  2. Isi SKU, nama, harga (angka rupiah), dan link afiliasi di kolom `product_url`. Nama dan harga di video selalu diambil dari sini. Kosongkan harga kalau harganya sering berubah: video dan caption lalu hanya menampilkan nama produk.
  3. Jalankan: `python -m affiliate.products.sync`

- [ ] **8.2 Nama file video** (hanya untuk video dari Drive; upload lewat dashboard memilih produk dari daftar)
  Nama file di Drive harus `SKU.mp4`, misalnya `DEMO-SHOE-001.mp4` (huruf besar/kecil tidak berpengaruh). Kalau satu video mereview beberapa produk, gabungkan SKU-nya dengan `+`, misalnya `SEPATU-01+KAOSKAKI-02.mp4` (maksimal 5). SKU pertama adalah produk utama yang nama dan harganya tampil di video; semua produk masuk ke caption dan daftar keranjang kuning. Setiap SKU harus ada di katalog, kalau tidak video berhenti dengan error.

- [ ] **8.3 Jam tayang** (hanya kalau `AUTO_PUBLISH=true`)
  Buka `config/peak_times.yaml`. Ganti angka contoh dengan jam ramai penonton asli:
  - YouTube: YouTube Studio > Analytics > Audience.
  - Instagram: Insights > Audience > Most active times.
  Isi terpisah untuk hari kerja dan akhir pekan. Sistem mengunggah 60 menit sebelum jam itu.

---

## Tahap 9: Server (VPS) dan uji nyata

Server membuat proses jalan terus walau Mac mati: video diproses, penjualan disinkron setiap pagi, dan email pengingat terkirim. Dashboard dibuka lewat Tailscale (jaringan privat), jadi tidak ada port yang terbuka ke internet.

- [ ] **9.1 Sewa server**
  Hetzner Cloud paket **4 vCPU, 8 GB RAM** (ditagih per jam dengan batas bulanan, tanpa kontrak; cek harga terbaru di hetzner.com). 4 GB RAM cukup untuk 1 video sekaligus, tapi 8 GB lebih aman untuk Whisper ditambah FFmpeg. Pilih Ubuntu 24.04, lokasi Singapore, dan pasang SSH key Anda.

- [ ] **9.2 Pasang Docker dan Tailscale di server**
  ```
  ssh root@IP-SERVER
  curl -fsSL https://get.docker.com | sh
  curl -fsSL https://tailscale.com/install.sh | sh
  tailscale up
  ufw allow OpenSSH && ufw enable
  ```
  Buka link yang muncul dari `tailscale up` untuk login, lalu pasang aplikasi Tailscale di Mac dan HP dengan akun yang sama.

- [ ] **9.3 Ambil kode dan isi `.env`**
  ```
  git clone https://github.com/firhaanali/affiliate.git /opt/affiliate
  cd /opt/affiliate && cp .env.example .env && nano .env
  ```
  Salin nilai dari `.env` di Mac, lalu:
  - `POSTGRES_PASSWORD`: buat baru dengan `openssl rand -hex 24`.
  - `WEB_PORT=8000`.
  - Kosongkan `TELEGRAM_BOT_TOKEN` kalau tidak memakai Telegram; pengingat dikirim lewat email (langkah 9.6).
  - `DASHBOARD_URL`: alamat dari langkah 9.5, dipakai untuk link di email.

- [ ] **9.4 Jalankan**
  ```
  docker compose up -d --build
  docker compose ps
  ```
  Service `migrate` jalan sekali (migrasi database dan aset), lalu `api`, `worker-heavy`, `worker-light`, `beat`, dan `watchdog` menyala dan otomatis hidup lagi setelah server restart. Model Whisper diunduh sekali (sekitar 3 menit) ke volume `whisper-models`.

- [ ] **9.5 Buka dashboard lewat Tailscale**
  ```
  tailscale serve --bg 8000
  tailscale serve status
  ```
  Perintah kedua menampilkan alamat seperti `https://nama-server.nama-tailnet.ts.net`. Buka di Mac atau HP yang sudah masuk Tailscale. Isi alamat itu ke `DASHBOARD_URL`, lalu `docker compose up -d`.

- [ ] **9.6 Email pengingat**
  Pakai Gmail: aktifkan verifikasi 2 langkah, buat **App Password** di myaccount.google.com/apppasswords, lalu isi `SMTP_HOST=smtp.gmail.com`, `SMTP_PORT=587`, `SMTP_USER` (alamat Gmail), `SMTP_PASSWORD` (App Password), dan `EMAIL_TO` (boleh lebih dari satu, pisahkan dengan koma). Setiap pagi pukul 07.00 terkirim satu email: video yang perlu direview, siap diunggah, atau gagal, serta saran produk yang perlu dibuat videonya. Tidak ada email kalau tidak ada apa-apa. Setiap Senin terkirim laporan mingguan beserta dampak penjualan tiap video.

- [ ] **9.6b Peringatan kesehatan dan pembersihan file**
  Layanan `watchdog` memeriksa setiap 5 menit apakah penjadwal dan worker masih jalan, dan apakah sisa ruang disk tinggal kurang dari 10 GB. Kalau ada masalah, satu email peringatan terkirim (diulang paling sering sehari sekali), lalu satu email lagi saat masalahnya beres. Setiap pukul 04.00, file video asli dan file mp4 dari video yang sudah selesai lebih dari `MEDIA_RETENTION_DAYS` hari (bawaan 30) dihapus; cover, caption, dan riwayatnya tetap ada. Isi `MEDIA_RETENTION_DAYS=0` untuk menyimpan semuanya.

- [ ] **9.7 Penjualan dari D'Busana**
  Buat akun dengan peran **viewer** di aplikasi sales D'Busana, lalu isi `SALES_API_USER` dan `SALES_API_PASSWORD`. Penjualan per produk disinkron setiap pagi pukul 05.45 untuk grafik di halaman produk, tabel "Sales after upload" di halaman video, dan saran video harian.

- [ ] **9.8 Pindahkan data dari Mac** (sekali, lewati kalau mulai dari kosong)
  Di Mac, hentikan layanan lalu kirim database dan file video:
  ```
  scripts/run.sh stop
  pg_dump -Fc affiliate > affiliate.dump
  scp affiliate.dump root@IP-SERVER:/opt/affiliate/
  rsync -a --progress media/ root@IP-SERVER:/tmp/media/
  ```
  Di server:
  ```
  cd /opt/affiliate
  docker compose stop api worker-heavy worker-light beat
  docker compose exec -T db pg_restore -U affiliate -d affiliate --clean --if-exists --no-owner < affiliate.dump
  docker compose cp /tmp/media/. api:/app/media/
  docker compose up -d
  ```

- [ ] **9.9 Backup harian**
  `scripts/backup.sh` menyimpan database ke `backups/` dan menghapus salinan yang lebih dari 14 hari. Di Mac tanpa Docker, pakai `scripts/backup.sh local` (sudah otomatis lewat `scripts/autostart.sh on`). Jadwalkan lewat `crontab -e`:
  ```
  15 3 * * * /opt/affiliate/scripts/backup.sh >> /opt/affiliate/backups/backup.log 2>&1
  ```
  Aktifkan juga **Backups** di panel Hetzner (+20% harga) supaya seluruh server, termasuk file video, ikut tersimpan.

- [ ] **9.10 Update aplikasi**
  ```
  cd /opt/affiliate && git pull && docker compose up -d --build
  ```

- [ ] **9.11 Uji nyata pertama** (hanya kalau `AUTO_PUBLISH=true`)
  Pastikan `YOUTUBE_PRIVACY=private`, unggah satu video, ubah `DRY_RUN=false`, restart, setujui, lalu cek di YouTube Studio. Jangan ubah `DRY_RUN=false` sebelum Tahap 1 sampai 8 selesai.

---

## Urutan paling cepat

Tahap 1, 2, 3, dan 4 dulu. Tahap 5 (Instagram) dikerjakan paralel karena persetujuan Meta lama. Tahap 6, 7, dan 8 bisa dikerjakan kapan saja sebelum Tahap 9.

## Dashboard web

Semua pekerjaan harian bisa dilakukan dari browser di laptop yang menjalankan layanan. Telegram tetap mengirim notifikasi dan tombol persetujuan; keduanya memakai data yang sama, jadi keputusan di satu tempat langsung berlaku di tempat lain.

1. Isi `DASHBOARD_PASSWORD` dan `SESSION_SECRET` (langkah 6.4 dan 6.5), lalu jalankan `scripts/run.sh start` (atau `docker compose up -d`).
2. Buka `http://localhost:8000` dan masuk dengan password tersebut. Kalau port 8000 dipakai aplikasi lain, isi `WEB_PORT` di `.env` (misalnya `8100`) lalu buka port itu.

Telegram dan Google Drive boleh dikosongkan: tanpa keduanya, video diunggah lewat menu **Upload** dan semua review serta paket ada di dashboard. Cek dengan `python -m scripts.preflight`.

| Menu | Kegunaan |
| --- | --- |
| Ringkasan | Tiga produk yang disarankan dibuat videonya hari ini (dari penjualan 90 hari, stok, diskon, dan produk yang belum atau lama tidak dibuat video), lalu jumlah video yang perlu direview, siap diunggah, sedang diproses, gagal, dan selesai |
| Antrian | Semua video dan statusnya. Video gagal punya tombol **Proses ulang** yang melanjutkan dari langkah yang gagal |
| Upload | Unggah video mentah (sampai 4 GB) dan pilih produknya dari daftar. Video yang sama tidak diproses dua kali |
| Produk | Produk D'Busana tersinkron otomatis lengkap dengan harga kini, stok, terjual 90 hari, foto, dan link TikTok serta Shopee; datanya diubah di toko, bukan di sini. Video tidak menampilkan harga produk D'Busana karena harga promo sering berubah. Produk di luar D'Busana bisa ditambah manual atau lewat CSV |
| Review | Putar hasil render tiap platform, lalu **Setujui** atau **Tolak** dengan catatan untuk AI |
| Paket unggah | Unduh video dan cover, salin caption sekali klik, salin link produk keranjang, lalu **Tandai sudah diunggah** |

Dashboard hanya mendengarkan `127.0.0.1`, jadi tidak bisa dibuka dari perangkat lain. Kalau perlu dibuka dari HP, gunakan tunnel privat seperti Tailscale; jangan membuka port ke internet.

## Paket unggah manual
Edit otomatis: LLM memilih bagian terbaik dan membuang take yang salah atau kalimat yang diulang. Jeda diam 0,45 sampai 3 detik dipendekkan jadi 0,3 detik, dan kata pengisi seperti "eee" ikut terbuang. Diam lebih dari 3 detik dibiarkan karena biasanya itu demo produk tanpa bicara. Kalau ada bagian yang masih kurang pas, tolak lewat Telegram dan tulis bagian mana yang dibuang. Subtitle tampil per kata ala CapCut (kata yang sedang diucapkan berwarna kuning); isi `karaoke: false` di bagian `subtitle` pada `config/brand.yaml` untuk kembali ke subtitle per kalimat.

Bawaan `AUTO_PUBLISH=false`: setiap platform (YouTube Shorts, Instagram Reels, TikTok, Shopee Video) mendapat paket untuk diunggah sendiri, supaya kamu bisa memilih lagu tren dan menautkan produk di aplikasi. Setelah video disetujui di Telegram, paket dikirim ke Telegram dan disimpan di `media/<platform>_ready/<ID>-<SKU>/` (ID = nomor video, supaya video kedua untuk produk yang sama tidak menimpa yang pertama) berisi `vN.mp4` (sudah diedit, tanpa musik), `vN_cover.jpg` (frame paling tajam dengan teks hook, pakai sebagai cover saat unggah), dan `vN.txt`:
- `JUDUL` (YouTube saja)
- `CAPTION (salin semua)`: caption, pengungkapan afiliasi, dan hashtag. Link afiliasi hanya ada di caption YouTube dan Instagram; di TikTok dan Shopee produk ditautkan lewat keranjang
- `SARAN GAYA LAGU`: pilih lagunya di aplikasi
- `PRODUK DI KERANJANG KUNING` (TikTok, Shopee) atau `PRODUK YANG DITAUTKAN` (YouTube, Instagram): nama, harga, SKU, dan link produk

Setelah diunggah, tekan **✅ Sudah diunggah** di pesan paketnya. Laporan mingguan menghitungnya sebagai terposting.

Menolak video: tekan **❌ Tolak**, lalu balas pesan dari bot dengan alasannya (misalnya "hook kurang kuat, potong bagian awal"). Rencana edit baru dibuat mengikuti alasan itu. Ketik `-` untuk menolak tanpa alasan.

Telegram hanya bisa mengirim video di bawah 49 MB. Supaya semua paket bisa diunduh dari HP, aktifkan salinan ke Google Drive:
1. Di Google Cloud Console, aktifkan **Google Drive API** di project yang sama dengan OAuth client (`YOUTUBE_CLIENT_ID/SECRET`).
2. Jalankan `python -m scripts.drive_oauth`, login dengan akun Google tempat paket akan disimpan, lalu salin `DRIVE_REFRESH_TOKEN=...` ke `.env`.
3. Paket akan muncul di folder **Affiliate siap unggah/<platform>/<ID>-<SKU>/** di Drive akun itu, dan link foldernya ikut dikirim di Telegram.

Izinnya `drive.file`: aplikasi hanya bisa melihat file yang ia buat sendiri, tidak bisa membaca isi Drive lainnya. Kalau OAuth client masih berstatus **Testing**, token kedaluwarsa setelah 7 hari. Ubah ke **In production** supaya tetap berlaku.

Video berstatus selesai setelah semua paketnya terkirim. Kalau nanti ingin YouTube dan Instagram diunggah otomatis lewat API, isi `AUTO_PUBLISH=true` (lagu tren tidak bisa ditambahkan lewat API).

## Uji upload sungguhan (hanya untuk `AUTO_PUBLISH=true`)
Satu perintah per platform, `.env` tetap `DRY_RUN=true`:
```
DRY_RUN=false python -m scripts.smoke_publish youtube video.mp4 --confirm-real-upload
DRY_RUN=false python -m scripts.smoke_publish instagram video.mp4 --confirm-real-upload --instagram-is-public
```
YouTube dipaksa privat (menolak jalan kalau `YOUTUBE_PRIVACY` bukan `private`). Reel Instagram langsung publik dan tidak bisa dihapus lewat API, hapus manual di aplikasi.
