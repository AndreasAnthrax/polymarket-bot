#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Run a desk lane deterministically and post its brief to Discord — with NO agent
#   in the path. Shared wrapper: `poly_lane_run.sh <lane> <channel> <artifact> <timeout> -- cmd...`
# @jarvis-why: 2026-08-21. LP-reward and crypto-toxicity were openclaw agent-relay crons that
#   exec'd a script and asked the agent to echo the brief back. Both reported `status: ok` for a
#   full day while their artifacts sat exactly 24h stale — the previous day's run was the last one
#   that actually wrote. Neither script is slow or broken: lp_brief.py finishes in 13s against its
#   120s budget, calibrate_toxicity.py exits 0 in the exact cron form from a foreign cwd. `ok` only
#   ever meant "the agent replied". Same class as the JARVIS empty response and smart_money's
#   `nohup … & disown`. Never put an agent turn in the path of deterministic script output.
# @jarvis-warning: This wrapper ENFORCES the invariant PolyDesk's CronArtifact only detects: the
#   artifact's mtime must ADVANCE across the run. If it does not, the lane posts an explicit
#   failure line rather than reposting yesterday's brief — silently re-announcing stale output is
#   how this failure hid for a day. Posts on every run (these briefs are never "quiet"), so unlike
#   poly_alert_post.sh there is no QUIET gate.
# @jarvis-verify: bash ~/code/polymarket-bot/poly_lane_run.sh lp 1510838211302391860 lp_brief.txt 120 --dry-run -- \
#                   env LP_BRIEF_BUDGET_SECONDS=75 /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/lp_brief.py
set -uo pipefail

LANE="${1:?usage: poly_lane_run.sh <lane> <channel> <artifact> <timeout_s> [--dry-run] -- cmd...}"
CH="${2:?missing channel id}"
ART_NAME="${3:?missing artifact filename}"
TMO="${4:?missing timeout seconds}"
shift 4
DRY=0; [ "${1:-}" = "--dry-run" ] && { DRY=1; shift; }
[ "${1:-}" = "--" ] && shift

BOT="$HOME/code/polymarket-bot"
ART="$BOT/$ART_NAME"
LOG="$BOT/${LANE}_lane.runlog"
STAMP=$(date '+%Y-%m-%d %H:%M:%S')

echo "=== ${LANE} lane: $STAMP ===" >> "$LOG"

# mtime BEFORE — the whole point. 0 when absent so a first-ever write still counts as advancing.
before=0; [ -f "$ART" ] && before=$(stat -f %m "$ART")

if ! timeout "${TMO}s" "$@" >>"$LOG" 2>&1; then
  echo "  command FAILED or timed out after ${TMO}s" >> "$LOG"
fi

after=0; [ -f "$ART" ] && after=$(stat -f %m "$ART")

BODY=$(mktemp -t polylane); trap 'rm -f "$BODY"' EXIT
if [ "$after" -gt "$before" ] && [ -s "$ART" ]; then
  cat "$ART" > "$BODY"
  echo "  artifact advanced ($(( after - before ))s newer), $(wc -c < "$ART" | tr -d ' ') bytes" >> "$LOG"
else
  # Stale or empty. Say so — do NOT repost the old brief as if it were today's.
  printf '⚠️ %s lane produced no new output at %s — %s did not advance (last written %s). Script ran but wrote nothing; check %s.\n' \
    "$LANE" "$STAMP" "$ART_NAME" \
    "$([ "$after" -gt 0 ] && date -r "$after" '+%Y-%m-%d %H:%M' || echo 'never')" \
    "$LOG" > "$BODY"
  echo "  ARTIFACT DID NOT ADVANCE — posting failure notice" >> "$LOG"
fi

if [ "$DRY" = "1" ]; then
  echo "--- dry-run, not posting ---"; cat "$BODY"
  echo "  dry-run (no post)" >> "$LOG"; echo "=== done: $(date '+%H:%M:%S') ===" >> "$LOG"; exit 0
fi

SHIM="$HOME/.openclaw/mcp/discord_shim"
PY="$SHIM/.venv/bin/python"; [ -x "$PY" ] || PY="python3"
"$PY" -c "import sys; sys.path.insert(0,'$SHIM'); import server as S; print(S._req('POST','/channels/$CH/messages',{'content': open('$BODY').read()[:1900]}))" \
  >> "$LOG" 2>&1 || echo "  POST FAILED" >> "$LOG"
echo "=== done: $(date '+%H:%M:%S') ===" >> "$LOG"
