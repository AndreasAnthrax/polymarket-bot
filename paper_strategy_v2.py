#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper strategy v2 — OBSERVER-divergence selective betting. Reads fresh OBSERVER
#   forecasts from brier_ledger.jsonl, re-checks the LIVE crowd price, and emits one reason-coded
#   decision per candidate: ENTER (paper position, fixed stake), WATCH (shadow-graded, no capital),
#   or REJECT (shadow-graded, no capital). Positions settle ONLY at resolution from gamma outcomes
#   (closed=true — the 2026-07-04 lesson). Book accounting is derived from the decisions ledger; there
#   is no instant booking anywhere, so the phantom-profit class of bugs is structurally absent.
# @jarvis-why: 5 weeks of evidence: every mechanical lane is dead (arb/MM/taker/latency/copy-trade),
#   and the ONLY live signal is OBSERVER beating the crowd selectively. strategy_v2_backtest.py grid:
#   gate |div|>=0.30 + mkt 10-90% + horizon<=7d + not-crypto → win 89.5% (n=19, W95↓72.7%) vs 54.8%
#   for the rejected complement. That is IN-SAMPLE; this module is the forward out-of-sample test.
# @jarvis-warning: PAPER / LOG ONLY. No wallet, no orders, no Discord posts (the digest reads the
#   brief). Single-market probability bets — no basket/cluster math, so the non-exhaustive-cluster
#   failure class from the old arb sim cannot occur. Verdict stays INCONCLUSIVE until n>=20 settled;
#   EDGE requires the trials-deflated Wilson bound to clear breakeven — same discipline as every lane.
# @jarvis-verify: python3 ~/code/polymarket-bot/paper_strategy_v2.py daily && cat ~/code/polymarket-bot/strategy_v2_brief.txt

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
from collections import Counter
from pathlib import Path

import no_carry_scan as S                    # reuse get(), GAMMA, parse_iso()
import harvest_quality as HQ                 # reuse category_of()
from crypto_taker_sim import wilson_lower

try:
    import trials
except Exception:
    trials = None

BOT = Path.home() / "code" / "polymarket-bot"
CONFIG = BOT / "strategy_v2_config.json"
BRIER_LEDGER = BOT / "brier_ledger.jsonl"
DECISIONS = BOT / "strategy_v2_decisions.jsonl"
EXPLORE = BOT / "strategy_v2_explore.jsonl"        # EXPERIMENTAL ledger — never mixed into the core verdict
BRIEF = BOT / "strategy_v2_brief.txt"
TRIAL_LANE = "strategy_v2"
TRIAL_TEST = "observer_div_e2_v1"
EXPLORE_VERSION = "explore_v1_2026-07-04"

WHY_WRONG = ("crowd may know news OBSERVER doesn't (LLM info can be stale/imagined); "
             "gate chosen in-sample on n=19; single-market bet, -100% on a miss")


def cfg() -> dict:
    return json.loads(CONFIG.read_text())


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def read_decisions() -> list[dict]:
    if not DECISIONS.exists():
        return []
    return [json.loads(l) for l in DECISIONS.read_text().splitlines() if l.strip()]


def write_decisions(rows) -> None:
    DECISIONS.write_text("".join(json.dumps(r) + "\n" for r in rows))


def book_state(rows, c) -> dict:
    enters = [r for r in rows if r["decision"] == "ENTER"]
    settled = [r for r in enters if r["status"] == "settled"]
    open_ = [r for r in enters if r["status"] == "open"]
    realized = sum(r["realized_return"] * r["stake"] for r in settled)
    committed = sum(r["stake"] for r in open_)
    bankroll = c["starting_bankroll"] + realized
    return {"bankroll": bankroll, "realized": realized, "committed": committed,
            "free": bankroll - committed, "open": open_, "settled": settled}


def fetch_live(slug):
    """Live gamma market for an OPEN slug, or ('closed'|'missing', None)."""
    try:
        g = S.get(S.GAMMA, {"slug": slug})
        if isinstance(g, list) and g:
            return "open", g[0]
        g = S.get(S.GAMMA, {"slug": slug, "closed": "true"})
        if isinstance(g, list) and g:
            return "closed", g[0]
        return "missing", None
    except Exception:
        return "error", None


