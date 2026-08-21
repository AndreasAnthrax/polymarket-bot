#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper day-trading lab for liquid ETFs — the equities sibling of paper_lab.py.
#   Two lane groups: `intraday` books (5m bars, force-flat on the 15:55 ET bar) and `swing`
#   books (daily bars, multi-day holds). The `macro_gated` swing book is where the bot's
#   existing central-bank / world-intel signal finally reaches equities.
# @jarvis-warning: PAPER ONLY. Public Yahoo chart reads, local JSON state. No broker, no orders,
#   no wallet, no API key. Fractional shares assumed. Verdicts go through trials.py's
#   multiple-testing gate — a raw win-rate is never allowed to declare an edge here.
# @jarvis-verify: python3 ~/code/polymarket-bot/day_trade_lab.py --dry-run

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import math
import os
import sys
from pathlib import Path
from typing import Any

import market_data as md
from market_data import ET, SESSION_FLAT, SESSION_LAST_ENTRY

# Reuse paper_lab's file/format helpers rather than retyping them (see plan §"Reuse").
from paper_lab import atomic_write, fnum, parse_amount, read_json, read_jsonl

try:
    import trials
except Exception:  # pragma: no cover - trials is optional but expected
    trials = None  # type: ignore[assignment]

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
CONFIG = BOT / "day_trade_config.json"
BUDGET = BOT / "day_trade_budget.json"
BOOK_DIR = BOT / "day_books"
SUMMARY_JSON = BOT / "day_trade_summary.json"
SUMMARY_TXT = BOT / "day_trade_brief.txt"
LEDGER = BOT / "day_trade_ledger.jsonl"
DAILY = BOT / "day_trade_daily.jsonl"
GATE_LEDGER = BOT / "day_gate_ledger.jsonl"
BACKTEST_JSON = BOT / "day_trade_backtest.json"

CB_EVENTS = BOT / "cb_events_daily.jsonl"
NEWSFLOW_ARTIFACTS = Path.home() / ".openclaw/reflexes/newsflow/pilot/artifacts"
WORLD_INTEL = BOT / "world_intel_snapshot.json"

TRIALS_LANE = "day_trade"

# Above this share of 1R lost to fees, no win rate can rescue the book.
MAX_COST_DRAG = 0.20

DEFENSIVE = {"TLT", "GLD"}
RISK_ON_SYMBOLS = {"SPY", "QQQ", "IWM", "DIA", "XLK", "XLF", "XLE"}


def now_utc_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat()


def uses_gate(cfg: dict[str, Any]) -> bool:
    """Only the macro book consults the gate, so only it should rotate its trials family when
    the gate is retuned. Folding gate config into every book's hash would reset the intraday
    books' track records for a change that cannot affect them."""
    return cfg.get("strategy") == "macro_gated"


def config_hash(cfg: dict[str, Any], risk: dict[str, Any] | None = None,
                costs: dict[str, Any] | None = None,
                gate: dict[str, Any] | None = None) -> str:
    """Stable hash of everything that changes a book's behaviour.

    This lands in the trials `test_id`, so retuning starts a NEW hypothesis family instead
    of silently inheriting the old track record.

    The global `risk` and `costs` blocks are folded in deliberately: knobs like
    `min_stop_pct` and `slippage_bps` live outside the per-book config but change every
    fill, and hashing only the book dict would let a retune blend old and new trades under
    one family — exactly the contamination the hash exists to prevent.
    """
    tunable = {k: v for k, v in sorted(cfg.items()) if not k.startswith("_") and k != "label"}
    blocks = [("risk", risk), ("costs", costs)]
    if uses_gate(cfg):
        blocks.append(("gate", gate))
    for label, block in blocks:
        if block:
            tunable[label] = {k: v for k, v in sorted(block.items()) if not k.startswith("_")}
    return hashlib.sha1(json.dumps(tunable, sort_keys=True).encode()).hexdigest()[:10]


# --------------------------------------------------------------------------- state

def state_path(book_id: str) -> Path:
    return BOOK_DIR / f"{book_id}_state.json"


