#!/bin/bash
# @jarvis-status: stable
# @jarvis-purpose: One-shot recovery for the missed 2026-05-08 8am Polymarket scan.
#   Diagnoses launchd state, backs up + patches the plist with absolute paths if it
#   contains tildes (the most common reason a launchd agent silently no-ops), reloads
#   the agent, ensures scan.sh is +x, and force-runs today's scan via kickstart.
#   Idempotent. Safe to re-run.
#
# Usage:
#   bash ~/Documents/polymarket-bot/recover_today.sh
set -uo pipefail

LABEL="com.andy.polymarket-scan"
PLIST="$HOME/Library/LaunchAgents/${LABEL}.plist"
BOT_DIR="$HOME/Documents/polymarket-bot"
SCAN_SH="$BOT_DIR/scan.sh"
STAMP="20260508"
BACKUP="${PLIST}.bak.${STAMP}"
UID_NUM="$(id -u)"
DOMAIN="gui/${UID_NUM}"

ABS_BOT_DIR="/Users/$(whoami)/Documents/polymarket-bot"
ABS_SCAN_SH="${ABS_BOT_DIR}/scan.sh"
ABS_STDOUT="${ABS_BOT_DIR}/launchd.stdout.log"
ABS_STDERR="${ABS_BOT_DIR}/launchd.stderr.log"

hr() { printf '\n=== %s ===\n' "$1"; }

hr "1. Pre-state: launchctl print"
/bin/launchctl print "${DOMAIN}/${LABEL}" 2>&1 | head -40 || true

hr "2. Pre-state: plist contents"
if [[ -f "$PLIST" ]]; then
  /bin/cat "$PLIST"
else
  echo "MISSING: $PLIST"
fi

hr "3. Pre-state: file modes"
/bin/ls -la "$PLIST" 2>&1 || true
/bin/ls -la "$SCAN_SH" 2>&1 || true

hr "4. Pre-state: today's logs"
echo "--- scan.log (tail 5):"
/usr/bin/tail -n 5 "$BOT_DIR/scan.log" 2>/dev/null || echo "(empty/missing)"
echo "--- launchd.stdout.log (tail 5):"
/usr/bin/tail -n 5 "$BOT_DIR/launchd.stdout.log" 2>/dev/null || echo "(empty/missing)"
echo "--- launchd.stderr.log (tail 5):"
/usr/bin/tail -n 5 "$BOT_DIR/launchd.stderr.log" 2>/dev/null || echo "(empty/missing)"
echo "--- scan_last_run.txt:"
/bin/cat "$BOT_DIR/scan_last_run.txt" 2>/dev/null || echo "(empty/missing)"

hr "5. Diagnose"
NEEDS_PATCH=0
REASONS=()

if [[ ! -f "$PLIST" ]]; then
  REASONS+=("plist file missing")
  NEEDS_PATCH=1
else
  if /usr/bin/grep -q '~' "$PLIST"; then
    REASONS+=("plist contains tilde (~) — launchd does not expand tildes")
    NEEDS_PATCH=1
  fi
  if ! /usr/bin/grep -q 'StartCalendarInterval' "$PLIST"; then
    REASONS+=("plist missing StartCalendarInterval")
    NEEDS_PATCH=1
  fi
  if ! /usr/bin/grep -qE '<string>(/Users/|/bin/|/usr/)' "$PLIST"; then
    REASONS+=("plist appears to use non-absolute paths")
    NEEDS_PATCH=1
  fi
fi

if [[ ! -x "$SCAN_SH" ]]; then
  REASONS+=("scan.sh not executable — chmod +x needed")
fi

if /bin/launchctl print "${DOMAIN}/${LABEL}" 2>&1 | /usr/bin/grep -q "Could not find service"; then
  REASONS+=("agent not loaded into ${DOMAIN}")
fi

if [[ ${#REASONS[@]} -eq 0 ]]; then
  echo "No obvious config issue detected. Will still rebootstrap + kickstart."
else
  printf 'Findings:\n'
  for r in "${REASONS[@]}"; do printf '  - %s\n' "$r"; done
fi

hr "6. Backup + patch plist (if needed)"
if [[ -f "$PLIST" && ! -f "$BACKUP" ]]; then
  /bin/cp -p "$PLIST" "$BACKUP"
  echo "Backup: $BACKUP"
fi

if [[ $NEEDS_PATCH -eq 1 || ! -f "$PLIST" ]]; then
  echo "Writing known-good plist with absolute paths..."
  /usr/bin/install -d -m 755 "$HOME/Library/LaunchAgents"
  /bin/cat > "$PLIST" <<PLIST_EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>${LABEL}</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/bash</string>
        <string>${ABS_SCAN_SH}</string>
    </array>
    <key>WorkingDirectory</key>
    <string>${ABS_BOT_DIR}</string>
    <key>StartCalendarInterval</key>
    <dict>
        <key>Hour</key>
        <integer>8</integer>
        <key>Minute</key>
        <integer>0</integer>
    </dict>
    <key>StandardOutPath</key>
    <string>${ABS_STDOUT}</string>
    <key>StandardErrorPath</key>
    <string>${ABS_STDERR}</string>
    <key>RunAtLoad</key>
    <false/>
    <key>EnvironmentVariables</key>
    <dict>
        <key>PATH</key>
        <string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    </dict>
</dict>
</plist>
PLIST_EOF
  /bin/chmod 644 "$PLIST"
  echo "Patched."
else
  echo "Plist looks OK; not rewriting."
fi

hr "7. Ensure scan.sh +x"
/bin/chmod +x "$SCAN_SH" && echo "chmod +x $SCAN_SH"
/bin/ls -la "$SCAN_SH"

hr "8. Validate plist syntax"
/usr/bin/plutil -lint "$PLIST" || echo "WARNING: plutil lint failed"

hr "9. Reload agent (bootout + bootstrap)"
/bin/launchctl bootout "${DOMAIN}/${LABEL}" 2>&1 || echo "(bootout: not loaded — fine)"
/bin/launchctl bootstrap "${DOMAIN}" "$PLIST" 2>&1 && echo "bootstrap: OK" || echo "bootstrap: FAILED"
/bin/launchctl enable "${DOMAIN}/${LABEL}" 2>&1 || true

hr "10. Verify"
/bin/launchctl print "${DOMAIN}/${LABEL}" 2>&1 | /usr/bin/head -40

hr "11. Force-run today's scan (kickstart)"
/bin/launchctl kickstart -k "${DOMAIN}/${LABEL}" 2>&1 && echo "kickstart: OK" || echo "kickstart: FAILED"

hr "12. Wait 8s, peek at logs"
sleep 8
echo "--- launchd.stderr.log (tail 10):"
/usr/bin/tail -n 10 "$BOT_DIR/launchd.stderr.log" 2>/dev/null || echo "(empty/missing)"
echo "--- launchd.stdout.log (tail 10):"
/usr/bin/tail -n 10 "$BOT_DIR/launchd.stdout.log" 2>/dev/null || echo "(empty/missing)"
echo "--- scan.log (tail 10):"
/usr/bin/tail -n 10 "$BOT_DIR/scan.log" 2>/dev/null || echo "(empty/missing)"
echo "--- scan_last_run.txt:"
/bin/cat "$BOT_DIR/scan_last_run.txt" 2>/dev/null || echo "(empty/missing)"

hr "DONE"
echo "If 'kickstart: OK' and scan.log is being written, scan is running (~5min)."
echo "Tomorrow's 8am fire is now scheduled via the patched plist."