def yes_price(m) -> float | None:
    try:
        prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        return prices[0] if len(prices) == 2 else None
    except Exception:
        return None


# ------------------------------------------------------------------ decide

def cmd_decide(a) -> int:
    c = cfg()
    if getattr(a, "max_age_hours", None):     # manual override (backfill/testing only)
        c["max_forecast_age_hours"] = a.max_age_hours
    rows = read_decisions()
    decided = {(r.get("slug"), r.get("forecasted_at")) for r in rows}
    today = now_utc().strftime("%Y-%m-%d")
    now = now_utc()

    ledger = [json.loads(l) for l in BRIER_LEDGER.read_text().splitlines() if l.strip()]
    cands = []
    for r in ledger:
        if r.get("forecast_source") != c["source"] or r.get("outcome") is not None:
            continue
        if r.get("quarantined"):
            continue
        ts = S.parse_iso(r.get("forecasted_at") or r.get("captured_at"))
        if not ts or (now - ts).total_seconds() > c["max_forecast_age_hours"] * 3600:
            continue
        if (r.get("slug"), r.get("forecasted_at")) in decided:
            continue
        if r.get("forecast_prob") is None:
            continue
        cands.append(r)

    new_rows, n_enter = [], 0
    for r in cands:
        slug, q = r.get("slug"), (r.get("question") or "")[:120]
        fprob = float(r["forecast_prob"])
        d = {"decided_at": now.isoformat(timespec="seconds"), "slug": slug, "question": q,
             "source": c["source"], "forecasted_at": r.get("forecasted_at"),
             "forecast_prob": fprob, "ledger_market_prob": r.get("market_prob"),
             "rules_version": c["rules_version"], "stake": 0.0,
             "status": "shadow", "outcome": None, "resolved_date": None, "realized_return": None}

        state, m = fetch_live(slug)
        if state in ("missing", "error"):
            d.update(decision="REJECT", reason_code="R_NOT_FOUND", rule=f"gamma lookup {state}",
                     status="dead")
            new_rows.append(d); continue
        if state == "closed":
            d.update(decision="REJECT", reason_code="R_CLOSED", rule="market already closed at decision time")
            new_rows.append(d); continue

        yes = yes_price(m)
        if yes is None:
            d.update(decision="REJECT", reason_code="R_BAD_PRICE", rule="unparseable outcomePrices", status="dead")
            new_rows.append(d); continue

        div = fprob - yes
        side = "YES" if div > 0 else "NO"
        entry = (yes if side == "YES" else 1 - yes) + c["slippage_c"] / 100.0
        end = S.parse_iso(m.get("endDate"))
        horizon = (end - now).total_seconds() / 86400 if end else None
        try:
            liq = float(m.get("liquidityNum") or m.get("liquidity") or 0)
        except Exception:
            liq = 0.0
        cat = HQ.category_of(q, m.get("category"))
        p_shrunk = fprob * (1 - c["edge_shrink"]) + yes * c["edge_shrink"]
        p_win = p_shrunk if side == "YES" else 1 - p_shrunk
        exp_edge = p_win / entry - 1 if entry > 0 else 0.0
        d.update(live_market_prob=round(yes, 4), divergence_live=round(div, 4), side=side,
                 entry_price=round(entry, 4), horizon_days=round(horizon, 1) if horizon is not None else None,
                 liquidity=round(liq, 0), category=cat,
                 expected_edge=round(exp_edge, 4), confidence="LOW", why_wrong=WHY_WRONG)

        # hard gates → REJECT
        if not (c["market_prob_min"] <= yes <= c["market_prob_max"]):
            d.update(decision="REJECT", reason_code="R_BAND",
                     rule=f"live mkt {yes:.2f} outside [{c['market_prob_min']:.2f},{c['market_prob_max']:.2f}]")
            new_rows.append(d); continue
        if cat in c["exclude_categories"]:
            d.update(decision="REJECT", reason_code="R_CATEGORY",
                     rule=f"category '{cat}' excluded (toxicity/no-edge evidence)")
            new_rows.append(d); continue
        if horizon is None or horizon <= 0:
            d.update(decision="REJECT", reason_code="R_HORIZON",
                     rule="no/past end date at decision time")
            new_rows.append(d); continue
        if horizon > c["watch_horizon_days"]:
            d.update(decision="REJECT", reason_code="R_HORIZON_FAR",
                     rule=f"horizon {horizon:.0f}d > {c['watch_horizon_days']}d (no edge shown past 7d)")
            new_rows.append(d); continue
        if abs(div) < c["watch_divergence"]:
            d.update(decision="REJECT", reason_code="R_DIVERGENCE",
                     rule=f"|div| {abs(div):.2f} < watch floor {c['watch_divergence']:.2f}")
            new_rows.append(d); continue
        if not (c["dead_price_min"] <= entry <= c["dead_price_max"]):
            d.update(decision="REJECT", reason_code="R_DEADLEG",
                     rule=f"entry {entry:.2f} outside fillable band (dead-leg lesson 2026-06-05)")
            new_rows.append(d); continue
        if exp_edge > c["max_expected_edge"]:
            d.update(decision="REJECT", reason_code="R_IMPLAUSIBLE",
                     rule=f"expected edge {exp_edge:+.0%} implausible (phantom lesson 2026-06-03)")
            new_rows.append(d); continue

        # soft gates → WATCH (shadow-graded)
        if horizon > c["max_horizon_days"]:
            d.update(decision="WATCH", reason_code="W_HORIZON",
                     rule=f"horizon {horizon:.0f}d in ({c['max_horizon_days']},{c['watch_horizon_days']}]d watch band")
            new_rows.append(d); continue
        if abs(div) < c["min_divergence"]:
            d.update(decision="WATCH", reason_code="W_DIVERGENCE",
                     rule=f"|div| {abs(div):.2f} in [{c['watch_divergence']:.2f},{c['min_divergence']:.2f}) watch band")
            new_rows.append(d); continue
        if liq and liq < c["min_liquidity"]:
            d.update(decision="WATCH", reason_code="W_LIQUIDITY",
                     rule=f"liquidity ${liq:,.0f} < ${c['min_liquidity']:,.0f} (slippage unsurvivable)")
            new_rows.append(d); continue

        # book caps → WATCH (signal valid, book won't take it)
        bs = book_state(rows + new_rows, c)
        todays = [x for x in rows + new_rows
                  if x["decision"] == "ENTER" and x["decided_at"].startswith(today)]
        if any(x["slug"] == slug for x in bs["open"]):
            d.update(decision="REJECT", reason_code="R_DUP", rule="already holding this market")
            new_rows.append(d); continue
        if len(bs["open"]) >= c["max_open_positions"]:
            d.update(decision="WATCH", reason_code="W_BOOK_OPEN",
                     rule=f"{len(bs['open'])} open >= max {c['max_open_positions']}")
            new_rows.append(d); continue
        if len(todays) >= c["max_new_per_day"]:
            d.update(decision="WATCH", reason_code="W_DAILY_CAP",
                     rule=f"{len(todays)} entries today >= max {c['max_new_per_day']}")
            new_rows.append(d); continue
        if sum(1 for x in todays if x.get("category") == cat) >= c["max_per_category_per_day"]:
            d.update(decision="WATCH", reason_code="W_CLUSTER_CAP",
                     rule=f"{c['max_per_category_per_day']} '{cat}' entries today (correlation cap)")
            new_rows.append(d); continue
        if bs["free"] < c["stake_per_trade"]:
            d.update(decision="WATCH", reason_code="W_BOOK_FULL",
                     rule=f"free ${bs['free']:.0f} < stake ${c['stake_per_trade']:.0f}")
            new_rows.append(d); continue

        conf = "HIGH" if (abs(div) >= 0.45 and cat == "sports") else "MEDIUM"
        d.update(decision="ENTER", reason_code="E_ALL_GATES",
                 rule=(f"|div| {abs(div):.2f}>={c['min_divergence']:.2f}, mkt {yes:.2f} in band, "
                       f"horizon {horizon:.1f}d<={c['max_horizon_days']}d, cat '{cat}' ok"),
                 stake=c["stake_per_trade"], status="open", confidence=conf)
        n_enter += 1
        new_rows.append(d)

    rows += new_rows
    write_decisions(rows)
    print(f"decide: {len(cands)} candidate(s) → "
          f"{n_enter} ENTER / {sum(1 for r in new_rows if r['decision']=='WATCH')} WATCH / "
          f"{sum(1 for r in new_rows if r['decision']=='REJECT')} REJECT")
    for r in new_rows:
        extra = (f" {r.get('side')} @ {r.get('entry_price')} (OBS {r['forecast_prob']:.0%} vs mkt "
                 f"{r.get('live_market_prob', 0) or 0:.0%}) edge~{r.get('expected_edge', 0) or 0:+.0%} "
                 f"conf {r.get('confidence')}") if r["decision"] == "ENTER" else f" [{r['reason_code']}]"
        print(f"  {r['decision']:<6} {r['question'][:60]:<60}{extra}")
    return 0


