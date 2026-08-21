#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Bankroll-tracking paper-trade simulator. Reads optimizer's trades.json, sizes bets via half-Kelly capped at 25% of FREE bankroll, OPENS positions as pending (no P&L booked at open) and settles them from real on-chain outcomes (gamma API) once every leg resolves. Two guards reject fake arbs before opening: aggregate phantom_guard (net% cap) and per-leg dead_leg guard ($1/$0 non-fillable filler legs). Persists state across runs, appends to scan_summary.txt for the daily Discord brief.
# @jarvis-warning: This is a SIMULATOR, not a logger. Bankroll mutates on every run when a qualifying opp exists. Backup paper_state.json before manually editing it. Do NOT delete paper_state.json mid-window — it loses the running balance.
# @jarvis-why: Prior setup (executor.py --paper) only LOGGED would-be trades with PENDING outcomes; it never advanced a bankroll, so "is the strategy net positive after 2 weeks" was unanswerable from the morning brief alone. paper_sim.py replaces that step in scan.sh (executor.py is left intact for the live-mode dry run).
# @jarvis-next: After 2-week window (2026-05-21) auto-freezes the state, review paper_pnl.csv + final paper_sim_summary.txt and decide whether to bump bankroll / kill switch / go live.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/paper_sim.py --dry-run && cat ~/code/polymarket-bot/paper_sim_summary.txt

