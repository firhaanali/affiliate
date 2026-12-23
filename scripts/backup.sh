#!/usr/bin/env bash
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
KEEP_DAYS=${KEEP_DAYS:-14}
mkdir -p backups
chmod 700 backups
file="backups/affiliate-$(date +%Y%m%d-%H%M).dump"
if [ "${1:-docker}" = local ]; then
  eval "$(.venv/bin/python -c '
import shlex
from sqlalchemy.engine import make_url
from config.settings import settings
u = make_url(settings.database_url)
for k, v in (("PGHOST", u.host), ("PGPORT", u.port), ("PGUSER", u.username), ("PGPASSWORD", u.password), ("PGDATABASE", u.database)):
    if v is not None:
        print(f"export {k}={shlex.quote(str(v))}")
' 2>/dev/null)"
  pg_dump -Fc > "$file.part"
else
  docker compose exec -T db pg_dump -U affiliate -d affiliate -Fc > "$file.part"
fi
mv "$file.part" "$file"
find backups -name 'affiliate-*.dump' -mtime +"$KEEP_DAYS" -delete
echo "$(date '+%F %T') $file"
