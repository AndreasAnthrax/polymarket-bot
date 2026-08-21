#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Read optimizer output (trades.json) and write a short Discord-friendly summary to scan_summary.txt.
# @jarvis-warning: Field names (profit, cluster, trade, markets_scanned) are GUESSED from the Jarvis handoff note — if optimizer.py writes different keys, edit the KEY constants below. Do not change the output FILE PATH (scan_summary.txt) or the cron wrapper will break.
# @jarvis-why: Prior scan.sh asked Jarvis to "interpret" the run. That is non-deterministic. This script replaces interpretation with a fixed-shape file the cron layer announces verbatim.
# @jarvis-next: 2026-05-03 fix — build_summary() now reads scan_last_run.txt for markets/clusters when trades.json is `[]`. Previously the SUMMARY FILE always showed "unknown" while STDOUT (compact) showed live numbers. After next 8am cron run, verify scan_summary.txt shows real counts (e.g. "Markets scanned: 204", not "unknown").
# @jarvis-verify: python3 ~/code/polymarket-bot/scan_summary.py && cat ~/code/polymarket-bot/scan_summary.txt

"""
Produces $BOT_DIR/scan_summary.txt — short, deterministic, Discord-ready.

Resolution order for input:
  1. trades.json            (optimizer output, if present)
  2. scan_last_run.txt      (fallback: include last ~40 lines if no trades.json)

Output shape:
  Polymarket morning scan — <timestamp ET-ish>

  Status: OK | ALERT | ERROR
  Markets scanned: <n or unknown>
  Opportunities found: <n>

  (if ALERT, each opportunity as a short block)
"""

from __future__ import annotations

import json
import os
import re
import sys
from datetime import datetime
from pathlib import Path

BOT_DIR = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
TRADES_PATH = BOT_DIR / "trades.json"
RUN_OUT_PATH = BOT_DIR / "scan_last_run.txt"
SUMMARY_PATH = BOT_DIR / "scan_summary.txt"

# If optimizer.py writes different keys, edit these.
KEY_OPPORTUNITIES = "opportunities"   # list of dicts (legacy dict-shape output)
KEY_MARKETS_SCANNED = "markets_scanned"
KEY_CLUSTERS = "clusters"
# Per-opportunity keys — MUST match the dicts optimizer.py emits in trades.json.
# SCHEMA FIX (Claude, 2026-05-28): these were "expected_profit"/"cluster"/"trade",
# which the optimizer never wrote — the per-opp detail block rendered
# "unknown"/"?"/blank. The optimizer emits net_profit_pct, net_profit_per_$100,
# type, cluster_size, legs_traded, questions[], trades[]. (Never bit production
# because opportunities have been 0; latent until a real opp appears.)
KEY_NET_PCT = "net_profit_pct"
KEY_NET_PER_100 = "net_profit_per_$100"
KEY_TYPE = "type"
KEY_QUESTIONS = "questions"


def load_run_out_text() -> str:
    if not RUN_OUT_PATH.exists():
        return ""
    try:
        return RUN_OUT_PATH.read_text()
    except Exception:
        return ""


def extract_run_metrics(run_out_text: str) -> dict:
    metrics = {
        "live_markets": "unknown",
        "priced_markets": "unknown",
        "constraint_clusters": "unknown",
    }

    patterns = {
        "live_markets": r"Loaded\s+(\d+)\s+markets",
        "priced_markets": r"(\d+)\s+markets with live prices",
        "constraint_clusters": r"(\d+)\s+mutex clusters",
    }

    for key, pattern in patterns.items():
        matches = re.findall(pattern, run_out_text)
        if matches:
            metrics[key] = matches[-1]

    return metrics


def normalize_data(data) -> tuple[list, str, str]:
    if data is None:
        return [], "unknown", "unknown"
    if isinstance(data, list):
        return data, "unknown", "unknown"
    if isinstance(data, dict):
        return data.get(KEY_OPPORTUNITIES, []) or [], data.get(KEY_MARKETS_SCANNED, "unknown"), data.get(KEY_CLUSTERS, "unknown")
    return [], "unknown", "unknown"


