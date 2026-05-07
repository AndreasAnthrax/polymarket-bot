#!/bin/bash
# Install launchd plists for continuous bots + cron for daily analysis.
# Idempotent: safe to re-run; existing entries get replaced cleanly.
set -e

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
LOG_DIR="$HOME/Library/Logs/polymarket-latency-bot"

PLISTS=(
    "com.andy.polymarket-latency.plist"
    "com.andy.polymarket-whale.plist"
)

echo "==> Polymarket Latency Bot — schedule installer"
echo "    repo:    $REPO_DIR"
echo "    plists:  $LAUNCH_AGENTS"
echo "    logs:    $LOG_DIR"
echo

# 1. Sanity check — venv must exist or the bots won't start.
if [ ! -x "$REPO_DIR/.venv/bin/python" ]; then
    echo "✗ No venv at $REPO_DIR/.venv — create one and install requirements first:"
    echo "    cd $REPO_DIR"
    echo "    python3 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt"
    exit 1
fi

# 2. Create log + report dirs.
mkdir -p "$LOG_DIR"
mkdir -p "$REPO_DIR/reports"

# 3. Make scripts executable.
chmod +x "$REPO_DIR/daily_analyze.sh"

# 4. Copy plists, unload first to clear any prior version, then load.
mkdir -p "$LAUNCH_AGENTS"
for plist in "${PLISTS[@]}"; do
    src="$REPO_DIR/launchd/$plist"
    dst="$LAUNCH_AGENTS/$plist"
    if [ ! -f "$src" ]; then
        echo "✗ Missing plist source: $src"
        exit 1
    fi
    cp "$src" "$dst"
    # `launchctl unload` returns nonzero if not loaded; that's fine.
    launchctl unload "$dst" 2>/dev/null || true
    launchctl load "$dst"
    echo "  ✓ loaded: $plist"
done

# 5. Add cron entry for daily analysis. Idempotent via grep -v then append.
CRON_MARKER="$REPO_DIR/daily_analyze.sh"
CRON_LINE="0 8 * * * cd $REPO_DIR && $REPO_DIR/daily_analyze.sh >> $LOG_DIR/cron.log 2>&1"
NEW_CRONTAB=$( { crontab -l 2>/dev/null | grep -v "$CRON_MARKER" ; echo "$CRON_LINE" ; } )
echo "$NEW_CRONTAB" | crontab -
echo "  ✓ cron entry installed (8am daily): $CRON_LINE"

echo
echo "==> Installed."
echo "    Status check:    launchctl list | grep polymarket"
echo "    Latency log:     tail -f $LOG_DIR/latency.out.log"
echo "    Whale log:       tail -f $LOG_DIR/whale.out.log"
echo "    Stop everything: $REPO_DIR/uninstall_schedule.sh"
echo
echo "    macOS caveat: if the cron job doesn't run at 8am, grant Full Disk Access"
echo "    to /usr/sbin/cron in System Settings → Privacy & Security → Full Disk Access."
echo "    (launchd plists do NOT need this — the cron entry is the only thing affected.)"
