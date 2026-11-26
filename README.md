# Affiliate

Video pipeline for an affiliate review account. Raw product videos are picked up from Google Drive, transcribed, given an edit plan per platform, rendered with FFmpeg, approved on Telegram, then published to YouTube Shorts and Instagram Reels or exported as ready-to-upload packs for TikTok and Shopee Video.

Every caption ends with the affiliate disclosure from `config/brand.yaml` and the product's affiliate link from the `products` table.

Specification: [docs/PRD-AFFILIATE.md](docs/PRD-AFFILIATE.md). Setup: [docs/SETUP.md](docs/SETUP.md).

## Run locally

```bash
python3.11 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
createdb affiliate && alembic upgrade head
python -m sebar.assets_sync
scripts/run.sh start
```

Keep `DRY_RUN=true` until a real-account test is planned. Health check: `GET http://localhost:8000/health`.
