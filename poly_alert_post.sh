#!/bin/bash
# @jarvis-status: experimental
# @jarvis-purpose: Deterministic ALERT-only Discord delivery for the quiet tripwire jobs. Posts a summary
#   file to a Discord channel via the discord_shim — but ONLY if its first line does NOT start with "QUIET".
#   On QUIET it exits silently (no message, no agent, no failure alert).
# @jarvis-why: The gateway agent-relay approach posts a "couldn't generate a response" FAILURE when an agent
#   returns empty text (verified 2026-05-31), so "agent stays silent on QUIET" actually spams the channel.
#   Posting straight from the wrapper via the shim is deterministic and truly silent on QUIET. This is the
#   one sanctioned exception to scan.sh's "no send in the script" rule — it is a single, deterministic,
#   ALERT-gated send (not a freeform interpret-and-post), and only fires on a real edge.
# @jarvis-verify: bash poly_alert_post.sh ~/code/polymarket-bot/crypto_taker_tripwire.txt <channel_id>
set -euo pipefail
SUMMARY="${1:?usage: poly_alert_post.sh <summary_file> <channel_id>}"
CH="${2:?missing channel id}"
[ -f "$SUMMARY" ] || exit 0
head -n1 "$SUMMARY" | grep -q '^QUIET' && exit 0   # QUIET → stay silent
SHIM="$HOME/.openclaw/mcp/discord_shim"
PY="$SHIM/.venv/bin/python"; [ -x "$PY" ] || PY="python3"
"$PY" -c "import sys; sys.path.insert(0,'$SHIM'); import server as S; print(S._req('POST','/channels/$CH/messages',{'content': open('$SUMMARY').read()[:1900]}))"