"""
Polymarket paper-trading simulator.

Replaces the `executor.py --paper` step in scan.sh. Differences vs executor.py:

  * Bankroll is REAL (mutates each run). Starts at $100 on 2026-05-07.
  * Bet sizing is half-Kelly capped at 25% of FREE bankroll (equity minus
    capital committed to open positions), $1 floor.
  * P&L is booked at RESOLUTION, not at open. A qualifying opp opens a pending
    position; its realized P&L is computed from actual market outcomes (gamma
    API) once all legs resolve. net_profit_pct is only an EXPECTED return until
    then — never booked as cash. This is the fix for instant-fill phantom P&L.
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
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

# ── Paths ──────────────────────────────────────────────────────────────────────
BOT_DIR              = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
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
    "max_plausible_net_pct":   12.0,
    "dead_leg_price_max":      0.97,   # a leg whose traded price is >= this is a dead/illiquid
    "dead_leg_price_min":      0.03,   # filler (best_ask pinned at the $1/$0 boundary, no real
                                       # offer) — reject the whole cluster. 0 disables each bound.
    "fee_rate":                0.02,
    "kelly_fraction":          0.5,
    "max_bet_pct_of_bankroll": 0.25,
    "min_bet_dollars":         1.0,
    "fill_probability":        0.90,
    "failure_loss_fraction":   0.10,
    "history_keep":            30,
    "settle_via_api":          True,   # on each run, query gamma for resolved legs and book
                                       # realized P&L from actual outcomes. False = positions
                                       # stay pending forever (offline / fully-local mode).
    "gamma_base":              "https://gamma-api.polymarket.com",
    "settle_timeout_sec":      8,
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
            "max_plausible_net_pct   — aggregate phantom guard: reject opps with net% above this.",
            "dead_leg_price_max/min   — per-leg guard: reject a cluster if any leg's price is >= max",
            "                          or <= min (non-fillable $1/$0 filler). 0 disables that bound.",
            "settle_via_api           — query gamma for resolved legs and book realized P&L. False",
            "                          keeps positions pending (offline / fully-local mode).",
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
        "pending_positions":  [],   # open arbs awaiting resolution; capital committed, P&L unrealized
        "closed_positions":   [],   # settled arbs (kept trimmed to history_keep)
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
def dead_leg_reason(opp: dict, cfg: dict) -> str | None:
    """
    Per-leg illiquidity guard. The aggregate phantom_guard (net%) misses clusters whose net%
    sits under the cap but which contain a leg priced at the $1/$0 boundary — a best_ask of 1.00
    means 'no real offer', so that leg is not fillable at the quoted price and the booked arb is a
    fiction (this is what slipped the 2026-06-04 French Open NO-arb past the 12% guard: two legs at
    NO=$1.00). Reject any cluster with such a leg. Returns a reason string, or None if clean.
    """
    hi = float(cfg.get("dead_leg_price_max", 0) or 0)
    lo = float(cfg.get("dead_leg_price_min", 0) or 0)
    for leg in opp.get("trades", []) or []:
        if not isinstance(leg, dict):
            continue
        try:
            price = float(leg.get("price"))
        except (TypeError, ValueError):
            continue
        if hi and price >= hi:
            q = (leg.get("question") or leg.get("market_id") or "?")[:40]
            return f"dead_leg (price={price:.3f} >= {hi:.2f}, non-fillable filler: '{q}')"
        if lo and price <= lo:
            q = (leg.get("question") or leg.get("market_id") or "?")[:40]
            return f"dead_leg (price={price:.3f} <= {lo:.2f}, non-fillable filler: '{q}')"
    return None


def build_position(opp: dict, bet: float, net_pct: float, today: str, idx: int) -> dict:
    """
    Split the bet across legs proportional to the optimizer's per-leg size, recording enough to
    settle from actual outcomes later. stake_leg = bet * size_dollars_leg / total_size.
    """
    legs_in = [l for l in (opp.get("trades", []) or []) if isinstance(l, dict)]
    total_size = sum(float(l.get("size_dollars") or 0) for l in legs_in) or 0.0
    legs = []
    for l in legs_in:
        sz = float(l.get("size_dollars") or 0)
        stake = bet * (sz / total_size) if total_size > 0 else (bet / max(1, len(legs_in)))
        legs.append({
            "market_id": str(l.get("market_id") or ""),
            "question":  l.get("question"),
            "side":      (l.get("side") or "").upper(),
            "price":     float(l.get("price") or 0),
            "stake":     round(stake, 4),
        })
    return {
        "id":              f"{today}-{opp.get('type','ARB')}-{idx}",
        "opened_date":     today,
        "type":            opp.get("type", "ARB"),
        "bet_dollars":     round(bet, 2),
        "expected_net_pct": net_pct,
        "legs":            legs,
        "status":          "pending",
    }


def simulate_opp(opp: dict, free_bankroll: float, cfg: dict, today: str, idx: int) -> dict:
    """
    Build a per-opportunity simulation record. Does NOT realize P&L: a qualifying opp produces a
    PENDING position (capital committed) whose P&L is booked only when its legs resolve. Sizing
    uses free_bankroll (bankroll minus capital already committed to open positions).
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
        "pnl_dollars":    0.0,   # always 0 at open — P&L is realized at settlement, not here
        "skipped":        False,
        "skip_reason":    None,
        "sizing_note":    None,
        "position":       None,
    }

    if net_pct < float(cfg["min_net_profit_pct"]):
        record["skipped"] = True
        record["skip_reason"] = f"below_threshold ({net_pct:.2f}% < {cfg['min_net_profit_pct']:.2f}%)"
        return record

    # Phantom-arb guard: a real mutex arb is a small edge. A double-digit "guaranteed" return is
    # almost always an artifact — a stale/resolved leg sitting at ~$0.01 in a decayed constraint
    # cluster, not a capturable arb (this is what booked the fake +$89.54 on 2026-05-31). Refuse to
    # book it. Tune via max_plausible_net_pct (0 disables the guard).
    cap = float(cfg.get("max_plausible_net_pct", 0) or 0)
    if cap > 0 and net_pct > cap:
        record["skipped"] = True
        record["skip_reason"] = f"phantom_guard ({net_pct:.2f}% > {cap:.2f}% — likely stale/illiquid leg, not a real arb)"
        return record

    # Per-leg dead/illiquid guard (catches sub-cap arbs built on non-fillable $1/$0 legs).
    dl = dead_leg_reason(opp, cfg)
    if dl:
        record["skipped"] = True
        record["skip_reason"] = dl
        return record

    bet, note = size_bet(net_pct, free_bankroll, cfg)
    record["sizing_note"] = note
    if bet <= 0:
        record["skipped"] = True
        record["skip_reason"] = note
        return record

    record["bet_dollars"] = round(bet, 2)
    record["position"]    = build_position(opp, bet, net_pct, today, idx)
    return record


# ── Resolution + settlement ──────────────────────────────────────────────────────
def fetch_no_outcome(market_id: str, cfg: dict) -> float | None:
    """
    Query gamma for a market's final outcome. Returns the NO-side final price (≈1.0 if the market's
    YES did NOT happen, ≈0.0 if it did), or None if unresolved / unreachable. Defensive: any error
    returns None so the cron never crashes and the position simply stays pending.
    """
    if not market_id:
        return None
    base = str(cfg.get("gamma_base", "https://gamma-api.polymarket.com")).rstrip("/")
    url = f"{base}/markets/{market_id}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "paper_sim/1.0"})
        with urllib.request.urlopen(req, timeout=float(cfg.get("settle_timeout_sec", 8))) as r:
            m = json.load(r)
        if isinstance(m, list):
            m = m[0] if m else {}
        if not m.get("closed"):
            return None
        op = m.get("outcomePrices")
        if isinstance(op, str):
            op = json.loads(op)
        if not op or len(op) < 2:
            return None
        return float(op[1])
    except Exception:
        return None


