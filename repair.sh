#!/bin/bash
# repair.sh — one-shot scheduler cleanup + smoke test
# ====================================================
# BUILT BY: Claude (Anthropic) — May 2026
# PURPOSE:  Sort out the cron/launchd mess for the Polymarket scan, then
#           prove the optimizer no longer times out.
#
# RUN ONCE: bash ~/code/polymarket-bot/repair.sh
#
# Idempotent — safe to re-run. Does NOT delete data, only:
#   - moves stale launchd plists (those that still point at
#     ~/Documents/polymarket-bot/) to <plist>.disabled-YYYYMMDD
#   - rewrites the crontab entry so it definitely points at
#     ~/code/polymarket-bot/scan.sh at 8:00 AM daily
#   - runs prune_db.py + optimizer.py and reports per-step timing
#
# Nothing here writes to GitHub, sends Discord messages, or moves money.

set -uo pipefail  # NOT -e: we want to continue past missing files/plists

BOT_DIR="$HOME/code/polymarket-bot"
LAUNCH_AGENTS="$HOME/Library/LaunchAgents"
PYTHON="/opt/homebrew/bin/python3.11"
TODAY=$(date +%Y%m%d)

hr() { printf '%.0s─' {1..60}; echo; }

echo
hr
echo "Polymarket scan — scheduler repair"
echo "When: $(date '+%Y-%m-%d %H:%M:%S')"
echo "Where: $BOT_DIR"
hr

# ── 1. Show current state ─────────────────────────────────────────────────
echo
echo "[1/6] Current crontab entries mentioning polymarket / scan.sh:"
if crontab -l 2>/dev/null | grep -E '(polymarket|scan\.sh)' ; then
    :
else
    echo "  (none)"
fi

echo
echo "[2/6] LaunchAgents matching *polymarket*:"
shopt -s nullglob
PLISTS=("$LAUNCH_AGENTS"/*polymarket*.plist)
if [ ${#PLISTS[@]} -eq 0 ]; then
    echo "  (no polymarket plists in $LAUNCH_AGENTS)"
else
    for p in "${PLISTS[@]}"; do echo "  - $p"; done
fi
shopt -u nullglob

# ── 2. Quarantine any plist still pointing at the old Documents/ path ─────
echo
echo "[3/6] Quarantining stale plists (those that reference Documents/polymarket-bot)..."
shopt -s nullglob
moved=0
for plist in "$LAUNCH_AGENTS"/*polymarket*.plist; do
    if grep -q "Documents/polymarket-bot" "$plist" 2>/dev/null; then
        label=$(/usr/libexec/PlistBuddy -c "Print :Label" "$plist" 2>/dev/null || basename "$plist" .plist)
        echo "  → unloading $label"
        launchctl unload "$plist" 2>/dev/null || true
        mv "$plist" "${plist}.disabled-${TODAY}"
        echo "  → moved to ${plist}.disabled-${TODAY}"
        moved=$((moved+1))
    else
        echo "  → keeping $plist (no Documents/ reference)"
    fi
done
shopt -u nullglob
echo "  Quarantined: $moved plist(s)."

# ── 3. Reinstall the crontab entry (one source of truth) ──────────────────
echo
echo "[4/6] (Re-)installing crontab: 0 8 * * * $BOT_DIR/scan.sh"
(crontab -l 2>/dev/null | grep -v 'polymarket-bot/scan.sh'; echo "0 8 * * * $BOT_DIR/scan.sh") | crontab -
echo "  New crontab:"
crontab -l | sed 's/^/    /'

# ── 4. Smoke test: prune + optimizer ──────────────────────────────────────
echo
echo "[5/6] Smoke test — prune_db.py:"
if [ -x "$PYTHON" ]; then
    start=$(date +%s)
    "$PYTHON" "$BOT_DIR/prune_db.py" || echo "  (prune_db.py failed — investigate before relying on cron)"
    echo "  → prune_db.py finished in $(( $(date +%s) - start ))s"
else
    echo "  → SKIP: python3.11 not at $PYTHON"
fi

echo
echo "[6/6] Smoke test — optimizer.py (60s wall budget, just to prove it runs fast now):"
if [ -x "$PYTHON" ]; then
    start=$(date +%s)
    timeout 60s "$PYTHON" "$BOT_DIR/optimizer.py" 2>&1 | tail -15
    rc=${PIPESTATUS[0]}
    elapsed=$(( $(date +%s) - start ))
    if [ "$rc" -eq 0 ]; then
        echo "  → optimizer.py finished in ${elapsed}s (rc=0). Fix confirmed."
    elif [ "$rc" -eq 124 ]; then
        echo "  → optimizer.py STILL timed out after ${elapsed}s. Investigate DB size + indexes."
    else
        echo "  → optimizer.py exited rc=$rc in ${elapsed}s. Check the tail above."
    fi
else
    echo "  → SKIP: python3.11 not at $PYTHON"
fi

echo
hr
echo "Repair complete."
echo "Next scheduled run: tomorrow 8:00 AM (cron)."
echo "To force a run right now: bash $BOT_DIR/scan.sh"
hr
echo
