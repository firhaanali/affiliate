# Affiliate

Video pipeline for an affiliate review account. Raw product videos are picked up from Google Drive, transcribed, given an edit plan per platform (best part, cut retakes, tightened pauses and filler words), rendered with FFmpeg without music, approved on Telegram, then exported as ready-to-upload packs for YouTube Shorts, Instagram Reels, TikTok and Shopee Video. Each pack has the caption, a music style suggestion, and the products to link in the cart. Set `AUTO_PUBLISH=true` to publish YouTube and Instagram through their APIs instead.

Every caption ends with the affiliate disclosure from `config/brand.yaml`. YouTube and Instagram captions also carry the product's affiliate link from the `products` table; TikTok and Shopee captions do not, because there the product is attached through the cart and caption links are not clickable.

Specification: [docs/PRD-AFFILIATE.md](docs/PRD-AFFILIATE.md). Setup: [docs/SETUP.md](docs/SETUP.md).

## Run locally

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
createdb affiliate && alembic upgrade head
python -m affiliate.assets_sync
scripts/run.sh start
```

Keep `DRY_RUN=true` until a real-account test is planned. Health check: `GET http://localhost:8000/health`.

## Dashboard

Set `DASHBOARD_PASSWORD` and `SESSION_SECRET` in `.env` and open `http://localhost:8000`. The home page suggests three products to film each day from D'Busana sales, stock and discounts. From the browser you can upload raw videos and pick their products, browse the product catalog synced every morning from the D'Busana catalog (`CATALOG_API_URL`, with CSV import for anything else), follow the queue and retry failed steps, review renders and approve or reject them with a note, and work through the upload packs: download the video and cover, copy the caption, copy the cart links, and mark each platform as uploaded. A daily email lists what needs review, what is ready to upload and what failed, plus the products to film; a weekly email adds how sales moved after each upload. Telegram is optional. The API binds to `127.0.0.1` only; on a server, open it through Tailscale (see docs/SETUP.md, step 9).
