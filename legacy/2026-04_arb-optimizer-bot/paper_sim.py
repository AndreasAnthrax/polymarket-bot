#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Bankroll-tracking paper-trade simulator. Reads optimizer's trades.json, sizes bets via half-Kelly capped at 25% of bankroll, books instant simulated fills at quoted prices, persists state across runs, appends to scan_summary.txt for the daily Discord brief.
# @jarvis-warning: This is a SIMULATOR, not a logger. Bankroll mutates on every run when a qualifying opp exists. Backup paper_state.json before manually editing it. Do NOT delete paper_state.json mid-window — it loses the running balance.
# @jarvis-why: Prior setup (executor.py --paper) only LOGGED would-be trades with PENDING outcomes; it never advanced a bankroll, so "is the strategy net positive after 2 weeks" was unanswerable from the morning brief alone. paper_sim.py replaces that step in scan.sh (executor.py is left intact for the live-mode dry run).
# @jarvis-next: After 2-week window (2026-05-21) auto-freezes the state, review paper_pnl.csv + final paper_sim_summary.txt and decide whether to bump bankroll / kill switch / go live.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/Documents/polymarket-bot/paper_sim.py --dry-run && cat ~/Documents/polymarket-bot/paper_sim_summary.txt

"""
Polymarket paper-trading simulator.

Replaces the `executor.py --paper` step in scan.sh. Differences vs executor.py:

  * Bankroll is REAL (mutates each run). Starts at $100 on 2026-05-07.
  * Bet sizing is half-Kelly capped at 25% of current bankroll, $1 floor.
  * Fills are SIMULATED INSTANTLY at the optimizer's quoted prices.
    Optimizer's net_profit_pct is treated as the realized return on a fill.
  * Window-bounded: nothing happens before start_date; auto-freezes after end_date.
  * Daily P&L appended to paper_pnl.csv. Per-run summary written to
    paper_sim_summary.txt and APPENDED to scan_summary.txt.
  * State file paper_state.json is created on first run if missing.

CLI:
  python3 paper_sim.py             # normal run, mutates state
  python3 paper_sim.py --dry-run   # parse + compute; no writes to state, csv,
                                   # or scan_summary.txt. Still writes
                                   # paper_sim_summary.txt with a [DRY] banner
                                   # so you can eyeball the output.
  python3 paper_sim.py --report    # print state summary, no compute, no writes.

Notes on Kelly:
  Pure arbitrage with guaranteed legs has no downside, so naive Kelly says
  "bet 100%". To make sizing meaningful we model fill risk:
      p  = fill_probability        (default 0.90)
      q  = 1 - p
      b  = net_profit_pct / 100    (return if all legs fill)
      a  = failure_loss_fraction   (loss as fraction of stake if a leg whiffs)

      Full Kelly:  f* = (b*p - a*q) / (a*b)
      Half Kelly:  f  = max(0, kelly_fraction * f*)
      Final bet:   bet = clamp(f * bankroll, min_bet, max_bet_pct * bankroll)

  With default params and typical 3–5% edges, the cap (25%) almost always
  binds. The Kelly framing is there so when you tighten fill_probability or
  failure_loss_fraction the math stays valid.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────────
BOT_DIR              = Path(os.environ.get("BOT_DIR", Path.home() / "Documents" / "polymarket-bot"))
TRADES_PATH          = BOT_DIR / "trades.json"
STATE_PATH           = BOT_DIR / "paper_state.json"
CONFIG_PATH          = BOT_DIR / "paper_sim_config.json"
PNL_CSV_PATH         = BOT_DIR / "paper_pnl.csv"
SIM_SUMMARY_PATH     = BOT_DIR / "paper_sim_summary.txt"
SCAN_SUMMARY_PATH    = BOT_DIR / "scan_summary.txt"

STATE_VERSION = 1

DEFAULT_CONFIG = {
    "starting_bankroll":       100.0,
    "start_date":              "2026-05-07",
    "end_date":                "2026-05-21",
    "min_net_profit_pct":      3.0,
    "fee_rate":                0.02,
    "kelly_fraction":          0.5,
    "max_bet_pct_of_bankroll": 0.25,
    "min_bet_dollars":         1.0,
    "fill_probability":        0.90,
    "failure_loss_fraction":   0.10,
    "history_keep":            30,
}


# ── Atomic JSON write ──────────────────────────────────────────────────────────
def atomic_write(path: Path, text: str) -> None:
    """Write text to path via temp + rename. Cheap insurance against half-written state."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_path = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp_path, path)
    except Exception:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass
        raise


