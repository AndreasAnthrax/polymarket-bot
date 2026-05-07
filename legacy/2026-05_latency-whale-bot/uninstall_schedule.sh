#!/bin/bash
# Remove launchd plists + cron entry. Leaves logs and reports in place.
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"

PLISTS=(
    "com.andy.polymarket-latency.plist"
    "com.andy.polymarket-whale.plist"
)

echo "==> Polymarket Latency Bot — schedule uninstaller"

# 1. Unload + remove plists.
for plist in "${PLISTS[@]}"; do
    dst="$LAUNCH_AGENTS/$plist"
    if [ -f "$dst" ]; then
        launchctl unload "$dst" 2>/dev/null || true
        rm "$dst"
        echo "  ✓ removed: $plist"
    else
        echo "  - not present: $plist"
    fi
done

# 2. Remove cron entry by filter.
CRON_MARKER="$REPO_DIR/daily_analyze.sh"
if crontab -l 2>/dev/null | grep -q "$CRON_MARKER"; then
    NEW_CRONTAB=$(crontab -l 2>/dev/null | grep -v "$CRON_MARKER")
    if [ -z "$NEW_CRONTAB" ]; then
        crontab -r 2>/dev/null || true
    else
        echo "$NEW_CRONTAB" | crontab -
    fi
    echo "  ✓ cron entry removed"
else
    echo "  - no cron entry found"
fi

echo
echo "==> Stopped. Logs and reports preserved at:"
echo "    $HOME/Library/Logs/polymarket-latency-bot/"
echo "    $REPO_DIR/reports/"