def settle_leg_pnl(leg: dict, no_outcome: float, fee_rate: float) -> float:
    """Realized P&L for one resolved leg, net of fee. no_outcome: 1.0 if NO won, 0.0 if YES won."""
    price = float(leg.get("price") or 0)
    stake = float(leg.get("stake") or 0)
    side  = (leg.get("side") or "").upper()
    fee   = fee_rate * stake
    if price <= 0:
        return -fee
    contracts = stake / price
    no_won  = 1.0 if no_outcome >= 0.5 else 0.0
    yes_won = 1.0 - no_won
    if side.startswith("BUY_NO"):
        return contracts * no_won - stake - fee
    if side.startswith("BUY_YES"):
        return contracts * yes_won - stake - fee
    if side.startswith("SELL_YES"):
        # shorted YES: received `stake` notional up front, owe $1/contract if YES wins.
        return stake - contracts * yes_won - fee
    if side.startswith("SELL_NO"):
        return stake - contracts * no_won - fee
    return -fee


def settle_pending(state: dict, cfg: dict) -> tuple[float, int, int, list]:
    """
    Resolve open positions whose legs have ALL settled, booking realized P&L from actual outcomes.
    Mutates state['pending_positions'] / ['closed_positions']. Returns
    (realized_pnl, wins, losses, settled_records). Positions with any unresolved leg stay pending.
    """
    if not cfg.get("settle_via_api", True):
        return 0.0, 0, 0, []
    realized_total = 0.0
    wins = losses = 0
    settled = []
    still_pending = []
    fee_rate = float(cfg.get("fee_rate", 0.02))
    for pos in state.get("pending_positions", []):
        legs = pos.get("legs", [])
        outcomes = {}
        for leg in legs:
            mid = leg.get("market_id")
            if mid not in outcomes:
                outcomes[mid] = fetch_no_outcome(mid, cfg)
        if any(outcomes.get(leg.get("market_id")) is None for leg in legs):
            still_pending.append(pos)   # not fully resolved yet
            continue
        pnl = sum(settle_leg_pnl(leg, outcomes[leg["market_id"]], fee_rate) for leg in legs)
        pnl = round(pnl, 4)
        realized_total += pnl
        wins  += 1 if pnl > 0 else 0
        losses += 1 if pnl < 0 else 0
        closed = dict(pos)
        closed["status"] = "settled"
        closed["realized_pnl"] = pnl
        closed["realized_pct"] = round(100.0 * pnl / pos["bet_dollars"], 3) if pos.get("bet_dollars") else 0.0
        settled.append(closed)
        keep = int(cfg.get("history_keep", 30))
        state["closed_positions"] = (state.get("closed_positions", []) + [closed])[-keep:]
    state["pending_positions"] = still_pending
    return round(realized_total, 4), wins, losses, settled