# ── Config ─────────────────────────────────────────────────────────────────────
def load_config() -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            user_cfg = json.loads(CONFIG_PATH.read_text())
            for k, v in user_cfg.items():
                if k.startswith("_"):
                    continue
                cfg[k] = v
        except Exception as e:
            print(f"[paper_sim] WARN: could not parse {CONFIG_PATH}: {e}. Using defaults.",
                  file=sys.stderr)
    return cfg


def write_default_config_if_missing() -> None:
    if CONFIG_PATH.exists():
        return
    payload = {
        "_comment": "paper_sim.py config. Edit then re-run scan.sh / paper_sim.py.",
        **DEFAULT_CONFIG,
        "_notes": [
            "starting_bankroll       — one-time stake at start of window.",
            "start_date / end_date   — sim is dormant outside this range; frozen after end_date.",
            "min_net_profit_pct      — only opps with net% >= this trigger a bet.",
            "kelly_fraction          — 0.5 = half-Kelly. 1.0 = full Kelly. 0.25 = quarter.",
            "max_bet_pct_of_bankroll — hard cap per opp. 0.25 = 25% of current bankroll.",
            "min_bet_dollars         — bets below this floor are skipped.",
            "fill_probability        — assumed prob ALL legs of an arb fill at quoted prices.",
            "failure_loss_fraction   — loss as fraction of stake if fill fails.",
            "history_keep            — daily entries retained inline in paper_state.json.",
        ],
    }
    atomic_write(CONFIG_PATH, json.dumps(payload, indent=2))


# ── State ──────────────────────────────────────────────────────────────────────
def initial_state(cfg: dict) -> dict:
    return {
        "version":            STATE_VERSION,
        "start_date":         cfg["start_date"],
        "end_date":           cfg["end_date"],
        "starting_bankroll":  float(cfg["starting_bankroll"]),
        "bankroll":           float(cfg["starting_bankroll"]),
        "cumulative_pnl":     0.0,
        "trade_count":        0,
        "wins":               0,
        "losses":             0,
        "skipped_below_floor":0,
        "last_run_date":      None,
        "last_run_at":        None,
        "frozen":             False,
        "frozen_reason":      None,
        "history":            [],   # list of {date, opps_taken, deployed, pnl, bankroll_after}
    }


def load_state(cfg: dict) -> tuple[dict, bool]:
    """Returns (state, is_new). is_new=True means we just initialized it."""
    if not STATE_PATH.exists():
        return initial_state(cfg), True
    try:
        state = json.loads(STATE_PATH.read_text())
    except Exception as e:
        print(f"[paper_sim] ERROR: paper_state.json unreadable ({e}). "
              f"Refusing to overwrite — rename it manually if you want a fresh start.",
              file=sys.stderr)
        sys.exit(2)

    # Migrate / fill missing fields with sane defaults so older state files don't crash us.
    base = initial_state(cfg)
    for k, v in base.items():
        state.setdefault(k, v)
    return state, False


def save_state(state: dict) -> None:
    atomic_write(STATE_PATH, json.dumps(state, indent=2))


# ── Date helpers ───────────────────────────────────────────────────────────────
def today_str() -> str:
    # Use local date — same convention as scan.sh's `date '+%Y-%m-%d'`.
    return datetime.now().strftime("%Y-%m-%d")


def parse_iso(d: str) -> datetime:
    return datetime.strptime(d, "%Y-%m-%d")


# ── Sizing ─────────────────────────────────────────────────────────────────────
def kelly_bet_fraction(net_pct: float, cfg: dict) -> float:
    """Half-Kelly fraction of bankroll to risk. Returns 0 if math says don't bet."""
    p = float(cfg["fill_probability"])
    q = 1.0 - p
    b = float(net_pct) / 100.0
    a = float(cfg["failure_loss_fraction"])
    if b <= 0 or a <= 0 or p <= 0:
        return 0.0
    full_kelly = (b * p - a * q) / (a * b)
    if full_kelly <= 0:
        return 0.0
    return float(cfg["kelly_fraction"]) * full_kelly


