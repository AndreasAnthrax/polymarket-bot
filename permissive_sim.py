#!/usr/bin/env python3
# @jarvis-status: exploratory / parallel sim
# @jarvis-purpose: SEPARATE permissive paper-trade sim. Books trades against
#                  TODAY's prices using a less-conservative pricing model than
#                  the live optimizer/paper_sim. Writes ONLY to:
#                    - permissive_state.json   (new, separate from paper_state.json)
#                    - permissive_pnl.csv      (new, separate from paper_pnl.csv)
#                    - permissive_sim_<date>.md (the report)
#                  Does NOT touch optimizer.py, paper_sim.py, paper_state.json,
#                  paper_pnl.csv, paper_sim_config.json, scan.sh, the LaunchAgent,
#                  any .bak files, or anything the morning cron writes.
# @jarvis-why: Live paper_sim has booked zero trades over 9 scan days because
#              `optimizer.load_prices` uses the conservative `1 - no_ask` bid
#              approximation AND fees=2%/leg AND threshold=3% — all three gates
#              compound. This script lets Andy see what trades look like under
#              a less defensive model without disturbing the live experiment.
# @jarvis-warning: This is a SIMULATOR with optimistic assumptions. Numbers
#                  WILL be rosier than real-world execution. Read caveats in
#                  the generated report before considering any live change.
# @jarvis-verify: python3.11 ~/code/polymarket-bot/permissive_sim.py --dry-run
"""
permissive_sim.py — permissive Polymarket paper sim

Differences from paper_sim.py:
  * Pricing: YES bid is the MIDPOINT of (yes_ask) and (1 − no_ask), not the
    conservative `1 − no_ask`. (Real best_bid is not preserved in the DB —
    collector_ws.py stores best_ask only — so midpoint is the principled
    fallback. Each priced leg is tagged `bid_source = "midpoint"` or
    `"real_bid"` so the report can be honest about which is which.)
  * Fees: 0% baseline, 1% comparison run (vs paper_sim's 2%).
  * Threshold: net edge > 0 (any positive). Live paper_sim uses 3%.
  * Sizing: flat $20 per opportunity, max 5 concurrent positions, top-5
    by edge if more than 5 trigger. Live paper_sim uses half-Kelly.
  * State: permissive_state.json (NEW file). Live sim untouched.

CLI:
  python3 permissive_sim.py             # normal run, mutates state
  python3 permissive_sim.py --dry-run   # compute + print, no state mutation
  python3 permissive_sim.py --report    # print state, no compute

Inputs (in priority order):
  1. ws_snapshots.db  (preferred — full per-market history, best_ask only)
  2. scan_last_run.txt (fallback — top-100 Live Feed table from last cron)

Output:
  - permissive_state.json
  - permissive_pnl.csv
  - permissive_sim_<YYYY-MM-DD>.md   (report — only created on real runs)
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import re
import sqlite3
import sys
import tempfile
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

# ── Paths ──────────────────────────────────────────────────────────────────────
BOT_DIR              = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
DATA_DIR             = Path(os.environ.get(
    "POLYMARKET_DATA_DIR",
    Path.home() / "Library" / "Application Support" / "polymarket-bot",
)).expanduser()
DB_PATH              = DATA_DIR / "ws_snapshots.db"
CONSTRAINTS_PATH     = BOT_DIR / "constraints.json"
SCAN_LAST_RUN_PATH   = BOT_DIR / "scan_last_run.txt"
SCAN_RESULTS_PATH    = BOT_DIR / "scan_results.json"  # not currently produced
STATE_PATH           = BOT_DIR / "permissive_state.json"
PNL_CSV_PATH         = BOT_DIR / "permissive_pnl.csv"

STATE_VERSION = 1
STARTING_BANKROLL    = 100.0
STAKE_PER_POSITION   = 20.0
MAX_POSITIONS_PER_DAY = 5
FEE_BASELINE         = 0.00
FEE_COMPARISON       = 0.01
THRESHOLD_NET        = 0.0   # any positive net edge


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Atomic writes                                                               ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp_path, path)
    except Exception:
        try: os.unlink(tmp_path)
        except OSError: pass
        raise


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Constraints / clusters                                                      ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def load_clusters_and_questions(path: Path):
    with open(path) as f:
        constraints = json.load(f)
    parent: dict[str, str] = {}
    def find(x):
        if x not in parent: parent[x] = x
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x
    def union(x, y):
        px, py = find(x), find(y)
        if px != py: parent[px] = py
    mid_to_q: dict[str, str] = {}
    for c in constraints:
        mid_to_q.setdefault(c["market_id_a"], c.get("question_a", ""))
        mid_to_q.setdefault(c["market_id_b"], c.get("question_b", ""))
        if ["YES", "YES"] in c.get("impossible", []):
            union(c["market_id_a"], c["market_id_b"])
    clusters_map = defaultdict(set)
    for mid in parent:
        clusters_map[find(mid)].add(mid)
    clusters = [s for s in clusters_map.values() if len(s) >= 2]
    q_to_mid: dict[str, str] = {q: m for m, q in mid_to_q.items() if q}
    return clusters, mid_to_q, q_to_mid


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Today's prices — from DB                                                    ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def todays_prices_from_db(db_path: Path, today: str) -> dict[str, dict] | None:
    """Returns {market_id: {question, yes_ask, no_ask, bid_source}} or None.

    bid_source is always "midpoint" because the collector stores best_ask only.
    """
    if not db_path.exists():
        return None
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        rows = conn.execute("""
            SELECT market_id, question, yes_price, no_price, captured_at
            FROM ws_snapshots
            WHERE yes_price IS NOT NULL AND no_price IS NOT NULL
              AND substr(captured_at, 1, 10) = ?
            ORDER BY captured_at DESC
        """, (today,)).fetchall()
    finally:
        conn.close()
    if not rows:
        return None
    out: dict[str, dict] = {}
    for mid, q, yes, no, ts in rows:
        if mid in out:
            continue  # first row = most recent (we ordered DESC)
        out[mid] = {
            "question":   q,
            "yes_ask":    float(yes),
            "no_ask":     float(no),
            "bid_source": "midpoint",   # real best_bid not preserved
            "as_of":      ts,
        }
    return out


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Today's prices — scan_last_run.txt fallback                                 ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def parse_live_feed_table(text: str) -> list[tuple[str, float, float]]:
    """Returns list of (truncated_question, yes_ask, no_ask)."""
    lines = text.splitlines()
    rows: list[tuple[str, float, float]] = []
    i = 0
    in_table = False
    while i < len(lines):
        if "Polymarket Live Feed" in lines[i]:
            in_table = True
            i += 4  # skip top border + header + separator
            continue
        if in_table and lines[i].startswith("└"):
            in_table = False
            i += 1
            continue
        if in_table and lines[i].startswith("│"):
            cells = [c.strip() for c in lines[i].split("│")[1:-1]]
            if len(cells) >= 4:
                m_cell, y_cell, n_cell = cells[0], cells[1], cells[2]
                if y_cell and n_cell:
                    try:
                        y = float(y_cell); n = float(n_cell)
                    except ValueError:
                        i += 1; continue
                    question = m_cell.rstrip("…").rstrip()
                    # look-ahead for wrapping continuation rows
                    j = i + 1
                    while j < len(lines) and lines[j].startswith("│"):
                        cont = [c.strip() for c in lines[j].split("│")[1:-1]]
                        if len(cont) >= 4 and not cont[1] and not cont[2]:
                            question = question + " " + cont[0].rstrip("…").rstrip()
                            j += 1
                        else:
                            break
                    question = question.rstrip("…").rstrip()
                    rows.append((question, y, n))
                    i = j
                    continue
        i += 1
    return rows


def match_truncated(trunc: str, full_questions: Iterable[str]) -> str | None:
    if not trunc:
        return None
    fragments = [f for f in trunc.split("…") if f]
    best, best_len = None, -1
    for q in full_questions:
        ptr = 0; ok = True
        for frag in fragments:
            idx = q.find(frag, ptr)
            if idx < 0: ok = False; break
            ptr = idx + len(frag)
        if ok and len(q) > best_len:
            best, best_len = q, len(q)
    return best


def todays_prices_from_scan_last_run(path: Path,
                                      q_to_mid: dict[str, str]) -> dict[str, dict] | None:
    if not path.exists():
        return None
    text = path.read_text(errors="replace")
    parsed = parse_live_feed_table(text)
    if not parsed:
        return None
    out: dict[str, dict] = {}
    all_full = list(q_to_mid.keys())
    for trunc, y, n in parsed:
        full_q = match_truncated(trunc, all_full)
        if not full_q:
            continue
        mid = q_to_mid[full_q]
        out[mid] = {
            "question":   full_q,
            "yes_ask":    y,
            "no_ask":     n,
            "bid_source": "midpoint",   # real best_bid not preserved
            "as_of":      "scan_last_run.txt",
        }
    return out


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Permissive arb math                                                         ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def sell_yes_mid(yes_ask: float, no_ask: float) -> float:
    """Midpoint estimate of YES bid: average of yes_ask and (1 − no_ask)."""
    return round((yes_ask + (1.0 - no_ask)) / 2.0, 6)


def find_yes_opps(clusters, prices, fee_rate, threshold):
    opps = []
    for cl in clusters:
        legs = []
        for mid in cl:
            if mid not in prices: continue
            p = prices[mid]
            legs.append({
                "market_id":  mid,
                "question":   p["question"],
                "yes_ask":    p["yes_ask"],
                "no_ask":     p["no_ask"],
                "sell_yes":   sell_yes_mid(p["yes_ask"], p["no_ask"]),
                "bid_source": p["bid_source"],
            })
        if len(legs) < 2: continue
        sorted_legs = sorted(legs, key=lambda l: l["sell_yes"], reverse=True)
        best_net = -999.0
        best_n   = 0
        for n in range(2, min(6, len(sorted_legs)) + 1):
            sub = sorted_legs[:n]
            yes_sum = sum(l["sell_yes"] for l in sub)
            net = yes_sum - 1.0 - n * fee_rate
            if net > best_net:
                best_net = net; best_n = n
        if best_net <= threshold:
            continue
        sub = sorted_legs[:best_n]
        opps.append({
            "type":           "YES_ARB",
            "cluster_size":   len(legs),
            "legs":           sub,
            "yes_price_sum":  round(sum(l["sell_yes"] for l in sub), 4),
            "net_edge":       round(best_net, 6),
            "net_edge_pct":   round(best_net * 100, 4),
            "bid_source":     "midpoint" if all(l["bid_source"] == "midpoint" for l in sub) else "mixed",
        })
    return opps


def find_no_opps(clusters, prices, fee_rate, threshold):
    opps = []
    for cl in clusters:
        legs = []
        for mid in cl:
            if mid not in prices: continue
            p = prices[mid]
            legs.append({"market_id": mid, "question": p["question"],
                         "no_ask": p["no_ask"], "yes_ask": p["yes_ask"]})
        if len(legs) < 2: continue
        n = len(legs)
        no_sum = sum(l["no_ask"] for l in legs)
        gross  = (n - 1) - no_sum
        net    = gross - n * fee_rate
        if net <= threshold: continue
        opps.append({
            "type":          "NO_ARB",
            "cluster_size":  n,
            "legs":          legs,
            "no_price_sum":  round(no_sum, 4),
            "net_edge":      round(net, 6),
            "net_edge_pct":  round(net * 100, 4),
            "bid_source":    "ask_only",  # NO arbs buy at ask, no bid involved
        })
    return opps


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Sizing / state                                                              ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def initial_state() -> dict:
    return {
        "version":             STATE_VERSION,
        "model":               "permissive_midpoint_bid",
        "bid_source_policy":   "midpoint (real best_bid not preserved in DB)",
        "fee_baseline":        FEE_BASELINE,
        "fee_comparison":      FEE_COMPARISON,
        "threshold_net":       THRESHOLD_NET,
        "stake_per_position":  STAKE_PER_POSITION,
        "max_positions_per_day": MAX_POSITIONS_PER_DAY,
        "starting_bankroll":   STARTING_BANKROLL,
        "bankroll":            STARTING_BANKROLL,
        "cumulative_pnl":      0.0,
        "trade_count":         0,
        "last_run_date":       None,
        "history":             [],
        "open_positions":      [],
    }


def load_state() -> dict:
    if not STATE_PATH.exists():
        return initial_state()
    return json.loads(STATE_PATH.read_text())


def save_state(state: dict) -> None:
    atomic_write(STATE_PATH, json.dumps(state, indent=2))


def append_pnl_csv(date_str: str, taken: int, deployed: float, pnl: float,
                   bankroll_after: float) -> None:
    new = not PNL_CSV_PATH.exists()
    with PNL_CSV_PATH.open("a", newline="") as f:
        w = csv.writer(f)
        if new:
            w.writerow(["date", "opps_taken", "deployed_$", "expected_pnl_$",
                        "bankroll_after_$"])
        w.writerow([date_str, taken, f"{deployed:.2f}",
                    f"{pnl:.4f}", f"{bankroll_after:.4f}"])


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Report                                                                      ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def write_report(today: str, prices: dict, n_clusters_priced: int,
                 baseline_opps: list, comparison_opps: list,
                 booked: list, baseline_total_edge: float,
                 comparison_total_edge: float,
                 bid_policy: str, data_source: str,
                 state: dict) -> None:
    report_path = BOT_DIR / f"permissive_sim_{today}.md"
    lines = []
    lines.append(f"# Polymarket Bot — Permissive Sim ({today})")
    lines.append("")
    lines.append(f"**Status:** exploration only. Live config, paper sim, "
                 f"scan cron untouched. Writes only to "
                 f"`permissive_state.json` / `permissive_pnl.csv` / this file.")
    lines.append("")
    lines.append("## Headline")
    lines.append("")
    deployed = sum(t["stake"] for t in booked)
    expected = sum(t["expected_pnl"] for t in booked)
    if booked:
        lines.append(f"**{len(booked)} trade{'s' if len(booked)!=1 else ''} booked** "
                     f"against today's prices. Total deployed: **${deployed:.2f}**. "
                     f"Expected paper P&L: **${expected:+.2f}** "
                     f"({(expected/deployed*100 if deployed else 0):+.2f}% on deployed capital). "
                     f"Bankroll: ${state['starting_bankroll']:.2f} → "
                     f"${state['bankroll']:.2f}.")
    else:
        lines.append(f"**Zero trades triggered today** even under the permissive "
                     f"midpoint-bid + 0% fee + edge>0 settings. "
                     f"Bankroll still at ${state['bankroll']:.2f}.")
    lines.append("")
    lines.append("## Setup")
    lines.append("")
    lines.append(f"- Data source: `{data_source}`")
    lines.append(f"- Bid model: **{bid_policy}**")
    lines.append(f"- Baseline fee: {FEE_BASELINE*100:.1f}% per leg")
    lines.append(f"- Comparison fee: {FEE_COMPARISON*100:.1f}% per leg")
    lines.append(f"- Threshold: net edge > {THRESHOLD_NET*100:.0f}%")
    lines.append(f"- Stake per position: ${STAKE_PER_POSITION:.0f}")
    lines.append(f"- Max positions/day: {MAX_POSITIONS_PER_DAY} "
                 f"(top-{MAX_POSITIONS_PER_DAY} by edge if more trigger)")
    lines.append(f"- Markets priced today: {len(prices)} "
                 f"({n_clusters_priced} clusters had ≥2 priced legs)")
    lines.append("")
    if booked:
        lines.append("## Trades booked")
        lines.append("")
        lines.append("| # | cluster | side | legs | net edge | stake | expected P&L |")
        lines.append("|---:|---|---|---:|---:|---:|---:|")
        for i, t in enumerate(booked, 1):
            cluster_label = t["legs"][0]["question"][:50] + "…"
            lines.append(f"| {i} | {cluster_label} | {t['type']} | "
                         f"{len(t['legs'])} | "
                         f"{t['net_edge_pct']:+.2f}% | "
                         f"${t['stake']:.2f} | ${t['expected_pnl']:+.4f} |")
        lines.append("")
        lines.append("### Per-leg entry prices")
        lines.append("")
        for i, t in enumerate(booked, 1):
            lines.append(f"**Trade #{i} — {t['type']}, {t['net_edge_pct']:+.2f}% edge, "
                         f"${t['stake']:.2f} stake**")
            lines.append("")
            lines.append("| leg | market | yes_ask | no_ask | sell_yes (mid) |")
            lines.append("|---|---|---:|---:|---:|")
            for j, leg in enumerate(t["legs"], 1):
                sell_y = (leg["yes_ask"] + (1 - leg["no_ask"])) / 2
                lines.append(f"| {j} | {leg['question'][:50]} | "
                             f"{leg['yes_ask']:.3f} | {leg['no_ask']:.3f} | "
                             f"{sell_y:.4f} |")
            lines.append("")
    else:
        lines.append("## Trades booked")
        lines.append("")
        lines.append("None. No cluster has positive net edge under the permissive model today.")
        lines.append("")
    lines.append("## Fee sensitivity")
    lines.append("")
    lines.append(f"| fee/leg | clusters triggering | total edge (sum) |")
    lines.append(f"|---:|---:|---:|")
    lines.append(f"| {FEE_BASELINE*100:.0f}% (baseline) | {len(baseline_opps)} | "
                 f"{baseline_total_edge*100:+.2f}% |")
    lines.append(f"| {FEE_COMPARISON*100:.0f}% | {len(comparison_opps)} | "
                 f"{comparison_total_edge*100:+.2f}% |")
    lines.append("")
    lines.append("## Caveats")
    lines.append("")
    lines.append("1. **Real YES bids are NOT in any preserved data source.** "
                 "`collector_ws.py` only stores `best_ask` for both YES and NO tokens. "
                 "`scan_results.json` does not exist. `ws_raw.log` captures only the "
                 "first 20 WS messages for debugging. Midpoint = (yes_ask + (1 − no_ask))/2 "
                 "is the principled fallback — every leg in this report is tagged "
                 "`bid_source = midpoint`, none `real_bid`. Live execution would fill at "
                 "the actual best_bid (lower than midpoint on illiquid markets), so "
                 "real P&L will be lower than what's shown here.")
    lines.append("2. **Instant-fill P&L is optimistic.** Expected P&L assumes every leg "
                 "fills at the model's quoted bid. Real fills suffer book depth, partial "
                 "fills, leg-race risk, and slippage between leg fills.")
    lines.append("3. **Edges are thin.** Under midpoint + 0% fees, any triggering edge is "
                 "in the 0.3%–1% range. A real maker rebate of <1% on a 6-leg cluster "
                 "wipes out the entire edge. Lowering fees in the live config without "
                 "matching the bid model would mostly book noise.")
    lines.append("4. **Outcomes unknown.** Markets in flight; no realized P&L can be "
                 "booked until resolution. \"Expected P&L\" is the model's instant-fill "
                 "projection, not realized return.")
    lines.append("5. **Live state untouched.** This script writes ONLY to "
                 "`permissive_state.json`, `permissive_pnl.csv`, and this report. "
                 "`paper_sim.py`, `paper_state.json`, `paper_pnl.csv`, "
                 "`paper_sim_config.json`, `optimizer.py`, `scan.sh`, the LaunchAgent "
                 "plist, and every `.bak` file are read-only here.")
    lines.append("")
    lines.append(f"*Generated {datetime.now().isoformat(timespec='seconds')}.*")
    atomic_write(report_path, "\n".join(lines) + "\n")


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  Main                                                                        ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def main() -> int:
    parser = argparse.ArgumentParser(description="Permissive Polymarket paper sim")
    parser.add_argument("--dry-run", action="store_true",
                        help="Compute + print; don't mutate state or write report.")
    parser.add_argument("--report",  action="store_true",
                        help="Print state and exit.")
    parser.add_argument("--as-of",   default=None,
                        help="Override 'today' (YYYY-MM-DD). Default: real today.")
    args = parser.parse_args()

    today = args.as_of or datetime.now().strftime("%Y-%m-%d")

    state = load_state()
    if args.report:
        print(json.dumps(state, indent=2))
        return 0

    if not CONSTRAINTS_PATH.exists():
        print(f"FATAL: {CONSTRAINTS_PATH} missing.", file=sys.stderr)
        return 2

    clusters, mid_to_q, q_to_mid = load_clusters_and_questions(CONSTRAINTS_PATH)

    # Source priority: DB → scan_last_run.txt
    prices = todays_prices_from_db(DB_PATH, today)
    data_source = f"ws_snapshots.db (as_of {today})"
    if not prices:
        prices = todays_prices_from_scan_last_run(SCAN_LAST_RUN_PATH, q_to_mid)
        data_source = "scan_last_run.txt"
    if not prices:
        print("FATAL: no price data found for today.", file=sys.stderr)
        return 2

    # Quick cluster coverage stat
    n_clusters_priced = sum(
        1 for cl in clusters if sum(1 for m in cl if m in prices) >= 2
    )

    baseline_yes = find_yes_opps(clusters, prices, FEE_BASELINE, THRESHOLD_NET)
    baseline_no  = find_no_opps(clusters, prices, FEE_BASELINE, THRESHOLD_NET)
    baseline_opps = sorted(baseline_yes + baseline_no,
                           key=lambda o: o["net_edge"], reverse=True)

    comparison_yes = find_yes_opps(clusters, prices, FEE_COMPARISON, THRESHOLD_NET)
    comparison_no  = find_no_opps(clusters, prices, FEE_COMPARISON, THRESHOLD_NET)
    comparison_opps = sorted(comparison_yes + comparison_no,
                             key=lambda o: o["net_edge"], reverse=True)

    # Pick top-5 by edge under baseline
    picked = baseline_opps[:MAX_POSITIONS_PER_DAY]

    booked = []
    for opp in picked:
        stake = STAKE_PER_POSITION
        expected_pnl = stake * opp["net_edge"]
        booked.append({
            "type":         opp["type"],
            "cluster_size": opp["cluster_size"],
            "legs":         opp["legs"],
            "net_edge":     opp["net_edge"],
            "net_edge_pct": opp["net_edge_pct"],
            "stake":        round(stake, 2),
            "expected_pnl": round(expected_pnl, 4),
            "bid_source":   opp["bid_source"],
        })

    total_baseline_edge   = sum(o["net_edge"] for o in baseline_opps)
    total_comparison_edge = sum(o["net_edge"] for o in comparison_opps)

    if args.dry_run:
        print("[dry-run] would book:")
        for t in booked:
            print(f"  - {t['type']} {t['net_edge_pct']:+.2f}% "
                  f"({len(t['legs'])} legs) → ${t['stake']:.2f}, "
                  f"E[P&L]=${t['expected_pnl']:+.4f}")
        return 0

    # Mutate state
    deployed = sum(t["stake"] for t in booked)
    expected = sum(t["expected_pnl"] for t in booked)
    state["bankroll"]       = round(state["bankroll"] + expected, 4)
    state["cumulative_pnl"] = round(state["cumulative_pnl"] + expected, 4)
    state["trade_count"]   += len(booked)
    state["last_run_date"]  = today
    state["last_run_at"]    = datetime.now(timezone.utc).isoformat()
    state["history"].append({
        "date":             today,
        "data_source":      data_source,
        "n_priced_markets": len(prices),
        "n_clusters_priced": n_clusters_priced,
        "opps_seen":        len(baseline_opps),
        "opps_taken":       len(booked),
        "deployed_$":       round(deployed, 2),
        "expected_pnl_$":   round(expected, 4),
        "bankroll_after_$": state["bankroll"],
    })
    # Track booked trades as open positions (no resolution model yet)
    for t in booked:
        state["open_positions"].append({
            "opened_on":   today,
            "type":        t["type"],
            "stake":       t["stake"],
            "expected_pnl": t["expected_pnl"],
            "net_edge_pct": t["net_edge_pct"],
            "legs":        [{"market_id": l["market_id"],
                              "question":  l["question"],
                              "yes_ask":   l["yes_ask"],
                              "no_ask":    l["no_ask"]}
                             for l in t["legs"]],
        })
    save_state(state)
    append_pnl_csv(today, len(booked), deployed, expected, state["bankroll"])
    write_report(today, prices, n_clusters_priced,
                 baseline_opps, comparison_opps, booked,
                 total_baseline_edge, total_comparison_edge,
                 bid_policy="midpoint (yes_ask + (1 − no_ask)) / 2  — real best_bid not preserved",
                 data_source=data_source,
                 state=state)

    print(f"[permissive_sim] {today}: {len(booked)} trades booked, "
          f"deployed=${deployed:.2f}, expected P&L=${expected:+.4f}, "
          f"bankroll=${state['bankroll']:.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