# ------------------------------------------------------------------ explore (EXPERIMENTAL)

def read_explore() -> list[dict]:
    if not EXPLORE.exists():
        return []
    return [json.loads(l) for l in EXPLORE.read_text().splitlines() if l.strip()]


def write_explore(rows) -> None:
    EXPLORE.write_text("".join(json.dumps(r) + "\n" for r in rows))


def _explore_row(now, mode_extra=None) -> dict:
    d = {"timestamp": now.isoformat(timespec="seconds"), "strategy_version": EXPLORE_VERSION,
         "mode": "explore_today", "market_slug": None, "question": None, "side": None,
         "crowd_price": None, "observer_prob": None, "divergence": None, "paper_size": 0.0,
         "decision": None, "reason_code": None, "expected_edge": None, "risk_note": None,
         "data_quality": "gamma mid-price; no live order-book depth checked; +1c slippage assumed",
         "resolve_by": None, "status": "shadow", "category": None, "liquidity": None,
         "entry_price": None, "evidence_basis": None, "learn": None, "outcome": None,
         "resolved_date": None, "realized_return": None}
    if mode_extra:
        d.update(mode_extra)
    return d


def cmd_explore(a) -> int:
    """Same-day EXPERIMENTAL exploration pass. Tiny paper stakes, separate ledger, positive-evidence
    tracks only: (A) OBSERVER watch-band divergence 0.15-0.30 (in-sample A1 tier: win 77.8% n=36),
    (B) short-dated NO-carry 0.88-0.96 (forward calibration: realized NO-rate >= implied, 40 resolved).
    Never touches the core decisions ledger or the core verdict."""
    c = cfg()
    stake = min(max(a.stake, 5.0), 10.0)
    max_new = min(max(a.max_new, 1), 5)
    max_exposure = min(max(a.max_exposure, 25.0), 50.0)
    now = now_utc()
    today = now.strftime("%Y-%m-%d")

    ex_rows = read_explore()
    explored = {(r.get("market_slug"), r.get("observer_prob")) for r in ex_rows}
    todays_enters = [r for r in ex_rows if r["decision"] == "ENTER" and r["timestamp"].startswith(today)]
    exposure = sum(r["paper_size"] for r in todays_enters)
    core_open = {r["slug"] for r in read_decisions() if r["decision"] == "ENTER" and r["status"] == "open"}

    new_rows = []

    def caps_ok():
        return (len(todays_enters) + sum(1 for r in new_rows if r["decision"] == "ENTER") < max_new
                and exposure + sum(r["paper_size"] for r in new_rows if r["decision"] == "ENTER")
                + stake <= max_exposure)

    # ---- Track A: OBSERVER watch-band (0.15 <= |div_live| < 0.30) ----
    ledger = [json.loads(l) for l in BRIER_LEDGER.read_text().splitlines() if l.strip()]
    for r in ledger:
        if r.get("forecast_source") != c["source"] or r.get("outcome") is not None or r.get("quarantined"):
            continue
        fts = S.parse_iso(r.get("forecasted_at") or r.get("captured_at"))
        if not fts or fts >= now or (now - fts).total_seconds() > c["max_forecast_age_hours"] * 3600:
            continue    # forecast must precede the trade and be fresh
        slug, fprob = r.get("slug"), r.get("forecast_prob")
        if fprob is None or (slug, fprob) in explored or slug in core_open:
            continue
        state, m = fetch_live(slug)
        if state != "open":
            continue
        yes = yes_price(m)
        if yes is None:
            continue
        div = fprob - yes
        if abs(div) >= c["min_divergence"]:
            continue    # core-gate territory — cmd_decide owns it, never explore-enter it
        d = _explore_row(now, {"market_slug": slug, "question": (r.get("question") or "")[:120],
                               "crowd_price": round(yes, 4), "observer_prob": fprob,
                               "divergence": round(div, 4)})
        end = S.parse_iso(m.get("endDate"))
        horizon = (end - now).total_seconds() / 86400 if end else None
        try:
            liq = float(m.get("liquidityNum") or m.get("liquidity") or 0)
        except Exception:
            liq = 0.0
        side = "YES" if div > 0 else "NO"
        entry = (yes if side == "YES" else 1 - yes) + c["slippage_c"] / 100.0
        cat = HQ.category_of(d["question"], m.get("category"))
        d.update(side=side, entry_price=round(entry, 4), category=cat, liquidity=round(liq, 0),
                 resolve_by=m.get("endDate"),
                 evidence_basis="NONE — original A1 tier stat (77.8% n=36) was timestamp-contaminated; "
                                "clean rows: 0/5 wins. Shadow-logging only until clean evidence exists.",
                 learn="rebuild the divergence-tier evidence from CLEAN forward samples (shadow, no capital)")
        p_shrunk = fprob * (1 - c["edge_shrink"]) + yes * c["edge_shrink"]
        p_win = p_shrunk if side == "YES" else 1 - p_shrunk
        d["expected_edge"] = round(p_win / entry - 1, 4) if entry > 0 else None
        d["risk_note"] = ("watch-band divergence is the WEAKER tier (core bar is 0.30); " + WHY_WRONG)

        if abs(div) < c["watch_divergence"]:
            d.update(decision="REJECT", reason_code="X_DIVERGENCE_TINY"); new_rows.append(d); continue
        if not (c["market_prob_min"] <= yes <= c["market_prob_max"]):
            d.update(decision="REJECT", reason_code="X_BAND"); new_rows.append(d); continue
        if horizon is None or horizon <= 0 or horizon > c["max_horizon_days"]:
            d.update(decision="REJECT", reason_code="X_HORIZON"); new_rows.append(d); continue
        if cat in c["exclude_categories"]:
            d.update(decision="REJECT", reason_code="X_CATEGORY"); new_rows.append(d); continue
        if entry < 0.10:
            d.update(decision="REJECT", reason_code="X_LONGSHOT",
                     risk_note="cheap-lotto entry — 'maybe big win' is not a thesis"); new_rows.append(d); continue
        if not (c["dead_price_min"] <= entry <= c["dead_price_max"]):
            d.update(decision="REJECT", reason_code="X_DEADLEG"); new_rows.append(d); continue
        if liq < c["min_liquidity"]:
            d.update(decision="REJECT", reason_code="X_LIQUIDITY"); new_rows.append(d); continue
        # 2026-07-04: NO capital on this track — its evidence base was timestamp-contaminated
        # (clean watch-band rows went 0/5). Shadow-grade only; revisit when clean n accrues.
        d.update(decision="WATCH", reason_code="XW_OBS_WATCHBAND_SHADOW")
        new_rows.append(d)

    # ---- Track B: short-dated NO-carry (0.88-0.96, resolving soon so we learn soon) ----
    band_ev = {"0.88-0.92": "forward calibration 9/9 NO (implied 90.6%)",
               "0.92-0.96": "forward calibration 20/21 NO (95.2% vs 94.2% implied)"}
    try:
        active = S.fetch_active()
    except Exception:
        active = []
    nc = []
    for m in active:
        try:
            outs = [o.lower() for o in json.loads(m.get("outcomes"))]
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if outs != ["yes", "no"] or len(prices) != 2:
            continue
        no_p = prices[1]
        if not (0.88 <= no_p <= 0.96):
            continue
        end = S.parse_iso(m.get("endDate"))
        if not end:
            continue
        days = (end - now).total_seconds() / 86400
        if not (0.25 <= days <= a.nc_max_days):
            continue
        try:
            liq = float(m.get("liquidityNum") or m.get("liquidity") or 0)
        except Exception:
            liq = 0.0
        cat = HQ.category_of(m.get("question"), m.get("category"))
        if cat in c["exclude_categories"]:
            continue
        nc.append((days, -liq, no_p, liq, cat, m))
    nc.sort(key=lambda t: (t[0], t[1]))
    for days, _, no_p, liq, cat, m in nc[:a.nc_top]:
        slug = m.get("slug")
        if (slug, None) in explored or slug in core_open:
            continue
        entry = min(no_p + c["slippage_c"] / 100.0, 0.999)
        band = "0.88-0.92" if no_p < 0.92 else "0.92-0.96"
        d = _explore_row(now, {"market_slug": slug, "question": (m.get("question") or "")[:120],
                               "crowd_price": round(1 - no_p, 4), "side": "NO",
                               "entry_price": round(entry, 4), "category": cat,
                               "liquidity": round(liq, 0), "resolve_by": m.get("endDate"),
                               "evidence_basis": f"NO-carry band {band}: {band_ev[band]}; 40 resolved total, all bands realized>=implied",
                               "learn": f"one live-entry graded sample in band {band}, resolves in ~{days:.0f}d",
                               "risk_note": "band is 'noisy+' NOT proven edge (Wilson lower << implied); "
                                            "a single YES resolution = -100% of stake; carry is small"})
        d["expected_edge"] = round((min(1.0, {"0.88-0.92": 1.00, "0.92-0.96": 0.952}[band]) / entry) - 1, 4)
        if entry > c["dead_price_max"]:
            d.update(decision="REJECT", reason_code="X_DEADLEG"); new_rows.append(d); continue
        if liq < c["min_liquidity"]:
            d.update(decision="REJECT", reason_code="X_LIQUIDITY"); new_rows.append(d); continue
        if not caps_ok():
            d.update(decision="WATCH", reason_code="X_CAPS"); new_rows.append(d); continue
        d.update(decision="ENTER", reason_code="XE_NOCARRY_SHORT", paper_size=stake, status="open")
        new_rows.append(d)

    ex_rows += new_rows
    write_explore(ex_rows)
    ent = [r for r in new_rows if r["decision"] == "ENTER"]
    print(f"explore: {len(new_rows)} candidate(s) → {len(ent)} ENTER / "
          f"{sum(1 for r in new_rows if r['decision']=='WATCH')} WATCH / "
          f"{sum(1 for r in new_rows if r['decision']=='REJECT')} REJECT   "
          f"(${sum(r['paper_size'] for r in ent):.0f} new exposure, EXPERIMENTAL ledger)")
    for r in new_rows:
        tag = (f" {r['side']} @ {r['entry_price']} ${r['paper_size']:.0f} edge~{r['expected_edge']:+.0%}"
               if r["decision"] == "ENTER" else f" [{r['reason_code']}]")
        print(f"  {r['decision']:<6} {(r['question'] or '')[:58]:<58}{tag}")
    return 0