def size_bet(net_pct: float, bankroll: float, cfg: dict) -> tuple[float, str]:
    """Returns (bet_dollars, sizing_note). bet_dollars=0 means skip (note explains why)."""
    if bankroll <= 0:
        return 0.0, "bankroll<=0"
    f = kelly_bet_fraction(net_pct, cfg)
    if f <= 0:
        return 0.0, "kelly<=0"
    cap_pct = float(cfg["max_bet_pct_of_bankroll"])
    cap_applied = f > cap_pct
    f_eff = min(f, cap_pct)
    bet = bankroll * f_eff
    floor = float(cfg["min_bet_dollars"])
    if bet < floor:
        return 0.0, f"below_floor (kelly={f:.2%} → ${bet:.2f} < floor ${floor:.2f})"
    note = f"kelly={f:.2%}, used={f_eff:.2%}{' (CAP)' if cap_applied else ''}"
    return round(bet, 2), note


# ── Trade simulation ───────────────────────────────────────────────────────────
def simulate_opp(opp: dict, bankroll: float, cfg: dict) -> dict:
    """
    Build a per-opportunity simulation record. Does NOT mutate bankroll;
    caller does that based on returned 'pnl_dollars'.
    Instant-fill model: assume all legs fill at quoted prices, realize net%.
    """
    net_pct = float(opp.get("net_profit_pct", 0))
    record = {
        "type":           opp.get("type", "ARB"),
        "cluster_size":   opp.get("cluster_size"),
        "legs_traded":    opp.get("legs_traded"),
        "net_profit_pct": net_pct,
        "yes_price_sum":  opp.get("yes_price_sum"),
        "no_price_sum":   opp.get("no_price_sum"),
        "bet_dollars":    0.0,
        "pnl_dollars":    0.0,
        "skipped":        False,
        "skip_reason":    None,
        "sizing_note":    None,
    }

    if net_pct < float(cfg["min_net_profit_pct"]):
        record["skipped"] = True
        record["skip_reason"] = f"below_threshold ({net_pct:.2f}% < {cfg['min_net_profit_pct']:.2f}%)"
        return record

    bet, note = size_bet(net_pct, bankroll, cfg)
    record["sizing_note"] = note
    if bet <= 0:
        record["skipped"] = True
        record["skip_reason"] = note
        return record

    pnl = bet * (net_pct / 100.0)
    record["bet_dollars"] = round(bet, 2)
    record["pnl_dollars"] = round(pnl, 4)
    return record


# ── CSV append ─────────────────────────────────────────────────────────────────
def append_pnl_csv(date_str: str, opps_taken: int, deployed: float,
                   pnl: float, bankroll_after: float) -> None:
    new_file = not PNL_CSV_PATH.exists()
    with PNL_CSV_PATH.open("a", newline="") as f:
        w = csv.writer(f)
        if new_file:
            w.writerow(["date", "opps_taken", "deployed_$", "pnl_$", "bankroll_after_$"])
        w.writerow([date_str, opps_taken,
                    f"{deployed:.2f}", f"{pnl:.4f}", f"{bankroll_after:.4f}"])


