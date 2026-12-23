#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
ROOT="$(pwd)"
AGENTS="$HOME/Library/LaunchAgents"
SERVICES="com.affiliate.services"
BACKUP="com.affiliate.backup"

plist() {
  local label=$1 schedule=$2; shift 2
  local args=""
  for a in "$@"; do args+="<string>$a</string>"; done
  cat > "$AGENTS/$label.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$label</string>
  <key>ProgramArguments</key><array>$args</array>
  <key>WorkingDirectory</key><string>$ROOT</string>
  <key>EnvironmentVariables</key>
  <dict><key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string></dict>
  $schedule
  <key>StandardOutPath</key><string>$ROOT/logs/$label.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/$label.log</string>
</dict>
</plist>
PLIST
  launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$AGENTS/$label.plist"
}

case "${1:-}" in
  on)
    mkdir -p "$AGENTS" logs
    plist "$SERVICES" "<key>RunAtLoad</key><true/><key>AbandonProcessGroup</key><true/><key>StartInterval</key><integer>600</integer>" \
      /bin/bash "$ROOT/scripts/run.sh" start
    plist "$BACKUP" "<key>StartCalendarInterval</key><dict><key>Hour</key><integer>3</integer><key>Minute</key><integer>15</integer></dict>" \
      /bin/bash "$ROOT/scripts/backup.sh" local
    echo "autostart: on (services start at login and restart within 10 minutes; database backup daily at 03:15)"
    ;;
  off)
    for label in "$SERVICES" "$BACKUP"; do
      launchctl bootout "gui/$(id -u)/$label" 2>/dev/null || true
      rm -f "$AGENTS/$label.plist"
    done
    echo "autostart: off"
    ;;
  *) echo "usage: scripts/autostart.sh on|off"; exit 1 ;;
esac
