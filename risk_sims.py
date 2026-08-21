#!/usr/bin/env python3
# @jarvis-status: exploratory / proposal-only
# @jarvis-purpose: What-if backtest. Re-runs the optimizer's arb math at multiple
#                  thresholds (and fee assumptions, as a bonus dim) against
#                  whatever historical price data is preserved. DOES NOT touch
#                  the live paper_state.json / paper_pnl.csv / scan.sh / cron.
# @jarvis-warning: This is for exploration. It writes ONLY to:
#                    - risk_sim_2026-05-19.md  (report)
#                    - risk_sims_summary.json  (machine-readable sweep)
#                  It does NOT mutate optimizer.py, paper_sim_config.json, or
#                  any live state. Safe to run repeatedly.
# @jarvis-why: live sim has been flat $100 for 9 scan days because the
#              "net > 3% after 2% fees" gate triggered 0 opportunities. Andy
#              wants to see what HAPPENS at lower thresholds before deciding
#              whether to actually drop the gate.
# @jarvis-verify: python3.11 ~/code/polymarket-bot/risk_sims.py
"""
risk_sims.py — Polymarket what-if backtest

Inputs:
  - constraints.json (mutex clusters, same as optimizer.py uses)
  - ws_snapshots.db  (preferred: full historical price history)
  - scan.log         (fallback: scrape per-day Live Feed tables from the cron logs)

Outputs:
  - risk_sims_summary.json  (per-day, per-scenario results)
  - prints a sweep table to stdout

Scenarios (default):
  - Threshold sweep: 0.0, 0.5, 1.0, 2.0, 3.0 (current) — net % after fees
  - Fee sweep (bonus): 0.005, 0.01, 0.02 (current)   — per-leg
  - Sizing sweep: 1.0x, 2.0x of current Kelly fraction

For each (day, scenario) combo:
  - Re-run optimizer.find_opportunities + find_no_opportunities logic
  - Apply paper_sim sizing (Kelly + cap + floor) starting from $100
  - Track bankroll trajectory across days

CRITICAL HONESTY NOTE:
  Outcomes are NOT known for in-flight markets. P&L is INSTANT-FILL paper P&L
  (same model as paper_sim.py): assume each leg fills at quoted prices and
  realize net_profit_pct on bet size. This OVERESTIMATES real-world P&L
  because actual fills suffer slippage, fees on small clip sizes are higher,
  and short legs can move against you between leg fills.

Run this from anywhere:
  python3.11 ~/code/polymarket-bot/risk_sims.py
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Iterable

# ── Paths ──────────────────────────────────────────────────────────────────────
BOT_DIR          = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
DATA_DIR         = Path(os.environ.get(
    "POLYMARKET_DATA_DIR",
    Path.home() / "Library" / "Application Support" / "polymarket-bot",
)).expanduser()
DB_PATH          = DATA_DIR / "ws_snapshots.db"
CONSTRAINTS_PATH = BOT_DIR / "constraints.json"
SCAN_LOG_PATH    = BOT_DIR / "scan.log"
SUMMARY_JSON     = BOT_DIR / "risk_sims_summary.json"

# ── Default sweep parameters ──────────────────────────────────────────────────
THRESHOLDS_PCT   = [0.0, 0.5, 1.0, 2.0, 3.0]   # MIN_PROFIT in %, after fees
FEE_RATES        = [0.005, 0.01, 0.02]          # per-leg
KELLY_MULTS      = [1.0, 2.0]                   # multiplier on paper_sim's kelly_fraction
START_BANKROLL   = 100.0
PAPER_SIM_KELLY_FRACTION   = 0.5
PAPER_SIM_MAX_BET_PCT      = 0.25
PAPER_SIM_MIN_BET          = 1.0
PAPER_SIM_FILL_PROB        = 0.90
PAPER_SIM_FAIL_LOSS_FRAC   = 0.10


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  CLUSTER LOADING (mirrors optimizer.load_clusters)                           ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def load_clusters_and_questions(constraints_path: Path):
    """Returns (clusters, mid_to_question, question_to_mid).

    clusters is list[set[market_id]]. mid_to_question maps market_id → full
    question text (from whichever constraint pair mentioned it).
    """
    with open(constraints_path) as f:
        constraints = json.load(f)

    parent: dict[str, str] = {}

    def find(x):
        if x not in parent:
            parent[x] = x
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(x, y):
        px, py = find(x), find(y)
        if px != py:
            parent[px] = py

    mid_to_question: dict[str, str] = {}
    for c in constraints:
        mid_to_question.setdefault(c["market_id_a"], c.get("question_a", ""))
        mid_to_question.setdefault(c["market_id_b"], c.get("question_b", ""))
        if ["YES", "YES"] in c.get("impossible", []):
            union(c["market_id_a"], c["market_id_b"])

    clusters_map: dict[str, set] = defaultdict(set)
    for mid in parent:
        clusters_map[find(mid)].add(mid)
    clusters = [s for s in clusters_map.values() if len(s) >= 2]

    question_to_mid: dict[str, str] = {q: m for m, q in mid_to_question.items() if q}
    return clusters, mid_to_question, question_to_mid


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  PRICE DATA — DB path (preferred)                                            ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def load_prices_from_db(db_path: Path) -> dict[str, list[dict]]:
    """Returns per-day price snapshots.

    Returns dict day_str -> list of {market_id, question, yes_ask, no_ask}.
    Uses the LAST snapshot per market per day (matches optimizer's "most
    recent" semantic but bucketed by UTC calendar day).
    """
    if not db_path.exists():
        return {}

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    conn.execute("PRAGMA busy_timeout = 5000;")
    try:
        rows = conn.execute("""
            SELECT
                substr(captured_at, 1, 10) AS day,
                market_id, question, yes_price, no_price, captured_at
            FROM ws_snapshots
            WHERE yes_price IS NOT NULL AND no_price IS NOT NULL
            ORDER BY captured_at ASC
        """).fetchall()
    finally:
        conn.close()

    days: dict[str, dict[str, dict]] = defaultdict(dict)  # day → mid → snapshot
    for day, mid, q, yes, no, ts in rows:
        days[day][mid] = {
            "market_id": mid,
            "question":  q,
            "yes_ask":   float(yes),
            "no_ask":    float(no),
        }
    return {d: list(per_mid.values()) for d, per_mid in days.items()}


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  PRICE DATA — scan.log fallback                                              ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
SCAN_START_RE = re.compile(r"^Polymarket scan start: (\d{4}-\d{2}-\d{2}) ")

def parse_scan_log_tables(scan_log_path: Path) -> dict[str, list[tuple[str, float, float]]]:
    """Returns day_str → list of (truncated_question, yes_ask, no_ask).

    Same date can appear twice in scan.log (e.g. 5-14 recovery + cron).
    We keep only the LAST table found per date (last write wins).
    """
    if not scan_log_path.exists():
        return {}

    text = scan_log_path.read_text(errors="replace")
    lines = text.splitlines()

    days: dict[str, list[tuple[str, float, float]]] = {}
    i = 0
    while i < len(lines):
        m = SCAN_START_RE.match(lines[i])
        if not m:
            i += 1
            continue
        day = m.group(1)

        # Find the next "Polymarket Live Feed" header
        j = i + 1
        while j < len(lines) and "Polymarket Live Feed" not in lines[j]:
            j += 1
        if j >= len(lines):
            i = j
            continue

        # Skip 3 header rows (top border, column titles, separator), then read
        # until we hit the bottom border `└─...─┘`.
        k = j + 4
        rows: list[tuple[str, float, float]] = []
        current_question_parts: list[str] = []
        while k < len(lines) and not lines[k].startswith("└"):
            row = lines[k]
            if row.startswith("│"):
                cells = [c.strip() for c in row.split("│")[1:-1]]
                if len(cells) >= 4:
                    market_cell, yes_cell, no_cell = cells[0], cells[1], cells[2]
                    if yes_cell and no_cell:
                        # New row (has prices). Flush any pending question parts.
                        if current_question_parts:
                            # belongs to previous row; ignore (shouldn't happen
                            # because we flush at row boundary)
                            current_question_parts = []
                        try:
                            yes = float(yes_cell)
                            no  = float(no_cell)
                        except ValueError:
                            k += 1
                            continue
                        question = market_cell.rstrip("…").rstrip()
                        # Look ahead for continuation rows (empty YES/NO cols)
                        kk = k + 1
                        while kk < len(lines) and lines[kk].startswith("│"):
                            cont_cells = [c.strip() for c in lines[kk].split("│")[1:-1]]
                            if len(cont_cells) >= 4 and not cont_cells[1] and not cont_cells[2]:
                                question = question + " " + cont_cells[0].rstrip("…").rstrip()
                                kk += 1
                            else:
                                break
                        question = question.rstrip("…").rstrip()
                        rows.append((question, yes, no))
                        k = kk
                        continue
            k += 1

        days[day] = rows  # last write wins (5-14 cron overwrites 5-14 recovery)
        i = k + 1

    return days


def match_truncated_to_full(truncated: str, full_questions: Iterable[str]) -> str | None:
    """Resolve a truncated question (possibly with embedded `…`) to a full
    constraint question via prefix match. The truncation strips the trailing
    `…`; we match by checking which full question starts with the truncated
    prefix (taking the longest match if multiple candidates)."""
    if not truncated:
        return None
    # Normalize internal `…` placeholders (from mid-string truncation) into
    # wildcard splits, then require each fragment to appear in order.
    fragments = [f for f in truncated.split("…") if f]
    best = None
    best_len = -1
    for q in full_questions:
        ptr = 0
        ok = True
        for frag in fragments:
            idx = q.find(frag, ptr)
            if idx < 0:
                ok = False
                break
            ptr = idx + len(frag)
        if ok and len(q) > best_len:
            best = q
            best_len = len(q)
    return best


def scan_log_to_priced_days(
    scan_log_path: Path,
    question_to_mid: dict[str, str],
) -> dict[str, list[dict]]:
    """Convert scan.log table rows into per-day list of priced markets.

    Each entry: {market_id, question, yes_ask, no_ask}. Markets whose
    truncated question can't be matched are dropped (and counted later).
    """
    raw = parse_scan_log_tables(scan_log_path)
    all_full = list(question_to_mid.keys())
    out: dict[str, list[dict]] = {}
    for day, rows in raw.items():
        priced = []
        for trunc, yes, no in rows:
            full_q = match_truncated_to_full(trunc, all_full)
            if not full_q:
                continue
            mid = question_to_mid[full_q]
            priced.append({
                "market_id": mid,
                "question":  full_q,
                "yes_ask":   yes,
                "no_ask":    no,
            })
        out[day] = priced
    return out


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  ARB MATH — mirrors optimizer.find_opportunities / find_no_opportunities     ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def best_yes_subset(legs: list[dict], fee_rate: float,
                    min_legs: int = 2, max_legs: int = 6) -> tuple[list[dict], float]:
    """Pick subset that maximizes net profit per dollar."""
    if len(legs) < min_legs:
        return [], -999.0
    sorted_legs = sorted(legs, key=lambda l: l["sell_yes"], reverse=True)
    best_net  = -999.0
    best_legs: list[dict] = []
    for n in range(min_legs, min(max_legs, len(sorted_legs)) + 1):
        sub = sorted_legs[:n]
        yes_sum = sum(l["sell_yes"] for l in sub)
        net = yes_sum - 1.0 - n * fee_rate
        if net > best_net:
            best_net = net
            best_legs = sub
    return best_legs, best_net


def find_yes_arbs(
    clusters: list[set],
    priced: dict[str, dict],
    fee_rate: float,
    min_profit: float,
) -> list[dict]:
    opps = []
    for cluster in clusters:
        legs = []
        for mid in cluster:
            if mid not in priced:
                continue
            p = priced[mid]
            legs.append({
                "market_id": mid,
                "question":  p["question"],
                "sell_yes":  round(1.0 - p["no_ask"], 6),
                "no_ask":    p["no_ask"],
            })
        if len(legs) < 2:
            continue
        best_legs, net_pd = best_yes_subset(legs, fee_rate)
        if net_pd <= min_profit:
            continue
        opps.append({
            "type":          "YES_ARB",
            "cluster_size":  len(legs),
            "legs_traded":   len(best_legs),
            "yes_price_sum": round(sum(l["sell_yes"] for l in best_legs), 4),
            "net_profit_pct": round(net_pd * 100, 4),
            "questions":     [l["question"] for l in best_legs],
        })
    return opps


def find_no_arbs(
    clusters: list[set],
    priced: dict[str, dict],
    fee_rate: float,
    min_profit: float,
) -> list[dict]:
    opps = []
    for cluster in clusters:
        legs = []
        for mid in cluster:
            if mid not in priced:
                continue
            p = priced[mid]
            legs.append({
                "market_id": mid,
                "question":  p["question"],
                "no_ask":    p["no_ask"],
            })
        if len(legs) < 2:
            continue
        n = len(legs)
        sum_no = sum(l["no_ask"] for l in legs)
        gross = (n - 1) - sum_no
        net   = gross - n * fee_rate
        if net <= min_profit:
            continue
        # Match optimizer's normalization (net per $1 deployed)
        net_pct = net / sum_no * 100 if sum_no > 0 else 0
        opps.append({
            "type":          "NO_ARB",
            "cluster_size":  n,
            "legs_traded":   n,
            "no_price_sum":  round(sum_no, 4),
            "net_profit_pct": round(net_pct, 4),
            "questions":     [l["question"] for l in legs],
        })
    return opps


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  SIZING — half-Kelly (paper_sim parity)                                      ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def kelly_bet(net_pct: float, bankroll: float, kelly_mult: float) -> tuple[float, str]:
    p = PAPER_SIM_FILL_PROB
    q = 1.0 - p
    b = net_pct / 100.0
    a = PAPER_SIM_FAIL_LOSS_FRAC
    if b <= 0 or a <= 0 or bankroll <= 0:
        return 0.0, "no-edge"
    full_kelly = (b * p - a * q) / (a * b)
    if full_kelly <= 0:
        return 0.0, "kelly<=0"
    f = PAPER_SIM_KELLY_FRACTION * kelly_mult * full_kelly
    cap_applied = f > PAPER_SIM_MAX_BET_PCT
    f_eff = min(f, PAPER_SIM_MAX_BET_PCT)
    bet = bankroll * f_eff
    if bet < PAPER_SIM_MIN_BET:
        return 0.0, f"below_floor(${bet:.2f})"
    return round(bet, 2), f"f={f:.2%}, used={f_eff:.2%}{' CAP' if cap_applied else ''}"


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  SCENARIO SWEEP                                                              ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
@dataclass
class Scenario:
    threshold_pct: float
    fee_rate:      float
    kelly_mult:    float
    days: list[dict] = field(default_factory=list)
    starting_bankroll: float = START_BANKROLL
    final_bankroll:    float = START_BANKROLL
    trade_count:       int   = 0
    total_pnl:         float = 0.0
    avg_net_pct:       float = 0.0

    def label(self) -> str:
        return (f"thr={self.threshold_pct:.1f}% fee={self.fee_rate*100:.1f}%/leg "
                f"kelly×{self.kelly_mult:.1f}")


def run_scenario(
    clusters: list[set],
    per_day_priced: dict[str, dict[str, dict]],
    threshold_pct: float,
    fee_rate: float,
    kelly_mult: float,
) -> Scenario:
    sc = Scenario(threshold_pct=threshold_pct, fee_rate=fee_rate, kelly_mult=kelly_mult)
    bankroll = sc.starting_bankroll
    nets_seen: list[float] = []
    for day in sorted(per_day_priced.keys()):
        priced = per_day_priced[day]
        yes_opps = find_yes_arbs(clusters, priced, fee_rate, threshold_pct / 100.0)
        no_opps  = find_no_arbs(clusters,  priced, fee_rate, threshold_pct / 100.0)
        all_opps = sorted(yes_opps + no_opps,
                          key=lambda o: o["net_profit_pct"], reverse=True)
        day_records = []
        day_pnl = 0.0
        day_taken = 0
        day_deployed = 0.0
        for opp in all_opps:
            bet, note = kelly_bet(opp["net_profit_pct"], bankroll, kelly_mult)
            if bet <= 0:
                day_records.append({**opp, "bet": 0.0, "pnl": 0.0,
                                    "skip_reason": note})
                continue
            pnl = bet * (opp["net_profit_pct"] / 100.0)
            bankroll += pnl
            day_pnl += pnl
            day_taken += 1
            day_deployed += bet
            nets_seen.append(opp["net_profit_pct"])
            day_records.append({**opp, "bet": round(bet, 2),
                                "pnl": round(pnl, 4),
                                "sizing_note": note})
        sc.days.append({
            "date":             day,
            "n_priced_markets": len(priced),
            "n_opps_total":     len(all_opps),
            "opps_taken":       day_taken,
            "deployed_$":       round(day_deployed, 2),
            "pnl_$":            round(day_pnl, 4),
            "bankroll_after_$": round(bankroll, 4),
            "records":          day_records,
        })
        sc.trade_count += day_taken
        sc.total_pnl   += day_pnl

    sc.final_bankroll = round(bankroll, 4)
    sc.avg_net_pct    = (sum(nets_seen) / len(nets_seen)) if nets_seen else 0.0
    return sc


# ╔══════════════════════════════════════════════════════════════════════════════╗
# ║  MAIN                                                                        ║
# ╚══════════════════════════════════════════════════════════════════════════════╝
def main() -> int:
    print("risk_sims.py — Polymarket what-if backtest")
    print("=" * 60)

    if not CONSTRAINTS_PATH.exists():
        print(f"FATAL: {CONSTRAINTS_PATH} missing.", file=sys.stderr)
        return 2

    clusters, mid_to_q, q_to_mid = load_clusters_and_questions(CONSTRAINTS_PATH)
    print(f"Loaded {len(clusters)} mutex clusters covering "
          f"{len(mid_to_q)} markets.")

    # ── Source 1: DB ──
    db_days = load_prices_from_db(DB_PATH)
    if db_days:
        print(f"DB at {DB_PATH}: {len(db_days)} day-buckets "
              f"({min(db_days)} → {max(db_days)}).")
    else:
        print(f"DB unavailable at {DB_PATH}.")

    # ── Source 2: scan.log ──
    log_days_raw = parse_scan_log_tables(SCAN_LOG_PATH)
    log_days = scan_log_to_priced_days(SCAN_LOG_PATH, q_to_mid)
    if log_days:
        nonempty = {d: r for d, r in log_days.items() if r}
        print(f"scan.log: {len(nonempty)} day-tables parsed "
              f"({min(nonempty)} → {max(nonempty)}).")
        for d in sorted(nonempty.keys()):
            print(f"   {d}: {len(log_days_raw.get(d, []))} table rows → "
                  f"{len(nonempty[d])} matched to clusters")
    else:
        print("scan.log: no tables found.")

    # ── Choose data source ──
    # Prefer DB if it has any day that overlaps with the paper-sim window.
    # Otherwise fall back to scan.log tables.
    per_day_priced: dict[str, dict[str, dict]] = {}
    if db_days:
        for day, snaps in db_days.items():
            per_day_priced[day] = {s["market_id"]: s for s in snaps}
        data_source = "ws_snapshots.db"
    else:
        for day, rows in log_days.items():
            if not rows:
                continue
            per_day_priced[day] = {r["market_id"]: r for r in rows}
        data_source = "scan.log Live Feed tables"

    if not per_day_priced:
        print("FATAL: no historical price data found. Cannot backtest.",
              file=sys.stderr)
        return 2

    days_sorted = sorted(per_day_priced.keys())
    print(f"\nData source: {data_source}")
    print(f"Days with price data: {len(days_sorted)} "
          f"({days_sorted[0]} → {days_sorted[-1]})")
    print(f"Median markets/day: "
          f"{sorted(len(v) for v in per_day_priced.values())[len(per_day_priced)//2]}")

    # ── Run sweep ──
    scenarios: list[Scenario] = []
    print("\nRunning sweep ...")
    for thr in THRESHOLDS_PCT:
        for fee in FEE_RATES:
            for km in KELLY_MULTS:
                sc = run_scenario(clusters, per_day_priced, thr, fee, km)
                scenarios.append(sc)

    # ── Table ──
    print("\n" + "=" * 78)
    print(f"{'threshold':>9}  {'fee/leg':>8}  {'kelly':>5}  "
          f"{'trades':>6}  {'P&L $':>8}  {'final $':>8}  {'avg net%':>8}")
    print("-" * 78)
    for sc in scenarios:
        print(f"{sc.threshold_pct:>8.1f}%  {sc.fee_rate*100:>7.1f}%  "
              f"{sc.kelly_mult:>4.1f}x  {sc.trade_count:>6d}  "
              f"{sc.total_pnl:>+8.2f}  {sc.final_bankroll:>8.2f}  "
              f"{sc.avg_net_pct:>7.2f}%")
    print("=" * 78)

    # ── Persist ──
    payload = {
        "generated_at":   datetime.now().isoformat(timespec="seconds"),
        "data_source":    data_source,
        "days":           days_sorted,
        "n_clusters":     len(clusters),
        "thresholds_pct": THRESHOLDS_PCT,
        "fee_rates":      FEE_RATES,
        "kelly_mults":    KELLY_MULTS,
        "scenarios": [
            {
                "label":             sc.label(),
                "threshold_pct":     sc.threshold_pct,
                "fee_rate":          sc.fee_rate,
                "kelly_mult":        sc.kelly_mult,
                "trade_count":       sc.trade_count,
                "total_pnl":         round(sc.total_pnl, 4),
                "final_bankroll":    sc.final_bankroll,
                "starting_bankroll": sc.starting_bankroll,
                "avg_net_pct":       round(sc.avg_net_pct, 4),
                "days":              sc.days,
            }
            for sc in scenarios
        ],
    }
    SUMMARY_JSON.write_text(json.dumps(payload, indent=2))
    print(f"\nWrote {SUMMARY_JSON}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