# ------------------------------------------------------------------ resolve

def cmd_resolve(a) -> int:
    rows = read_decisions()
    pend = [r for r in rows if r["status"] in ("open", "shadow") and r.get("outcome") is None]
    n_set = 0
    for r in pend:
        try:
            g = S.get(S.GAMMA, {"slug": r["slug"], "closed": "true"})
            m = g[0] if isinstance(g, list) and g else None
        except Exception:
            m = None
        if not m or not m.get("closed"):
            continue
        try:
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if set(prices) != {0.0, 1.0}:
            continue
        outcome = 1 if prices[0] == 1.0 else 0
        r["outcome"] = outcome
        r["resolved_date"] = now_utc().strftime("%Y-%m-%d")
        if r.get("side") and r.get("entry_price"):
            won = (outcome == 1) == (r["side"] == "YES")
            r["realized_return"] = round((1.0 / r["entry_price"] - 1.0) if won else -1.0, 4)
        if r["status"] == "open":
            r["status"] = "settled"
        else:
            r["status"] = "shadow_settled"
        n_set += 1
    write_decisions(rows)

    # grade the EXPERIMENTAL explore ledger with the same discipline (separate file, separate stats)
    ex_rows = read_explore()
    n_ex = 0
    for r in [x for x in ex_rows if x["status"] in ("open", "shadow") and x.get("outcome") is None]:
        try:
            g = S.get(S.GAMMA, {"slug": r["market_slug"], "closed": "true"})
            m = g[0] if isinstance(g, list) and g else None
        except Exception:
            m = None
        if not m or not m.get("closed"):
            continue
        try:
            prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
        except Exception:
            continue
        if set(prices) != {0.0, 1.0}:
            continue
        outcome = 1 if prices[0] == 1.0 else 0
        r["outcome"] = outcome
        r["resolved_date"] = now_utc().strftime("%Y-%m-%d")
        if r.get("side") and r.get("entry_price"):
            won = (outcome == 1) == (r["side"] == "YES")
            r["realized_return"] = round((1.0 / r["entry_price"] - 1.0) if won else -1.0, 4)
        r["status"] = "settled" if r["status"] == "open" else "shadow_settled"
        n_ex += 1
    write_explore(ex_rows)

    print(f"resolve: {n_set} newly settled "
          f"({sum(1 for r in rows if r['status']=='settled')} positions, "
          f"{sum(1 for r in rows if r['status']=='shadow_settled')} shadows total; "
          f"explore: {n_ex} newly settled)")
    return 0