# ── Summary writers ────────────────────────────────────────────────────────────
def fmt_summary(state: dict, cfg: dict, today: str, run_records: list,
                status: str, banner: str | None = None) -> str:
    deployed = sum(r["bet_dollars"] for r in run_records)
    pnl      = sum(r["pnl_dollars"] for r in run_records)
    taken    = sum(1 for r in run_records if not r["skipped"] and r["bet_dollars"] > 0)
    lines = []
    if banner:
        lines.append(banner)
    lines += [
        f"Polymarket paper sim — {today}",
        "",
        f"Status: {status}",
        f"Window: {state['start_date']} → {state['end_date']}",
        f"Starting bankroll: ${state['starting_bankroll']:.2f}",
        f"Current bankroll:  ${state['bankroll']:.2f}",
        f"Cumulative P&L:    ${state['cumulative_pnl']:+.2f} "
        f"({(state['bankroll']/state['starting_bankroll']-1)*100:+.2f}%)",
        f"Trades booked:     {state['trade_count']} (wins {state['wins']}, losses {state['losses']})",
        "",
        f"Today: opps_taken={taken}, deployed=${deployed:.2f}, P&L=${pnl:+.2f}",
    ]
    if run_records:
        lines.append("")
        lines.append("Today's opps:")
        for r in run_records:
            if r["skipped"]:
                lines.append(f"  - SKIP [{r['type']}] net={r['net_profit_pct']:.2f}% — {r['skip_reason']}")
            else:
                lines.append(
                    f"  - TRADE [{r['type']}] net={r['net_profit_pct']:.2f}% "
                    f"bet=${r['bet_dollars']:.2f} pnl=${r['pnl_dollars']:+.2f} "
                    f"({r['sizing_note']})"
                )
    if state.get("frozen"):
        lines.append("")
        lines.append(f"FROZEN: {state.get('frozen_reason') or 'window ended'}")
    return "\n".join(lines).rstrip() + "\n"


def append_to_scan_summary(text: str) -> None:
    sep = "\n\n──────── paper sim ────────\n"
    try:
        existing = SCAN_SUMMARY_PATH.read_text() if SCAN_SUMMARY_PATH.exists() else ""
        atomic_write(SCAN_SUMMARY_PATH, existing.rstrip() + sep + text)
    except Exception as e:
        print(f"[paper_sim] WARN: could not append to scan_summary.txt: {e}",
              file=sys.stderr)