def build_compact_summary(data, run_out_text: str) -> str:
    opps, markets, clusters = normalize_data(data)
    metrics = extract_run_metrics(run_out_text)
    live_markets = metrics["live_markets"]
    priced_markets = markets if markets != "unknown" else metrics["priced_markets"]
    constraint_clusters = clusters if clusters != "unknown" else metrics["constraint_clusters"]

    lines = [
        f"Scanned {live_markets} live markets; optimizer used {priced_markets} priced markets across {constraint_clusters} constraint clusters.",
        f"Found {len(opps)} arb opportunities above threshold.",
    ]

    if opps:
        top = opps[0] if isinstance(opps[0], dict) else {}
        arb_type = top.get("type", "ARB")
        net_pct = top.get("net_profit_pct", "?")
        net_dollars = top.get("net_profit_per_$100", "?")
        lines.append(f"Top signal: {arb_type} at {net_pct}% net (${net_dollars} per $100 deployed).")
    else:
        lines.append("Threshold is net profit >3% after 2% fees, so nothing worth paper-trading this run.")

    return "\n".join(lines)


def fmt_timestamp() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def load_trades() -> dict | None:
    if not TRADES_PATH.exists():
        return None
    try:
        with TRADES_PATH.open("r") as f:
            return json.load(f)
    except Exception as e:
        print(f"[scan_summary] trades.json unreadable: {e}", file=sys.stderr)
        return None


def build_summary(data) -> str:
    """
    data may be: None, a dict, or a list. Jarvis flagged that optimizer.py
    may write trades.json as a bare list of opportunity dicts — calling
    .get() on a list crashes, so normalize first.
    """
    ts = fmt_timestamp()

    # Always read the run output once — used as a fallback when trades.json is
    # an empty list (no opportunities) and therefore lacks markets_scanned/clusters.
    run_out_text = load_run_out_text()
    metrics = extract_run_metrics(run_out_text)

    if data is None:
        # No trades.json — emit OK with metrics from scan_last_run.txt; include a tail of the run log for context.
        tail = ""
        if run_out_text:
            try:
                tail = "\n".join(run_out_text.splitlines()[-10:])
            except Exception:
                tail = ""
        body = [
            f"Polymarket morning scan — {ts}",
            "",
            "Status: OK",
            f"Markets scanned: {metrics['priced_markets']}",
            f"Constraint clusters: {metrics['constraint_clusters']}",
            "Opportunities found: 0",
            "",
            "No trades.json written by optimizer (or unreadable). Nothing to report.",
        ]
        if tail:
            body += ["", "Last run tail:", "```", tail, "```"]
        return "\n".join(body)

    opps, markets, clusters = normalize_data(data)

    # Fallback: when trades.json is `[]`, normalize_data returns "unknown" for
    # markets/clusters. Use scan_last_run.txt parsed metrics instead.
    priced_markets = markets if markets != "unknown" else metrics["priced_markets"]
    constraint_clusters = clusters if clusters != "unknown" else metrics["constraint_clusters"]

    status = "ALERT" if opps else "OK"
    body = [
        f"Polymarket morning scan — {ts}",
        "",
        f"Status: {status}",
        f"Markets scanned: {priced_markets}",
        f"Constraint clusters: {constraint_clusters}",
        f"Opportunities found: {len(opps)}",
    ]

    if not opps:
        body += ["", "No arb opportunities above threshold right now."]
        return "\n".join(body)

    body += [""]
    for i, opp in enumerate(opps, start=1):
        if not isinstance(opp, dict):
            # Bare value (string, list, etc.) — render as-is instead of crashing.
            body += [f"Opportunity {i}", f"- {opp!r}", ""]
            continue
        arb_type = opp.get(KEY_TYPE, "ARB")
        net_pct = opp.get(KEY_NET_PCT, "?")
        net_100 = opp.get(KEY_NET_PER_100, "?")
        legs = opp.get("legs_traded", "?")
        csize = opp.get("cluster_size", "?")
        questions = opp.get(KEY_QUESTIONS, []) or []
        body += [
            f"Opportunity {i} [{arb_type}]",
            f"- Net profit: {net_pct}% (${net_100} per $100 deployed)",
            f"- Legs traded: {legs} of {csize}-market cluster",
        ]
        if questions:
            body.append("- Markets:")
            body += [f"    • {q}" for q in questions]
        body += [""]
    return "\n".join(body).rstrip() + "\n"


def main() -> int:
    data = load_trades()
    summary = build_summary(data)
    SUMMARY_PATH.write_text(summary)
    print(build_compact_summary(data, load_run_out_text()))
    print(f"[scan_summary] wrote {SUMMARY_PATH} ({len(summary)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