# ------------------------------------------------------------------ report

def cmd_report(a) -> int:
    c = cfg()
    rows = read_decisions()
    bs = book_state(rows, c)
    today = now_utc().strftime("%Y-%m-%d")
    todays = [r for r in rows if r["decided_at"].startswith(today)]
    reasons = Counter(r["reason_code"] for r in todays if r["decision"] != "ENTER")

    settled = bs["settled"]
    n = len(settled)
    lines = [f"STRATEGY V2 (OBSERVER divergence) — {today}",
             "  *** PAPER ONLY. No wallet, no orders. Decisions + shadows in strategy_v2_decisions.jsonl ***",
             f"  Rules {c['rules_version']}: source={c['source']} |div|>={c['min_divergence']}, "
             f"mkt {c['market_prob_min']}-{c['market_prob_max']}, horizon<={c['max_horizon_days']}d, "
             f"not {'/'.join(c['exclude_categories'])}, +{c['slippage_c']:.0f}c slip, ${c['stake_per_trade']:.0f}/trade", ""]

    lines.append(f"  Today: {len(todays)} decision(s) — "
                 f"{sum(1 for r in todays if r['decision']=='ENTER')} ENTER / "
                 f"{sum(1 for r in todays if r['decision']=='WATCH')} WATCH / "
                 f"{sum(1 for r in todays if r['decision']=='REJECT')} REJECT"
                 + (f"  (reasons: {', '.join(f'{k}×{v}' for k, v in reasons.most_common(5))})" if reasons else ""))
    for r in todays:
        if r["decision"] == "ENTER":
            lines.append(f"    ENTER {r['side']} @ {r['entry_price']:.2f}  {r['question'][:58]}  "
                         f"(OBS {r['forecast_prob']:.0%} vs mkt {r['live_market_prob']:.0%}, "
                         f"edge~{r['expected_edge']:+.0%}, {r['confidence']})")

    lines.append(f"\n  Book: ${bs['bankroll']:.2f} (start ${c['starting_bankroll']:.0f}) | "
                 f"realized ${bs['realized']:+.2f} | committed ${bs['committed']:.0f} "
                 f"({len(bs['open'])} open) | free ${bs['free']:.0f}")

    verdict, stat = "INCONCLUSIVE", None
    if n:
        wins = sum(1 for r in settled if r["realized_return"] > 0)
        markout = sum(r["realized_return"] for r in settled) / n
        stat = markout
        mean_entry = sum(r["entry_price"] for r in settled) / n
        N = (trials.family_N(TRIAL_LANE, TRIAL_TEST) or 1) if trials else 1
        wl = (trials.wilson_lower_deflated(wins / n, n, max(N, 1)) if trials
              else wilson_lower(wins / n, n))
        lines.append(f"  Settled: {n} (wins {wins}, {wins/n:.0%}) | markout {markout:+.1%}/$ | "
                     f"deflated win↓ {wl:.0%} vs breakeven ~{mean_entry:.0%}")
        if n >= c["min_n_for_verdict"]:
            verdict = ("EDGE" if (wl > mean_entry + c["edge_margin_over_breakeven"] and markout > 0)
                       else "NO_EDGE")
        else:
            verdict = f"INCONCLUSIVE"
        # shadow read: was avoiding correct?
        sh = [r for r in rows if r["status"] == "shadow_settled" and r.get("realized_return") is not None
              and r["decision"] == "REJECT"]
        if sh:
            sh_mark = sum(r["realized_return"] for r in sh) / len(sh)
            lines.append(f"  Shadow (REJECTed, hypothetical): n={len(sh)} markout {sh_mark:+.1%}/$ — "
                         + ("avoiding was correct" if sh_mark < (stat or 0) else "rejects outperformed — revisit gates"))
    else:
        lines.append("  Settled: 0 — no realized read yet")

    if trials and n:
        rec = trials.record(TRIAL_LANE, TRIAL_TEST, n=n, stat=stat, verdict=verdict,
                            note=f"rules={c['rules_version']}")
        lines.append(f"  trials: recorded (family N={rec['distinct']}, runs={rec['runs']})")

    # EXPERIMENTAL explore block — separate ledger, tiny stakes, NEVER part of the core verdict above
    ex = read_explore()
    if ex:
        ex_ent = [r for r in ex if r["decision"] == "ENTER"]
        ex_open = [r for r in ex_ent if r["status"] == "open"]
        ex_set = [r for r in ex_ent if r["status"] == "settled" and r.get("realized_return") is not None]
        ex_today = [r for r in ex if r["timestamp"].startswith(today)]
        lines.append(f"\n  ── EXPLORE (EXPERIMENTAL — strategy_v2_explore.jsonl, excluded from core verdict) ──")
        lines.append(f"  today: {sum(1 for r in ex_today if r['decision']=='ENTER')} ENTER / "
                     f"{sum(1 for r in ex_today if r['decision']=='WATCH')} WATCH / "
                     f"{sum(1 for r in ex_today if r['decision']=='REJECT')} REJECT | "
                     f"open {len(ex_open)} (${sum(r['paper_size'] for r in ex_open):.0f} committed)")
        if ex_set:
            pnl = sum(r["realized_return"] * r["paper_size"] for r in ex_set)
            wins = sum(1 for r in ex_set if r["realized_return"] > 0)
            lines.append(f"  settled: {len(ex_set)} (wins {wins}) | P&L ${pnl:+.2f} (tiny stakes — learning, not evidence)")
        lines.append(f"  [EXPLORE] open={len(ex_open)} settled={len(ex_set)} "
                     f"pnl={sum(r['realized_return']*r['paper_size'] for r in ex_set):+.2f}" if ex_set else
                     f"  [EXPLORE] open={len(ex_open)} settled=0 pnl=+0.00")

    lines.append(f"\n  [RESULT] {verdict} n={n} open={len(bs['open'])} "
                 f"bankroll={bs['bankroll']:.2f} rules={c['rules_version']}")
    BRIEF.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="paper strategy v2 — OBSERVER divergence (paper only)")
    sub = ap.add_subparsers(required=True)
    for name, fn in (("decide", cmd_decide), ("resolve", cmd_resolve), ("report", cmd_report)):
        p = sub.add_parser(name)
        if name == "decide":
            p.add_argument("--max-age-hours", type=float, default=None,
                           help="override forecast-age window (manual backfill/testing only)")
        p.set_defaults(fn=fn)
    e = sub.add_parser("explore", help="EXPERIMENTAL same-day exploration pass (separate ledger, tiny stakes)")
    e.add_argument("--stake", type=float, default=5.0, help="paper $ per explore trade (clamped 5-10)")
    e.add_argument("--max-new", type=int, default=4, help="max explore ENTERs today (clamped 1-5)")
    e.add_argument("--max-exposure", type=float, default=30.0, help="max explore $ today (clamped 25-50)")
    e.add_argument("--nc-top", type=int, default=4, help="max NO-carry candidates to consider")
    e.add_argument("--nc-max-days", type=float, default=14.0, help="max days-to-resolution for NO-carry track")
    e.set_defaults(fn=cmd_explore)
    d = sub.add_parser("daily", help="resolve → decide → report")
    d.set_defaults(fn=lambda a: (cmd_resolve(a), cmd_decide(a), cmd_report(a))[-1])
    a = ap.parse_args()
    return a.fn(a) or 0


if __name__ == "__main__":
    sys.exit(main())
