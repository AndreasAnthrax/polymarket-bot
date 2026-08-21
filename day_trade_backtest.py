#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: FIREWALLED replay for the day-trading books. Ranks and tunes strategies over
#   60 days of 5m bars WITHOUT ever producing evidence: it writes only day_trade_backtest.json,
#   never touches day_books/, and never calls trials.record().
# @jarvis-warning: HYPOTHESIS ONLY — these numbers may not be cited as an edge. This repo has
#   already retracted two backtest-derived claims (Brier lookahead contamination 2026-07-04,
#   strategy_v2 backtest basis 2026-07-04). Books whose signal depends on intel that did not
#   exist across the window are REFUSED here rather than replayed on invented inputs.
# @jarvis-verify: python3 ~/code/polymarket-bot/day_trade_lab.py --backtest

from __future__ import annotations

import datetime as dt
from typing import Any

import market_data as md
from day_trade_lab import (book_metrics, config_hash, now_utc_iso,
                           replay_intraday_session)

STATUS = "hypothesis_only"


def run(cfg_all: dict[str, Any], rng: str = "60d") -> dict[str, Any]:
    books = cfg_all.get("books", {})
    costs = cfg_all.get("costs", {})
    risk = cfg_all.get("risk", {})
    universe = cfg_all.get("universe", {})
    symbols = universe.get("intraday", [])

    bars_by_symbol: dict[str, list[dict[str, Any]]] = {}
    errors: list[str] = []
    for s in symbols:
        try:
            bars_by_symbol[s] = md.fetch_bars(s, rng=rng, interval="5m")
        except md.MarketDataError as e:
            errors.append(str(e))

    results = []
    for book_id, cfg in books.items():
        if not cfg.get("backtestable", True):
            results.append({
                "id": book_id,
                "label": cfg.get("label", book_id),
                "refused": True,
                "reason": ("gate inputs do not span the replay window — "
                           "cb_events_daily.jsonl starts 2026-07-16 and "
                           "world_intel_ledger.jsonl starts 2026-08-08, so a 60d replay "
                           "would have to invent them. Forward-only until "
                           "day_gate_ledger.jsonl has covered the window."),
                "metrics": None,
            })
            continue

        starting = float(cfg.get("starting_bankroll", 500.0))
        closed: list[dict[str, Any]] = []
        sessions_seen = set()
        for symbol, bars in bars_by_symbol.items():
            by_day = md.sessions(bars)
            days = sorted(by_day)
            for i, day in enumerate(days):
                reg = md.regular_session(by_day[day])
                if not reg or not any(b["dt"].time() >= md.SESSION_FLAT for b in reg):
                    continue
                prior_close = None
                if i > 0:
                    prev = md.regular_session(by_day[days[i - 1]])
                    prior_close = prev[-1]["c"] if prev else None
                sessions_seen.add(day)
                closed += replay_intraday_session(
                    book_id, cfg, symbol, by_day[day], day, starting,
                    costs, risk, {"prior_close": prior_close, "gate": None})

        m = book_metrics(closed, starting)
        by_reason: dict[str, int] = {}
        for t in closed:
            by_reason[t["exit_reason"]] = by_reason.get(t["exit_reason"], 0) + 1
        results.append({
            "id": book_id,
            "label": cfg.get("label", book_id),
            "refused": False,
            "config_hash": config_hash(cfg, risk, costs),
            "sessions": len(sessions_seen),
            "symbols": sorted(bars_by_symbol),
            "exit_reasons": by_reason,
            "metrics": m,
            "clears_breakeven": bool(
                m["win_rate"] is not None and m["breakeven_win_rate"] is not None
                and m["win_rate"] > m["breakeven_win_rate"] and (m["expectancy"] or 0) > 0),
        })

    return {
        "status": STATUS,
        "never_evidence": True,
        "generated_at": now_utc_iso(),
        "date": dt.date.today().isoformat(),
        "range": rng,
        "interval": "5m",
        "warning": ("Hypothesis generation only. These numbers rank strategies; they do NOT "
                    "establish an edge and are never written to trials.db. Only forward "
                    "paper trades from day_trade_lab.py run count as evidence."),
        "errors": errors,
        "books": results,
    }


def text(out: dict[str, Any]) -> str:
    L = [f"🧪 DAY-TRADE BACKTEST — {out['date']}  [{out['status'].upper()}]",
         f"   {out['range']} of {out['interval']} bars — HYPOTHESIS ONLY, not evidence",
         ""]
    for b in out["books"]:
        if b["refused"]:
            L.append(f"   {b['label']:<26} REFUSED — {b['reason'][:96]}…")
            continue
        m = b["metrics"]
        wr = f"{m['win_rate']*100:.1f}%" if m["win_rate"] is not None else "–"
        be = f"{m['breakeven_win_rate']*100:.1f}%" if m["breakeven_win_rate"] else "–"
        pf = f"{m['profit_factor']:.2f}" if m["profit_factor"] else "–"
        L.append(f"   {b['label']:<26} n={m['n']:<5} win={wr:<7} be={be:<7} pf={pf:<6} "
                 f"P&L=${m['realized_pnl']:+,.2f} exp=${m['expectancy'] or 0:+.3f} "
                 f"{'✅clears' if b['clears_breakeven'] else '❌below'}")
        if b["exit_reasons"]:
            L.append(f"      exits: {b['exit_reasons']}")
    if out["errors"]:
        L.append(f"   errors: {out['errors']}")
    L.append("")
    L.append(f"[DAYBACKTEST] status={out['status']} books={len(out['books'])} "
             f"clears={sum(1 for b in out['books'] if not b['refused'] and b['clears_breakeven'])}")
    return "\n".join(L)