def committed_capital(state: dict) -> float:
    return round(sum(float(p.get("bet_dollars") or 0) for p in state.get("pending_positions", [])), 4)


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
                status: str, banner: str | None = None, realized_today: float = 0.0,
                settled: list | None = None) -> str:
    deployed = sum(r["bet_dollars"] for r in run_records)
    taken    = sum(1 for r in run_records if not r["skipped"] and r["bet_dollars"] > 0)
    pending  = state.get("pending_positions", [])
    committed = committed_capital(state)
    unreal_expected = sum(p["bet_dollars"] * p.get("expected_net_pct", 0) / 100.0 for p in pending)
    lines = []
    if banner:
        lines.append(banner)
    lines += [
        f"Polymarket paper sim — {today}",
        "",
        f"Status: {status}",
        f"Window: {state['start_date']} → {state['end_date']}",
        f"Starting bankroll: ${state['starting_bankroll']:.2f}",
        f"Current bankroll:  ${state['bankroll']:.2f}  (realized only)",
        f"Cumulative P&L:    ${state['cumulative_pnl']:+.2f} "
        f"({(state['bankroll']/state['starting_bankroll']-1)*100:+.2f}%)  realized",
        f"Trades settled:    {state['trade_count']} (wins {state['wins']}, losses {state['losses']})",
        f"Open positions:    {len(pending)} pending, ${committed:.2f} committed, "
        f"~${unreal_expected:+.2f} unrealized (expected, not booked)",
        "",
        f"Today: opps_taken={taken}, deployed=${deployed:.2f}, realized P&L=${realized_today:+.2f}",
    ]
    if settled:
        lines.append("")
        lines.append("Settled today:")
        for s in settled:
            lines.append(
                f"  - SETTLED [{s['type']}] opened {s['opened_date']} "
                f"bet=${s['bet_dollars']:.2f} → realized=${s['realized_pnl']:+.2f} "
                f"({s.get('realized_pct', 0):+.2f}% vs expected {s.get('expected_net_pct', 0):+.2f}%)"
            )
    if run_records:
        lines.append("")
        lines.append("Today's opps:")
        for r in run_records:
            if r["skipped"]:
                lines.append(f"  - SKIP [{r['type']}] net={r['net_profit_pct']:.2f}% — {r['skip_reason']}")
            else:
                lines.append(
                    f"  - OPEN [{r['type']}] net={r['net_profit_pct']:.2f}% "
                    f"bet=${r['bet_dollars']:.2f} → pending until legs resolve "
                    f"({r['sizing_note']})"
                )
    if pending:
        lines.append("")
        lines.append("Pending (awaiting resolution):")
        for p in pending:
            lines.append(
                f"  - [{p['type']}] opened {p['opened_date']} bet=${p['bet_dollars']:.2f} "
                f"exp {p.get('expected_net_pct', 0):+.2f}% · {len(p.get('legs', []))} legs"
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

    # ── Settlement pass ─────────────────────────────────────────────────────────
    # Book realized P&L from actual on-chain outcomes for any open position whose legs have all
    # resolved. Runs on every real invocation regardless of window/frozen state — a position can
    # resolve days after it was opened, and after the window closes. Naturally idempotent: a
    # settled position leaves pending_positions and can't be double-booked.
    realized_today, s_wins, s_losses, settled = settle_pending(state, cfg)
    if settled and not args.dry_run:
        state["bankroll"]       = round(state["bankroll"] + realized_today, 4)
        state["cumulative_pnl"] = round(state["cumulative_pnl"] + realized_today, 4)
        state["trade_count"]   += len(settled)
        state["wins"]          += s_wins
        state["losses"]        += s_losses
        save_state(state)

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
        text = fmt_summary(state, cfg, today, [], status="DORMANT (pre-window)",
                           realized_today=realized_today, settled=settled)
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
        text = fmt_summary(state, cfg, today, [], status="FROZEN",
                           realized_today=realized_today, settled=settled)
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
        text = fmt_summary(state, cfg, today, [], status="FROZEN (manual)",
                           realized_today=realized_today, settled=settled)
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
    # Open positions are sized against FREE bankroll (equity minus capital already committed to
    # pending positions) so the sim can't deploy money it doesn't have. Opening realizes no P&L —
    # each qualifying opp becomes a pending position settled later from real outcomes.
    run_records = []
    free = round(state["bankroll"] - committed_capital(state), 4)
    new_positions = []
    for i, opp in enumerate(opportunities):
        if not isinstance(opp, dict):
            continue
        rec = simulate_opp(opp, free, cfg, today, i)
        run_records.append(rec)
        if not rec["skipped"] and rec.get("position"):
            new_positions.append(rec["position"])
            free = round(free - rec["bet_dollars"], 4)

    deployed = sum(r["bet_dollars"] for r in run_records)
    taken    = sum(1 for r in run_records if not r["skipped"] and r["bet_dollars"] > 0)
    skipped_floor = sum(1 for r in run_records
                        if r["skipped"] and (r["skip_reason"] or "").startswith("below_floor"))

    # ── Mutate state (unless dry-run / already ran today) ──────────────────────
    # Opening a position commits capital but books NO P&L (that happens in the settlement pass).
    if not args.dry_run and not already_ran_today:
        state["pending_positions"]   = state.get("pending_positions", []) + new_positions
        state["skipped_below_floor"] = state.get("skipped_below_floor", 0) + skipped_floor
        state["last_run_date"]       = today
        state["last_run_at"]         = datetime.now(timezone.utc).isoformat()
        history_entry = {
            "date":            today,
            "opps_seen":       len(run_records),
            "opps_taken":      taken,
            "deployed_$":      round(deployed, 2),
            "realized_pnl_$":  round(realized_today, 4),
            "bankroll_after_$":round(state["bankroll"], 4),
        }
        history = state.get("history", [])
        history.append(history_entry)
        keep = int(cfg.get("history_keep", 30))
        state["history"] = history[-keep:]
        save_state(state)
        append_pnl_csv(today, taken, deployed, realized_today, state["bankroll"])

    # ── Banner / status for summary ────────────────────────────────────────────
    if args.dry_run:
        banner = "[DRY-RUN — no state, csv, or scan_summary mutation]"
        status = "DRY-RUN"
    elif already_ran_today:
        banner = "[idempotent — already ran today; state unchanged]"
        status = "IDEMPOTENT"
    elif taken == 0:
        banner = None
        status = "SETTLED" if settled else "NO_TRADES"
    else:
        banner = None
        status = "OPENED"

    text = fmt_summary(state, cfg, today, run_records, status=status, banner=banner,
                       realized_today=realized_today, settled=settled)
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
          f"pending={len(state.get('pending_positions', []))} "
          f"opps_seen={len(run_records)} opened={taken} "
          f"deployed=${deployed:.2f} realized=${realized_today:+.2f}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
