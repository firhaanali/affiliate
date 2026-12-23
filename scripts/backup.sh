#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
KEEP_DAYS=${KEEP_DAYS:-14}
mkdir -p backups
file="backups/affiliate-$(date +%Y%m%d-%H%M).dump"
docker compose exec -T db pg_dump -U affiliate -d affiliate -Fc > "$file.part"
mv "$file.part" "$file"
find backups -name 'affiliate-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "$file"