def initial_state(book_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    start = fnum(cfg.get("starting_bankroll"), 500.0)
    return {
        "book_id": book_id,
        "label": cfg.get("label", book_id),
        "version": 1,
        "lane_group": cfg.get("lane_group", "intraday"),
        "starting_bankroll": start,
        "bankroll": start,
        "realized_pnl": 0.0,
        "peak_bankroll": start,
        "max_drawdown": 0.0,
        "open_positions": [],
        "closed_positions": [],
        "history": [],
        "last_session": None,
        "last_run_at": None,
        "config_hash": config_hash(cfg),
    }


def load_state(book_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    state = read_json(state_path(book_id), {}) or {}
    base = initial_state(book_id, cfg)
    for k, v in base.items():
        state.setdefault(k, v)
    return state


def save_state(book_id: str, state: dict[str, Any]) -> None:
    atomic_write(state_path(book_id), json.dumps(state, indent=2, sort_keys=True) + "\n")


# --------------------------------------------------------------------------- macro gate

def news_pressure(hours: int = 24) -> dict[str, int]:
    """Count newsflow artifacts by category over the last N hours.

    Pure CONTEXT — it is displayed and banked, never used to open or block a trade. There is
    no evidence yet that headline volume predicts anything, and inventing a threshold would
    be exactly the unfounded gate this desk keeps killing. Banking it now is what makes that
    claim testable later, the same way day_gate_ledger.jsonl was started for macro_gated.
    """
    out = {"geo": 0, "mkt": 0, "official": 0, "total": 0}
    if not NEWSFLOW_ARTIFACTS.exists():
        return out
    cutoff = dt.datetime.now().timestamp() - hours * 3600
    for f in NEWSFLOW_ARTIFACTS.glob("*.md"):
        try:
            if f.stat().st_mtime < cutoff:
                continue
        except OSError:
            continue
        n = f.name
        if n.startswith("geo_"):
            out["geo"] += 1
        elif n.startswith("mkt_"):
            out["mkt"] += 1
        elif n.startswith(("cb_", "data_", "energy_")):
            out["official"] += 1
        out["total"] += 1
    return out


def _raw_bias(tags: list[str], vix: float | None, cfg: dict[str, Any]) -> tuple[str | None, str]:
    """The instantaneous read, before hysteresis. Returns (bias, reason).

    Taxonomy is config-driven because the original hard-coded one could not use the intel it
    collected: measured over 71 readings, `risk_off` never fired once, because the tags that
    actually occur were not in the stress list and the risk_off branch needed VIX>=20 against
    an observed maximum of 16.1.
    """
    off_pre = tuple(cfg.get("risk_off_tags") or ())
    ignored = tuple(cfg.get("ignored_tags") or ())
    risk_off = [t for t in tags if t.startswith(off_pre)]
    vetoing = [t for t in tags if not t.startswith(off_pre) and not t.startswith(ignored)]

    if vix is not None and vix >= fnum(cfg.get("vix_risk_off"), 20.0):
        return "risk_off", f"VIX {vix:.1f} >= {fnum(cfg.get('vix_risk_off'), 20.0):.0f}"
    if risk_off:
        return "risk_off", risk_off[0]
    if vetoing:
        return None, f"unclassified tag(s): {'; '.join(t[:38] for t in vetoing[:2])}"
    if vix is None:
        return None, "no VIX reading"
    # Schmitt trigger — a single threshold on a series living in a 1.8pt band is a coin flip.
    enter, exit_ = fnum(cfg.get("vix_calm_max"), 16.0), fnum(cfg.get("vix_calm_exit"), 17.0)
    if vix < enter:
        return "risk_on", f"calm tape: VIX {vix:.1f} < {enter:.0f}"
    if vix < exit_:
        return "hold", f"VIX {vix:.1f} in the {enter:.0f}-{exit_:.0f} hysteresis band"
    return None, f"VIX {vix:.1f} >= {exit_:.0f}, not calm"


def _apply_hysteresis(raw: str | None, cfg: dict[str, Any],
                      today: str | None = None) -> tuple[str | None, str]:
    """Hold the previous state until a new read confirms on N consecutive sessions.

    On 2026-08-19 a one-day gold spike closed the gate and force-exited all three swing
    positions for -$1.26; it reopened the next morning. Each flip is a paid round trip, so a
    state change has to earn it.
    """
    need = int(cfg.get("confirm_sessions", 2))
    # Exclude TODAY's own row. log_gate is idempotent per date, so every run rewrites it —
    # comparing against it would make the gate chase itself within a single session and let
    # the state drift on re-runs. Hysteresis must only ever look at PRIOR sessions.
    today = today or dt.datetime.now(ET).date().isoformat()
    history = [r for r in read_jsonl(GATE_LEDGER)
               if r.get("date") and str(r["date"]) < today]
    history.sort(key=lambda r: str(r.get("date")))
    prev = history[-1].get("bias") if history else None

    if raw == "hold":                      # inside the hysteresis band — keep what we had
        return prev, f"holding previous state ({prev or 'closed'}) inside the VIX band"
    if raw == prev:
        return raw, "unchanged"
    # Count how many of the most recent DISTINCT sessions already raw-agreed with this read.
    agree = 0
    for r in reversed(history):
        if r.get("raw_bias") == raw:
            agree += 1
        else:
            break
    if agree + 1 >= need:
        return raw, f"confirmed on {agree + 1} consecutive session(s)"
    return prev, (f"pending: {raw or 'closed'} seen {agree + 1}/{need} session(s), "
                  f"holding {prev or 'closed'}")


def read_gate() -> dict[str, Any]:
    """Snapshot the macro gate from the intel the bot already collects.

    Inputs: `world_intel_snapshot.json` (risk_tags + VIX) and the newest row of
    `cb_events_daily.jsonl` (live guardian prices). Taxonomy and hysteresis come from
    `day_trade_config.json.gate` so that tuning them rotates config_hash and opens a fresh
    trials family — this is a hypothesis under test, not a settled rule.

    Returns {"allow", "bias", "raw_bias", "reasons", "vix", "guardians", "date"}.
    """
    gate: dict[str, Any] = {
        "date": dt.datetime.now(ET).date().isoformat(),
        "allow": False, "bias": None, "raw_bias": None, "reasons": [],
        "vix": None, "guardians": {}, "risk_tags": [], "news_pressure": {},
        "sources": {"world_intel": False, "cb_events": False},
    }

    cfg = (read_json(CONFIG, {}) or {}).get("gate", {}) or {}
    world = read_json(WORLD_INTEL, {}) or {}
    if world:
        gate["sources"]["world_intel"] = True
        tags = list(world.get("risk_tags") or [])
        gate["risk_tags"] = tags
        for q in world.get("quotes") or []:
            if q.get("key") == "vix" and q.get("ok"):
                gate["vix"] = fnum(q.get("price"), None)

    rows = read_jsonl(CB_EVENTS)
    if rows:
        gate["sources"]["cb_events"] = True
        gate["guardians"] = dict(rows[-1].get("guardians") or {})

    # Context only — see news_pressure(). Never consulted by the allow/bias decision below.
    gate["news_pressure"] = news_pressure()

    if not gate["sources"]["world_intel"]:
        gate["reasons"].append("no world_intel snapshot — gate closed")
        return gate

    tags = gate["risk_tags"]
    vix = gate["vix"]

    # A "nochange" guardian falling means the market is pricing a policy surprise. That is
    # exactly the regime where a naive directional swing bet is least defensible, so it
    # closes the gate outright — ahead of, and immune to, the hysteresis below.
    unsettled = [n for n, p in gate["guardians"].items()
                 if "nochange" in n and fnum(p, 1.0) < 0.60]
    if unsettled:
        gate["raw_bias"] = None
        gate["reasons"].append(f"policy unsettled: {', '.join(sorted(unsettled))} < 0.60")
        return gate

    raw, why = _raw_bias(tags, vix, cfg)
    gate["raw_bias"] = None if raw in (None, "hold") else raw
    effective, hyst = _apply_hysteresis(raw, cfg)

    gate["bias"] = effective
    gate["allow"] = effective in ("risk_on", "risk_off")
    gate["reasons"].append(why)
    if hyst != "unchanged":
        gate["reasons"].append(hyst)
    return gate


def log_gate(gate: dict[str, Any]) -> None:
    """Bank the gate state daily so macro_gated becomes backtestable in ~60 days.

    Idempotent per date: the ledger keeps one row per session.
    """
    rows = [r for r in read_jsonl(GATE_LEDGER) if r.get("date") != gate["date"]]
    rows.append({k: v for k, v in gate.items() if k != "reasons"} | {"reasons": gate["reasons"]})
    rows.sort(key=lambda r: str(r.get("date")))
    atomic_write(GATE_LEDGER, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))


# --------------------------------------------------------------------------- signals
# Every signal is causal: it sees `bars` up to and including the decision bar, and the
# engine fills at the NEXT bar's open. Nothing reads a price it could not have known.

def sig_orb_breakout(bars, cfg, ctx):
    n = int(cfg.get("opening_range_minutes", 30) // 5)
    if len(bars) <= n:
        return None
    orb = md.opening_range(bars, int(cfg.get("opening_range_minutes", 30)))
    if not orb:
        return None
    hi, lo = orb
    last = bars[-1]
    rng_pct = (hi - lo) / last["c"] * 100 if last["c"] else 0.0
    if rng_pct < fnum(cfg.get("min_range_pct"), 0.05):
        return None
    a = md.atr(bars, int(cfg.get("atr_period", 14)))
    if not a or a <= 0:
        return None
    if last["c"] > hi:
        return {"side": "LONG", "atr": a, "why": f"break above OR high {hi:.2f}"}
    if last["c"] < lo:
        return {"side": "SHORT", "atr": a, "why": f"break below OR low {lo:.2f}"}
    return None


def sig_vwap_reversion(bars, cfg, ctx):
    warm = int(cfg.get("warmup_bars", 24))
    if len(bars) < warm:
        return None
    vw = md.vwap(bars)
    a = md.atr(bars, int(cfg.get("atr_period", 14)))
    if not vw or not a or a <= 0:
        return None
    look = int(cfg.get("z_lookback", 20))
    devs = [b["c"] - vw for b in bars[-look:]]
    z = md.zscore(bars[-1]["c"] - vw, devs)
    if z is None:
        return None
    entry_z = fnum(cfg.get("z_entry"), 2.0)
    if z <= -entry_z:
        return {"side": "LONG", "atr": a, "target_px": vw, "why": f"z {z:.2f} below VWAP"}
    if z >= entry_z:
        return {"side": "SHORT", "atr": a, "target_px": vw, "why": f"z {z:.2f} above VWAP"}
    return None


def sig_gap_fade(bars, cfg, ctx):
    prior = ctx.get("prior_close")
    if not prior:
        return None
    if len(bars) < int(cfg.get("confirm_bars", 3)):
        return None
    if len(bars) > int(cfg.get("confirm_bars", 3)):
        return None  # decide once, right after the confirm window
    a = md.atr(bars, int(cfg.get("atr_period", 14))) or (bars[-1]["h"] - bars[-1]["l"])
    if not a or a <= 0:
        return None
    open_px = bars[0]["o"]
    gap_pct = (open_px - prior) / prior * 100
    lo, hi = fnum(cfg.get("min_gap_pct"), 0.4), fnum(cfg.get("max_gap_pct"), 3.0)
    if lo <= gap_pct <= hi:
        return {"side": "SHORT", "atr": a, "target_px": prior, "why": f"fade +{gap_pct:.2f}% gap"}
    if -hi <= gap_pct <= -lo:
        return {"side": "LONG", "atr": a, "target_px": prior, "why": f"fade {gap_pct:.2f}% gap"}
    return None


SIGNALS = {
    "orb_breakout": sig_orb_breakout,
    "vwap_reversion": sig_vwap_reversion,
    "gap_fade": sig_gap_fade,
}


# --------------------------------------------------------------------------- execution

def size_position(bankroll: float, entry: float, stop: float, risk: dict[str, Any]) -> float:
    """Risk-based sizing: risk_pct of bankroll across the distance to the stop, then
    capped by max_position_pct of bankroll. Fractional shares (paper)."""
    per_share = abs(entry - stop)
    if per_share <= 0 or entry <= 0:
        return 0.0
    risk_dollars = bankroll * fnum(risk.get("risk_pct_per_trade"), 0.01)
    qty = risk_dollars / per_share
    cap_notional = bankroll * fnum(risk.get("max_position_pct"), 0.35)
    qty = min(qty, cap_notional / entry)
    return round(max(qty, 0.0), 4)


def trade_costs(entry: float, exit_px: float, qty: float, costs: dict[str, Any]) -> float:
    bps = fnum(costs.get("slippage_bps"), 2.0) / 10000.0
    commission = fnum(costs.get("commission_per_trade"), 0.0)
    return round((entry * qty * bps) + (exit_px * qty * bps) + 2 * commission, 4)


def _check_exit(pos, bar, force_flat: bool):
    """Stop is checked BEFORE target: when a single bar spans both, we assume the loss.
    Optimistic intrabar ordering is how paper sims manufacture edges that do not exist."""
    if force_flat:
        return bar["c"], "session_close"
    if pos["side"] == "LONG":
        if bar["l"] <= pos["stop"]:
            return pos["stop"], "stop"
        if pos.get("target") and bar["h"] >= pos["target"]:
            return pos["target"], "target"
    else:
        if bar["h"] >= pos["stop"]:
            return pos["stop"], "stop"
        if pos.get("target") and bar["l"] <= pos["target"]:
            return pos["target"], "target"
    return None


def _close_position(pos, exit_px, reason, bar, costs):
    qty = pos["qty"]
    gross = (exit_px - pos["entry_price"]) * qty
    if pos["side"] == "SHORT":
        gross = -gross
    fees = trade_costs(pos["entry_price"], exit_px, qty, costs)
    risk_per_share = abs(pos["entry_price"] - pos["stop"])
    closed = dict(pos)
    closed.update({
        "status": "closed",
        "exit_price": round(exit_px, 4),
        "exit_time": bar["dt"].isoformat(),
        "exit_reason": reason,
        "gross_pnl": round(gross, 4),
        "costs": fees,
        "realized_pnl": round(gross - fees, 4),
        "r_multiple": round((gross - fees) / (risk_per_share * qty), 3)
        if risk_per_share > 0 and qty > 0 else None,
    })
    return closed


def _open_position(book_id, symbol, session, sig, bar, cfg, bankroll, risk, seq):
    entry = bar["o"]
    a = sig["atr"]
    # Floor the stop at a fixed % of price. Cost drag on the risk unit is
    # 2*bps / stop_width_pct and is INDEPENDENT of position size (qty cancels), so a stop
    # that is tight in percentage terms hands a fixed fraction of every 1R to fees no
    # matter how small you trade. Measured 2026-08-18: a 1-ATR 5m stop on SPY is 0.081%
    # of price, which is 50% of 1R at 2bps/side. The floor is expressed in the same units
    # as the cost model so it self-adjusts across symbols and volatility.
    stop_dist = max(a * fnum(cfg.get("stop_atr"), 1.0),
                    fnum(risk.get("min_stop_pct"), 0.0) * entry)
    if stop_dist <= 0:
        return None
    stop = entry - stop_dist if sig["side"] == "LONG" else entry + stop_dist
    target = sig.get("target_px")
    if target is None and cfg.get("target_r"):
        r = fnum(cfg.get("target_r"), 1.5)
        target = entry + r * stop_dist if sig["side"] == "LONG" else entry - r * stop_dist
    qty = size_position(bankroll, entry, stop, risk)
    if qty <= 0:
        return None
    return {
        "ticket": f"{book_id}-{symbol}-{session.replace('-', '')}-{seq}",
        "book_id": book_id,
        "symbol": symbol,
        "session": session,
        "side": sig["side"],
        "entry_price": round(entry, 4),
        "entry_time": bar["dt"].isoformat(),
        "qty": qty,
        "stop": round(stop, 4),
        "target": round(target, 4) if target else None,
        "status": "open",
        "reason": sig.get("why", ""),
    }


def replay_intraday_session(book_id, cfg, symbol, day_bars, session, bankroll,
                            costs, risk, ctx) -> list[dict[str, Any]]:
    """Replay one finished session bar-by-bar. Signals see only prior bars; fills happen
    at the next bar's open; anything still open is flattened on the 15:55 bar."""
    reg = md.regular_session(day_bars)
    if len(reg) < 6:
        return []
    signal = SIGNALS[cfg["strategy"]]
    max_new = int(cfg.get("max_new_per_session", 2))

    trades: list[dict[str, Any]] = []
    pos = None
    n_new = 0
    idx = 0
    while idx < len(reg):
        bar = reg[idx]
        if pos is not None:
            force = bar["dt"].time() >= SESSION_FLAT or idx == len(reg) - 1
            ex = _check_exit(pos, bar, force)
            if ex:
                trades.append(_close_position(pos, ex[0], ex[1], bar, costs))
                pos = None
        if (pos is None and n_new < max_new
                and bar["dt"].time() <= SESSION_LAST_ENTRY and idx + 1 < len(reg)):
            sig = signal(reg[:idx + 1], cfg, ctx)
            if sig:
                pos = _open_position(book_id, symbol, session, sig, reg[idx + 1],
                                     cfg, bankroll, risk, n_new + 1)
                if pos:
                    n_new += 1
                    idx += 1          # entry bar — its own exit is checked next loop
                    continue
        idx += 1

    if pos is not None:
        trades.append(_close_position(pos, reg[-1]["c"], "session_close", reg[-1], costs))
    return trades


# --------------------------------------------------------------------------- metrics

def book_metrics(closed: list[dict[str, Any]], starting: float) -> dict[str, Any]:
    n = len(closed)
    out: dict[str, Any] = {
        "n": n, "wins": 0, "losses": 0, "win_rate": None, "avg_win": None, "avg_loss": None,
        "expectancy": None, "profit_factor": None, "breakeven_win_rate": None,
        "gross_pnl": 0.0, "costs": 0.0, "realized_pnl": 0.0, "return_pct": 0.0,
        "max_drawdown": 0.0, "sharpe": None,
        "cost_drag": None, "stop_width_pct": None,
    }
    if n == 0:
        return out

    pnls = [fnum(t.get("realized_pnl"), 0.0) for t in closed]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p <= 0]
    out["wins"], out["losses"] = len(wins), len(losses)
    out["win_rate"] = round(len(wins) / n, 4)
    out["gross_pnl"] = round(sum(fnum(t.get("gross_pnl"), 0.0) for t in closed), 4)
    out["costs"] = round(sum(fnum(t.get("costs"), 0.0) for t in closed), 4)
    out["realized_pnl"] = round(sum(pnls), 4)
    out["return_pct"] = round(out["realized_pnl"] / starting * 100, 3) if starting else 0.0
    out["expectancy"] = round(sum(pnls) / n, 4)

    if wins:
        out["avg_win"] = round(sum(wins) / len(wins), 4)
    if losses:
        out["avg_loss"] = round(abs(sum(losses) / len(losses)), 4)

    gross_win = sum(wins)
    gross_loss = abs(sum(losses))
    out["profit_factor"] = round(gross_win / gross_loss, 3) if gross_loss > 0 else None

    # The bar a strategy must clear to be profitable at ITS OWN payoff ratio. For a
    # fat-tail-loss book like gap_fade this sits far above 0.5, which is the whole point.
    if out["avg_win"] and out["avg_loss"]:
        out["breakeven_win_rate"] = round(
            out["avg_loss"] / (out["avg_win"] + out["avg_loss"]), 4)

    eq = peak = 0.0
    dd = 0.0
    for p in pnls:
        eq += p
        peak = max(peak, eq)
        dd = max(dd, peak - eq)
    out["max_drawdown"] = round(dd, 4)

    if n >= 2:
        mean = sum(pnls) / n
        sd = md.stdev(pnls)
        if sd and sd > 0:
            out["sharpe"] = round(mean / sd * math.sqrt(252), 3)

    # Cost drag: what share of one risk unit is handed straight to fees. Measured rather
    # than assumed, so it stays honest if the cost model or the stop logic changes.
    drags, widths = [], []
    for t in closed:
        entry, stop, qty = (fnum(t.get("entry_price"), 0.0), fnum(t.get("stop"), 0.0),
                            fnum(t.get("qty"), 0.0))
        r = abs(entry - stop) * qty
        if r > 0 and entry > 0:
            drags.append(fnum(t.get("costs"), 0.0) / r)
            widths.append(abs(entry - stop) / entry)
    if drags:
        drags.sort(); widths.sort()
        out["cost_drag"] = round(drags[len(drags) // 2], 4)
        out["stop_width_pct"] = round(widths[len(widths) // 2], 5)
    return out


def verdict_for(book_id: str, cfg: dict[str, Any], m: dict[str, Any],
                record: bool, risk: dict[str, Any] | None = None,
                costs: dict[str, Any] | None = None,
                gate: dict[str, Any] | None = None) -> dict[str, Any]:
    """EDGE only if the book beats its costs AND its win rate survives the
    multiplicity-deflated Wilson bound against its own breakeven — never a flat 0.5,
    and never a raw win-rate the way paper_lab.summarize_book does it."""
    out = {"verdict": "COLD", "wilson": None, "wilson_deflated": None,
           "trials_n": None, "test_id": None, "bar": None, "cost_blocked": False}
    n = m["n"]
    if n == 0:
        return out
    if n < 20:
        out["verdict"] = "LEARNING"
    tid = (f"book={book_id}|tf={cfg.get('timeframe')}|stop={cfg.get('stop_atr')}"
           f"|target={cfg.get('target_r') or 'px'}|cfg={config_hash(cfg, risk, costs, gate)}")
    out["test_id"] = tid

    bar = m.get("breakeven_win_rate") or 0.5
    out["bar"] = round(bar, 4)
    phat = m["win_rate"] or 0.0

    if trials is None:
        return out
    try:
        N = trials.family_N(TRIALS_LANE, tid)
        out["trials_n"] = N
        out["wilson"] = round(trials.wilson_lower(phat, n), 4)
        out["wilson_deflated"] = round(trials.wilson_lower_deflated(phat, n, N), 4)
    except Exception as e:
        print(f"  (trials unavailable: {e})", file=sys.stderr)
        return out

    if n < 20:
        return out

    # A book cannot be called edgy while a large share of every risk unit goes to fees:
    # that is a property of the stop width, not of the signal, and no win rate redeems it.
    drag = m.get("cost_drag")
    out["cost_blocked"] = bool(drag is not None and drag > MAX_COST_DRAG)

    edge = ((m["expectancy"] or 0) > 0 and out["wilson_deflated"] > bar
            and not out["cost_blocked"])
    out["verdict"] = "EDGE" if edge else "NO_EDGE"
    if record:
        try:
            note = f"be={bar:.3f} wl={out['wilson_deflated']:.3f}"
            if drag is not None:
                note += f" drag={drag:.2f}"
            if out["cost_blocked"]:
                note += " cost-drag blocked: stop too tight vs slippage"
            trials.record(TRIALS_LANE, tid, n=n, stat=m["expectancy"],
                          verdict=out["verdict"], note=note)
        except Exception:
            pass
    return out


# --------------------------------------------------------------------------- run

def last_complete_session(bars: list[dict[str, Any]]) -> str | None:
    """Newest session that actually reached the 15:55 bar."""
    for day, day_bars in sorted(md.sessions(bars).items(), reverse=True):
        if any(b["dt"].time() >= SESSION_FLAT for b in md.regular_session(day_bars)):
            return day
    return None


def sized_bankrolls(books: dict[str, Any], lane_groups: dict[str, Any],
                    daily: float) -> dict[str, float]:
    """Split the paper cash across lane groups, then evenly within a group."""
    out: dict[str, float] = {}
    if daily <= 0:
        return {bid: fnum(c.get("starting_bankroll"), 500.0) for bid, c in books.items()}
    for gid, g in lane_groups.items():
        members = [b for b, c in books.items() if c.get("lane_group") == gid]
        if not members:
            continue
        share = daily * fnum(g.get("allocation_pct"), 0.0) / len(members)
        for b in members:
            out[b] = round(share, 2)
    for bid, c in books.items():
        out.setdefault(bid, fnum(c.get("starting_bankroll"), 500.0))
    return out


def mark_only(cfg_all: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    """Intraday refresh: re-read the macro gate and mark open positions to live prices.

    Deliberately does NOT trade, settle, record a trials verdict, or advance `last_session`.
    The books only act at the 16:10 post-close run; this exists so the desk shows live
    movement between those runs instead of a number frozen since the close.
    """
    books = cfg_all.get("books", {})
    lane_groups = cfg_all.get("lane_groups", {})
    costs = cfg_all.get("costs", {})
    budget = read_json(BUDGET, {}) or {}
    allocations = sized_bankrolls(books, lane_groups, fnum(budget.get("daily_amount"), 0.0))

    gate = read_gate()
    if not dry_run:
        log_gate(gate)

    ref = md.fetch_bars("SPY", rng="5d", interval="5m")
    session = last_complete_session(ref)

    results, unrealized_total = [], 0.0
    for book_id, cfg in books.items():
        state = load_state(book_id, cfg)
        unrealized_total += mark_open_positions(state, costs)
        if not dry_run:
            save_state(book_id, state)
        m = book_metrics(state["closed_positions"], fnum(state["starting_bankroll"], 500.0))
        v = verdict_for(book_id, cfg, m, record=False,
                        risk=cfg_all.get("risk", {}), costs=costs,
                        gate=cfg_all.get("gate"))
        results.append({
            "id": book_id, "label": cfg.get("label", book_id),
            "lane_group": cfg.get("lane_group", "intraday"),
            "timeframe": cfg.get("timeframe"), "strategy": cfg.get("strategy"),
            "backtestable": cfg.get("backtestable", True),
            "starting_bankroll": fnum(state["starting_bankroll"], 500.0),
            "bankroll": fnum(state["bankroll"], 0.0),
            "daily_allocation": allocations.get(book_id),
            "open_count": len(state.get("open_positions") or []),
            "open_positions": (state.get("open_positions") or [])[-8:],
            "traded_this_session": 0,
            "config_hash": config_hash(cfg, cfg_all.get("risk", {}), costs,
                                       cfg_all.get("gate")),
            "retuned": False, "note": "live mark — books trade at the 16:10 close",
            "metrics": m, **v,
        })

    open_positions = [p for b in results for p in (b.get("open_positions") or [])]
    return {"session": session, "gate": gate, "books": results, "new_trades": [],
            "capital_plan": budget, "lane_groups": lane_groups,
            "allocations": allocations, "open_positions": open_positions,
            "unrealized_pnl": round(unrealized_total, 4), "marked": True}


def run_books(cfg_all: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    books = cfg_all.get("books", {})
    lane_groups = cfg_all.get("lane_groups", {})
    costs = cfg_all.get("costs", {})
    risk = cfg_all.get("risk", {})
    universe = cfg_all.get("universe", {})

    budget = read_json(BUDGET, {}) or {}
    daily = fnum(budget.get("daily_amount"), 0.0)
    allocations = sized_bankrolls(books, lane_groups, daily)

    gate = read_gate()
    if not dry_run:
        log_gate(gate)

    # One reference series fixes the session date for every book.
    ref = md.fetch_bars("SPY", rng="5d", interval="5m")
    session = last_complete_session(ref)

    results: list[dict[str, Any]] = []
    new_trades: list[dict[str, Any]] = []

    for book_id, cfg in books.items():
        state = load_state(book_id, cfg)
        state["daily_allocation"] = allocations.get(book_id)

        # A config change resets the hypothesis family; say so rather than blending.
        cur_hash = config_hash(cfg, risk, costs, cfg_all.get("gate"))
        retuned = state.get("config_hash") not in (None, cur_hash)
        state["config_hash"] = cur_hash

        trades: list[dict[str, Any]] = []
        note = ""

        if cfg.get("lane_group") == "swing":
            trades, note = run_swing_book(book_id, cfg, state, gate, universe, costs, risk, session)
        elif state.get("last_session") == session:
            note = f"already ran for session {session}"
        elif session is None:
            note = "no complete session available"
        else:
            for symbol in universe.get("intraday", []):
                try:
                    bars = md.fetch_bars(symbol, rng="5d", interval="5m")
                except md.MarketDataError as e:
                    note = f"{symbol}: {e}"
                    continue
                by_day = md.sessions(bars)
                day_bars = by_day.get(session)
                if not day_bars:
                    continue
                days = sorted(by_day)
                prior_close = None
                if session in days and days.index(session) > 0:
                    prev = md.regular_session(by_day[days[days.index(session) - 1]])
                    prior_close = prev[-1]["c"] if prev else None
                ctx = {"prior_close": prior_close, "gate": gate}
                trades += replay_intraday_session(
                    book_id, cfg, symbol, day_bars, session,
                    fnum(state.get("bankroll"), 500.0), costs, risk, ctx)
            state["last_session"] = session

        for t in trades:
            state["closed_positions"].append(t)
            state["bankroll"] = round(fnum(state["bankroll"], 0.0)
                                      + fnum(t.get("realized_pnl"), 0.0), 4)
            state["realized_pnl"] = round(fnum(state["realized_pnl"], 0.0)
                                          + fnum(t.get("realized_pnl"), 0.0), 4)
        state["closed_positions"] = state["closed_positions"][-400:]
        peak = max(fnum(state.get("peak_bankroll"), 0.0), fnum(state["bankroll"], 0.0))
        state["peak_bankroll"] = peak
        if peak > 0:
            state["max_drawdown"] = round(
                max(fnum(state.get("max_drawdown"), 0.0),
                    (peak - fnum(state["bankroll"], 0.0)) / peak), 4)
        state["last_run_at"] = now_utc_iso()

        m = book_metrics(state["closed_positions"], fnum(state["starting_bankroll"], 500.0))
        v = verdict_for(book_id, cfg, m, record=not dry_run, risk=risk, costs=costs,
                        gate=cfg_all.get("gate"))

        if session and (not state.get("history") or state["history"][-1].get("session") != session):
            state.setdefault("history", []).append({
                "session": session, "bankroll": state["bankroll"],
                "closed": len(state["closed_positions"]), "opened": len(trades),
            })
            state["history"] = state["history"][-180:]

        if not dry_run:
            save_state(book_id, state)
        new_trades += trades

        results.append({
            "id": book_id,
            "label": cfg.get("label", book_id),
            "lane_group": cfg.get("lane_group", "intraday"),
            "timeframe": cfg.get("timeframe"),
            "strategy": cfg.get("strategy"),
            "backtestable": cfg.get("backtestable", True),
            "starting_bankroll": fnum(state["starting_bankroll"], 500.0),
            "bankroll": fnum(state["bankroll"], 0.0),
            "daily_allocation": allocations.get(book_id),
            "open_count": len(state.get("open_positions") or []),
            "open_positions": (state.get("open_positions") or [])[-8:],
            "traded_this_session": len(trades),
            "config_hash": cur_hash,
            "retuned": retuned,
            "note": note,
            "metrics": m,
            **v,
        })

    open_positions = [p for b in results for p in (b.get("open_positions") or [])]
    return {"session": session, "gate": gate, "books": results,
            "new_trades": new_trades, "capital_plan": budget,
            "lane_groups": lane_groups, "allocations": allocations,
            "open_positions": open_positions}


def run_swing_book(book_id, cfg, state, gate, universe, costs, risk, session_date=None):
    """Daily-bar book. Marks and exits existing positions first, then may open one new
    position at the latest close (a market-on-close fill), gated by the macro read."""
    notes = []
    opened_closed: list[dict[str, Any]] = []
    still_open: list[dict[str, Any]] = []

    symbols = universe.get("swing", [])
    latest: dict[str, list[dict[str, Any]]] = {}
    for s in symbols:
        try:
            latest[s] = md.fetch_bars(s, rng="6mo", interval="1d")
        except md.MarketDataError as e:
            notes.append(f"{s}: {e}")

    for pos in state.get("open_positions") or []:
        bars = latest.get(pos["symbol"])
        if not bars:
            still_open.append(pos)
            continue
        bar = bars[-1]
        if bar["dt"].isoformat() == pos.get("entry_time"):
            still_open.append(pos)
            continue
        held = len([b for b in bars if b["dt"].isoformat() > pos["entry_time"]])
        force = held >= int(cfg.get("max_hold_days", 10))
        ex = _check_exit(pos, bar, force)
        if not ex and gate.get("bias") != pos.get("gate_bias"):
            ex = (bar["c"], "gate_exit")
        if ex:
            opened_closed.append(_close_position(pos, ex[0], ex[1], bar, costs))
        else:
            still_open.append(pos)

    state["open_positions"] = still_open

    if not gate.get("allow"):
        notes.append("gate closed: " + "; ".join(gate.get("reasons") or []))
        return opened_closed, " | ".join(notes)

    room = int(cfg.get("max_open", 3)) - len(still_open)
    budget_new = min(room, int(cfg.get("max_new_per_session", 1)))
    if budget_new <= 0:
        notes.append("at max_open")
        return opened_closed, " | ".join(notes)

    bias = gate.get("bias")
    wanted = DEFENSIVE if bias == "risk_off" else RISK_ON_SYMBOLS
    held_syms = {p["symbol"] for p in still_open}
    for symbol in symbols:
        if budget_new <= 0:
            break
        if symbol in held_syms or symbol not in wanted:
            continue
        bars = latest.get(symbol)
        if not bars or len(bars) < 20:
            continue
        a = md.atr(bars, int(cfg.get("atr_period", 14)))
        if not a or a <= 0:
            continue
        bar = bars[-1]
        # Refuse a stale bar. Yahoo's daily series lags intraday, so an off-schedule run
        # can see a close from two sessions ago and enter on it — which is exactly how the
        # 2026-08-14 SPY entry happened during a manual 08:16 run. The scheduled 16:10 path
        # is unaffected.
        if session_date and bar["date"] < session_date:
            notes.append(f"{symbol}: stale daily bar {bar['date']} < {session_date}, skipped")
            continue
        sig = {"side": "LONG", "atr": a, "why": f"macro {bias}: {(gate.get('reasons') or [''])[0]}"}
        pos = _open_position(book_id, symbol, bar["date"], sig, {"o": bar["c"], "dt": bar["dt"]},
                             cfg, fnum(state.get("bankroll"), 500.0), risk,
                             len(still_open) + 1)
        if pos:
            pos["gate_bias"] = bias
            state["open_positions"].append(pos)
            budget_new -= 1
            notes.append(f"opened {symbol} ({bias})")
    return opened_closed, " | ".join(notes)


# --------------------------------------------------------------------------- live marks

def mark_open_positions(state: dict[str, Any], costs: dict[str, Any]) -> float:
    """Mark a book's open positions to the latest trade price.

    Only swing books ever carry exposure — intraday books are force-flat on the 15:55 bar —
    so in practice this moves the macro book. Unrealized P&L lives on the position dict and
    is never folded into `bankroll`: cash moves at exit, the same discipline paper_lab uses.
    Exit costs are subtracted so an open mark is comparable to a realized one.
    """
    total = 0.0
    for pos in state.get("open_positions") or []:
        try:
            bars = md.fetch_bars(pos["symbol"], rng="1d", interval="5m")
        except md.MarketDataError as e:
            pos["mark_error"] = str(e)
            continue
        last = bars[-1]
        px, qty = last["c"], fnum(pos.get("qty"), 0.0)
        gross = (px - fnum(pos.get("entry_price"), 0.0)) * qty
        if pos.get("side") == "SHORT":
            gross = -gross
        fees = trade_costs(fnum(pos.get("entry_price"), 0.0), px, qty, costs)
        pos["current_price"] = round(px, 4)
        pos["marked_at"] = last["dt"].isoformat()
        pos["unrealized_pnl"] = round(gross - fees, 4)
        pos.pop("mark_error", None)
        total += gross - fees
    return round(total, 4)


# --------------------------------------------------------------------------- daily rollup

def session_rollup(session: str, gate: dict[str, Any],
                   open_positions: list[dict[str, Any]],
                   extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """Aggregate one session out of the append-only trade ledger.

    The ledger already carries `session`, `entry_time`/`exit_time` (ET with offset) and the
    P&L split on every row, so this is pure aggregation — nothing new is captured. It exists
    because `day_trade_summary.json` is an all-time snapshot: without this file there is no
    way to answer "what did today make?" without hand-querying the ledger.
    """
    rows = [r for r in read_jsonl(LEDGER) if r.get("session") == session]
    # This run's trades are not on disk yet (and under --dry-run never will be), so merge
    # them in. Ticket is unique per book/symbol/session/sequence, so it is a safe key.
    seen = {r.get("ticket") for r in rows}
    for t in extra or []:
        if t.get("session") == session and t.get("ticket") not in seen:
            rows.append(t)
            seen.add(t.get("ticket"))
    by_book: dict[str, Any] = {}
    by_exit: dict[str, int] = {}
    for r in rows:
        b = by_book.setdefault(r.get("book_id", "?"),
                               {"n": 0, "wins": 0, "gross": 0.0, "costs": 0.0, "net": 0.0})
        b["n"] += 1
        b["wins"] += 1 if fnum(r.get("realized_pnl"), 0.0) > 0 else 0
        b["gross"] = round(b["gross"] + fnum(r.get("gross_pnl"), 0.0), 4)
        b["costs"] = round(b["costs"] + fnum(r.get("costs"), 0.0), 4)
        b["net"] = round(b["net"] + fnum(r.get("realized_pnl"), 0.0), 4)
        by_exit[r.get("exit_reason", "?")] = by_exit.get(r.get("exit_reason", "?"), 0) + 1

    pnls = [fnum(r.get("realized_pnl"), 0.0) for r in rows]
    entries = sorted(r.get("entry_time") or "" for r in rows)
    exits = sorted(r.get("exit_time") or "" for r in rows)
    return {
        "session": session,
        "date": dt.datetime.now(ET).date().isoformat(),
        "generated_at": now_utc_iso(),
        "first_entry_at": entries[0] if entries else None,
        "last_exit_at": exits[-1] if exits else None,
        "trades": len(rows),
        "wins": sum(1 for p in pnls if p > 0),
        "losses": sum(1 for p in pnls if p <= 0),
        "gross_pnl": round(sum(fnum(r.get("gross_pnl"), 0.0) for r in rows), 4),
        "costs": round(sum(fnum(r.get("costs"), 0.0) for r in rows), 4),
        "realized_pnl": round(sum(pnls), 4),
        "by_book": by_book,
        "by_exit": by_exit,
        "open_positions": len(open_positions),
        "gate": {"allow": gate.get("allow"), "bias": gate.get("bias"), "vix": gate.get("vix")},
    }


def log_session(row: dict[str, Any]) -> None:
    """One row per session, idempotent — same upsert shape cb_patterns uses for its
    daily rollup, so re-running the lane never duplicates a day."""
    rows = [r for r in read_jsonl(DAILY) if r.get("session") != row["session"]]
    rows.append(row)
    rows.sort(key=lambda r: str(r.get("session")))
    atomic_write(DAILY, "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))


# --------------------------------------------------------------------------- output

def build_summary(run: dict[str, Any], dry_run: bool) -> dict[str, Any]:
    books = run["books"]
    total_realized = round(sum(b["metrics"]["realized_pnl"] for b in books), 4)
    total_trades = sum(b["metrics"]["n"] for b in books)
    groups = []
    for gid, g in (run["lane_groups"] or {}).items():
        members = [b for b in books if b["lane_group"] == gid]
        groups.append({
            "id": gid,
            "label": g.get("label", gid),
            "allocation_pct": fnum(g.get("allocation_pct"), 0.0),
            "description": g.get("description"),
            "book_count": len(members),
            "realized_pnl": round(sum(b["metrics"]["realized_pnl"] for b in members), 4),
            "trades": sum(b["metrics"]["n"] for b in members),
        })
    return {
        "date": dt.datetime.now(ET).date().isoformat(),
        "generated_at": now_utc_iso(),
        "mode": "day_trade_paper_lab",
        "session_totals": run.get("session_totals"),
        "unrealized_pnl": run.get("unrealized_pnl"),
        "marked": bool(run.get("marked")),
        "dry_run": dry_run,
        "session": run["session"],
        "source_note": ("Keyless Yahoo chart reads, paper only. Intraday books replay the "
                        "finished session bar-by-bar with next-bar fills; stop is assumed "
                        "before target when a bar spans both."),
        "capital_plan": run["capital_plan"],
        "gate": run["gate"],
        "lane_groups": groups,
        "books": books,
        "totals": {
            "realized_pnl": total_realized,
            "trades": total_trades,
            "books": len(books),
            "edge_books": sum(1 for b in books if b["verdict"] == "EDGE"),
        },
    }


def text_summary(s: dict[str, Any]) -> str:
    L = [f"📈 DAY-TRADE PAPER LAB — {s['date']}  (session {s['session'] or 'n/a'})"]
    g = s["gate"]
    L.append(f"   macro gate: {'OPEN' if g['allow'] else 'CLOSED'}"
             f"{' / ' + g['bias'] if g.get('bias') else ''}"
             f" — {'; '.join(g.get('reasons') or []) or 'no reason'}")
    L.append("")
    for grp in s["lane_groups"]:
        L.append(f"── {grp['label'].upper()} ── ({grp['book_count']} book(s), "
                 f"{grp['trades']} trades, ${grp['realized_pnl']:+,.2f})")
        for b in [x for x in s["books"] if x["lane_group"] == grp["id"]]:
            m = b["metrics"]
            wr = f"{m['win_rate']*100:.0f}%" if m["win_rate"] is not None else "–"
            be = f"{b['bar']*100:.0f}%" if b.get("bar") else "–"
            drag = (f"{m['cost_drag']*100:.0f}%" if m.get("cost_drag") is not None else "–")
            flag = " ⚠️cost" if b.get("cost_blocked") else ""
            L.append(f"   {b['label']:<26} {b['verdict']:<9} n={m['n']:<4} "
                     f"win={wr:<5} be={be:<5} P&L=${m['realized_pnl']:+,.2f} "
                     f"exp=${m['expectancy'] or 0:+.3f} drag={drag}{flag}")
            if b.get("note"):
                L.append(f"      ↳ {b['note']}")
        L.append("")
    t = s["totals"]
    st = s.get("session_totals") or {}
    L.append(f"   session {s['session']}: {st.get('trades', 0)} trades, "
             f"${fnum(st.get('realized_pnl'), 0.0):+.2f} "
             f"(all time: {t['trades']} trades, ${t['realized_pnl']:+.2f})")
    L.append(f"[DAYTRADE] date={s['date']} session={s['session']} books={t['books']} "
             f"session_trades={st.get('trades', 0)} "
             f"session_pnl={fnum(st.get('realized_pnl'), 0.0):+.2f} "
             f"trades={t['trades']} pnl={t['realized_pnl']:+.2f} edge={t['edge_books']} "
             f"gate={'open' if g['allow'] else 'closed'}")
    return "\n".join(L)


def main() -> int:
    ap = argparse.ArgumentParser(description="Paper day-trading lab (ETFs, paper only)")
    ap.add_argument("command", nargs="?", default="run", choices=["run", "report"])
    ap.add_argument("--dry-run", action="store_true", help="compute and print, write nothing")
    ap.add_argument("--mark", action="store_true",
                    help="intraday refresh: re-read the gate + mark open positions, never trade")
    ap.add_argument("--backtest", action="store_true",
                    help="firewalled replay -> day_trade_backtest.json (never evidence)")
    ap.add_argument("--daily-budget", type=parse_amount,
                    help="set paper cash (writes day_trade_budget.json)")
    a = ap.parse_args()

    cfg_all = read_json(CONFIG, {}) or {}
    if not cfg_all.get("books"):
        print(f"no books configured in {CONFIG}", file=sys.stderr)
        return 1

    dry = a.dry_run or a.command == "report"

    if a.backtest:
        import day_trade_backtest
        out = day_trade_backtest.run(cfg_all)
        if not dry:
            atomic_write(BACKTEST_JSON, json.dumps(out, indent=2, sort_keys=True) + "\n")
        print(day_trade_backtest.text(out))
        return 0

    if a.daily_budget is not None and not dry:
        budget = read_json(BUDGET, {}) or {}
        budget.update({"daily_amount": a.daily_budget, "updated_at": now_utc_iso()})
        atomic_write(BUDGET, json.dumps(budget, indent=2, sort_keys=True) + "\n")

    run = mark_only(cfg_all, dry) if a.mark else run_books(cfg_all, dry)
    if run.get("session"):
        run["session_totals"] = session_rollup(
            run["session"], run["gate"], run.get("open_positions") or [],
            extra=run.get("new_trades") or [])
        if not dry:
            log_session(run["session_totals"])
    summary = build_summary(run, dry)
    text = text_summary(summary)

    if not dry:
        atomic_write(SUMMARY_JSON, json.dumps(summary, indent=2, sort_keys=True) + "\n")
        atomic_write(SUMMARY_TXT, text + "\n")
        if run["new_trades"]:
            with open(LEDGER, "a") as f:
                for t in run["new_trades"]:
                    f.write(json.dumps(t, sort_keys=True) + "\n")

    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