# ── Main ───────────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser(description="Polymarket paper-trade simulator")
    parser.add_argument("--dry-run", action="store_true",
                        help="Compute and print, don't mutate state / csv / scan_summary.")
    parser.add_argument("--report", action="store_true",
                        help="Print current state and exit. No compute, no writes.")
    args = parser.parse_args()

    cfg = load_config()
    write_default_config_if_missing()
    state, was_new = load_state(cfg)
    if was_new and not args.dry_run and not args.report:
        save_state(state)  # materialize on first real run
        print(f"[paper_sim] Initialized {STATE_PATH} (bankroll=${state['bankroll']:.2f})")

    today = today_str()

    if args.report:
        print(fmt_summary(state, cfg, today, [], status="REPORT"))
        return 0

    # ── Window gating ──────────────────────────────────────────────────────────
    try:
        start_dt = parse_iso(state["start_date"])
        end_dt   = parse_iso(state["end_date"])
        today_dt = parse_iso(today)
    except Exception as e:
        print(f"[paper_sim] ERROR: bad date in config/state: {e}", file=sys.stderr)
        return 2

    if today_dt < start_dt:
        msg = (f"[paper_sim] Today {today} is before window start "
               f"{state['start_date']}. No simulation.")
        print(msg)
        text = fmt_summary(state, cfg, today, [], status="DORMANT (pre-window)")
        if not args.dry_run:
            atomic_write(SIM_SUMMARY_PATH, text)
            append_to_scan_summary(text)
        else:
            atomic_write(SIM_SUMMARY_PATH, "[DRY-RUN]\n" + text)
        return 0

    if today_dt > end_dt:
        if not state.get("frozen"):
            state["frozen"] = True
            state["frozen_reason"] = f"window ended {state['end_date']}"
        text = fmt_summary(state, cfg, today, [], status="FROZEN")
        if not args.dry_run:
            save_state(state)
            atomic_write(SIM_SUMMARY_PATH, text)
            append_to_scan_summary(text)
        else:
            atomic_write(SIM_SUMMARY_PATH, "[DRY-RUN]\n" + text)
        print(f"[paper_sim] Window ended. Final bankroll ${state['bankroll']:.2f} "
              f"(P&L ${state['cumulative_pnl']:+.2f}).")
        return 0

    if state.get("frozen"):
        text = fmt_summary(state, cfg, today, [], status="FROZEN (manual)")
        if not args.dry_run:
            atomic_write(SIM_SUMMARY_PATH, text)
            append_to_scan_summary(text)
        else:
            atomic_write(SIM_SUMMARY_PATH, "[DRY-RUN]\n" + text)
        return 0

    # ── Already ran today? Idempotent: skip the trading step but refresh summary ─
    already_ran_today = state.get("last_run_date") == today

    # ── Load opportunities ─────────────────────────────────────────────────────
    if not TRADES_PATH.exists():
        print(f"[paper_sim] No trades.json at {TRADES_PATH}. Treating as 0 opps.")
        opportunities = []
    else:
        try:
            opportunities = json.loads(TRADES_PATH.read_text())
            if not isinstance(opportunities, list):
                # Tolerate dict-shape outputs ({"opportunities": [...]})
                opportunities = opportunities.get("opportunities", []) if isinstance(opportunities, dict) else []
        except Exception as e:
            print(f"[paper_sim] ERROR: trades.json unreadable: {e}", file=sys.stderr)
            opportunities = []

    # ── Simulate ───────────────────────────────────────────────────────────────
    run_records = []
    starting_bankroll_today = state["bankroll"]
    working_bankroll = state["bankroll"]
    for opp in opportunities:
        if not isinstance(opp, dict):
            continue
        rec = simulate_opp(opp, working_bankroll, cfg)
        run_records.append(rec)
        if not rec["skipped"]:
            working_bankroll += rec["pnl_dollars"]

    deployed = sum(r["bet_dollars"] for r in run_records)
    pnl      = sum(r["pnl_dollars"] for r in run_records)
    taken    = sum(1 for r in run_records if not r["skipped"] and r["bet_dollars"] > 0)
    skipped_floor = sum(1 for r in run_records
                        if r["skipped"] and (r["skip_reason"] or "").startswith("below_floor"))

    # ── Mutate state (unless dry-run / already ran today) ──────────────────────
    if not args.dry_run and not already_ran_today:
        state["bankroll"]            = round(working_bankroll, 4)
        state["cumulative_pnl"]      = round(state["cumulative_pnl"] + pnl, 4)
        state["trade_count"]        += taken
        state["wins"]               += sum(1 for r in run_records
                                           if not r["skipped"] and r["pnl_dollars"] > 0)
        state["losses"]             += sum(1 for r in run_records
                                           if not r["skipped"] and r["pnl_dollars"] < 0)
        state["skipped_below_floor"] = state.get("skipped_below_floor", 0) + skipped_floor
        state["last_run_date"]       = today
        state["last_run_at"]         = datetime.now(timezone.utc).isoformat()
        history_entry = {
            "date":            today,
            "opps_seen":       len(run_records),
            "opps_taken":      taken,
            "deployed_$":      round(deployed, 2),
            "pnl_$":           round(pnl, 4),
            "bankroll_after_$":round(state["bankroll"], 4),
        }
        history = state.get("history", [])
        history.append(history_entry)
        keep = int(cfg.get("history_keep", 30))
        state["history"] = history[-keep:]
        save_state(state)
        append_pnl_csv(today, taken, deployed, pnl, state["bankroll"])

    # ── Banner / status for summary ────────────────────────────────────────────
    if args.dry_run:
        banner = "[DRY-RUN — no state, csv, or scan_summary mutation]"
        status = "DRY-RUN"
    elif already_ran_today:
        banner = "[idempotent — already ran today; state unchanged]"
        status = "IDEMPOTENT"
    elif taken == 0:
        banner = None
        status = "NO_TRADES"
    else:
        banner = None
        status = "TRADED"

    text = fmt_summary(state, cfg, today, run_records, status=status, banner=banner)
    atomic_write(SIM_SUMMARY_PATH, text)

    # Always append to scan_summary.txt on a real run — scan_summary.py
    # overwrites that file each invocation, so we must re-append on every
    # paper_sim run (including idempotent same-day runs) or the morning
    # Discord brief loses the sim block.
    if not args.dry_run:
        append_to_scan_summary(text)

    # ── Stdout one-liner for scan.log ──────────────────────────────────────────
    print(f"[paper_sim] {today} status={status} "
          f"bankroll=${state['bankroll']:.2f} "
          f"opps_seen={len(run_records)} taken={taken} "
          f"deployed=${deployed:.2f} pnl=${pnl:+.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
