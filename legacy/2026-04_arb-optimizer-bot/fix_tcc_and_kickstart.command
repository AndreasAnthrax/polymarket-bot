#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: One-shot fix for the 8 AM cron failing silently because
#   macOS TCC blocks the launchd-spawned /bin/bash from reading ~/Documents.
#   1. Opens System Settings → Privacy & Security → Full Disk Access
#   2. Tells you exactly what to add (/bin/bash via Cmd+Shift+G)
#   3. Waits for you to confirm
#   4. Reloads the launchd agent and kickstarts a test run
#   5. Tails the logs so you can see scan.sh actually running
# @jarvis-warning: Granting FDA to /bin/bash gives ANY bash script invoked by
#   launchd/cron full-disk read access. That's the intended behavior here, but
#   keep it in mind — don't grant FDA to bash on a machine you don't fully trust.
# @jarvis-verify: After this completes, `tail -f ~/Documents/polymarket-bot/scan.log`
#   should show a fresh "Polymarket scan start" line within ~10s of kickstart.

set -uo pipefail

LABEL="com.andy.polymarket-scan"
DOMAIN="gui/$(id -u)"
BOT_DIR="$HOME/Documents/polymarket-bot"

cat <<'BANNER'
========================================================
Polymarket cron — TCC repair (Full Disk Access for bash)
========================================================

Diagnosis:
  Your launchd job IS firing every morning at 8:00 AM.
  But macOS TCC blocks /bin/bash from reading anything in
  ~/Documents when launchd spawns it without Full Disk
  Access. The error in launchd.stderr.log is:

    /bin/bash: scan.sh: Operation not permitted

Fix:
  Grant Full Disk Access to /bin/bash (one-time).

What this script does:
  1. Opens System Settings to the Full Disk Access pane.
  2. You add /bin/bash to the list (steps below).
  3. Press Return back here, and I'll reload the launchd
     agent and kickstart a real run so we can verify.

========================================================
BANNER

echo
echo "Opening System Settings → Privacy & Security → Full Disk Access..."
open "x-apple.systempreferences:com.apple.preference.security?Privacy_AllFiles"
sleep 2

cat <<'STEPS'

In the Full Disk Access pane:
  1. Click the lock at the bottom-left if it's locked, and authenticate
     (Touch ID or admin password).
  2. Click the "+" button to add a new app.
  3. In the file picker that appears, press:    Cmd + Shift + G
  4. Type:                                       /bin/bash
     and press Return.
  5. Click "Open" — /bin/bash is now added to the list.
  6. Make sure the toggle next to /bin/bash is GREEN/ON.

When that's done, come back here and press Return.

STEPS

read -r -p "Press Return when /bin/bash is toggled ON in Full Disk Access... " _

echo
echo "=== Reloading launchd agent ==="
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
if [[ -f "$PLIST" ]]; then
    /bin/launchctl bootout "${DOMAIN}/${LABEL}" 2>&1 || echo "(bootout: was not loaded — fine)"
    /bin/launchctl bootstrap "${DOMAIN}" "$PLIST" 2>&1 && echo "bootstrap: OK" || echo "bootstrap: FAILED — check plist syntax"
    /bin/launchctl enable "${DOMAIN}/${LABEL}" 2>&1 || true
else
    echo "WARNING: $PLIST not found. Run recover_today.sh first to install the plist, then re-run this script."
    exit 1
fi

echo
echo "=== Kickstart test run ==="
/bin/launchctl kickstart -k "${DOMAIN}/${LABEL}" 2>&1 && echo "kickstart: OK" || echo "kickstart: FAILED"

echo
echo "=== Waiting 8s, then tailing logs ==="
sleep 8
echo
echo "--- launchd.stderr.log (last 10 lines) ---"
/usr/bin/tail -n 10 "$BOT_DIR/launchd.stderr.log" 2>/dev/null || echo "(no stderr — that's good!)"
echo
echo "--- scan.log (last 15 lines) ---"
/usr/bin/tail -n 15 "$BOT_DIR/scan.log" 2>/dev/null || echo "(no scan.log yet)"
echo
echo "--- scan_last_run.txt header ---"
/usr/bin/head -n 5 "$BOT_DIR/scan_last_run.txt" 2>/dev/null || echo "(no scan_last_run.txt yet)"

cat <<'OUTRO'

========================================================
What success looks like:
  • launchd.stderr.log: NO new "Operation not permitted" lines.
  • scan.log: a fresh "Polymarket scan start: <today>" line.
  • scan_last_run.txt: today's date in the header within ~5 min
    (collector runs for 5 minutes, then optimizer + summary).

If you still see "Operation not permitted":
  • Re-check the FDA pane — the toggle next to /bin/bash MUST be ON
    (not just listed). The list shows greyed-out apps too.
  • Some macOS releases require a logout/login after granting FDA
    for the change to apply to launchd-spawned processes.

Tomorrow's 8:00 AM run will now actually fire. ✅
========================================================
OUTRO
