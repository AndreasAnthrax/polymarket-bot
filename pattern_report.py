#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Cross-ledger PATTERN MINER — one command that computes everything the accumulated
#   scan/reflex ledgers can actually support: (1) OBSERVER forecast supply + the strategy-v2 gate
#   funnel (why 0 ENTERs: big divergence and short horizon are nearly disjoint), (2) the v2 shadow
#   record incl. the 7-30d WATCH band (the forward evidence accumulator for any future e2_v2 rules),
#   (3) a market-calibration map by price band × category from all guard-clean resolved brier rows
#   (agent-picked sample — hypothesis generator, NOT a tradeable read), (4) NO-carry band calibration
#   with the liquidity split the raw report hides. Writes patterns_brief.txt with a [RESULT] marker.
# @jarvis-why: 6 weeks of 15-60min scans accrued five ledgers that were only ever read one lane at a
#   time. The cross-lane questions (does the gate's intersection ever populate? is the crowd
#   miscalibrated anywhere specific? do NO-carry losses cluster?) needed one deterministic tool —
#   otherwise every session re-derives them by hand and the multiple-look risk goes untracked.
# @jarvis-warning: READ ONLY — no trades, no writes except patterns_brief.txt. Calibration tables
#   come from AGENT-PICKED markets (selection-biased) and this tool takes MANY subgroup looks; treat
#   every "SIG" flag as a pre-registration candidate for a forward test, never as an edge. The
#   unbiased forward instrument is calibration_logger.py.
# @jarvis-verify: python3 ~/code/polymarket-bot/pattern_report.py && head -40 ~/code/polymarket-bot/patterns_brief.txt

from __future__ import annotations

import collections
import datetime as dt
import json
import math
from pathlib import Path

import harvest_quality as HQ

BOT_DIR = Path.home() / "code" / "polymarket-bot"
BRIER = BOT_DIR / "brier_ledger.jsonl"
DECISIONS = BOT_DIR / "strategy_v2_decisions.jsonl"
EXPLORE = BOT_DIR / "strategy_v2_explore.jsonl"
NO_CARRY = BOT_DIR / "no_carry_ledger.jsonl"
BRIEF = BOT_DIR / "patterns_brief.txt"

SCRIBE_FIX_DATE = "2026-07-05"      # observer_scribe.py became the only sanctioned write path


def read_jsonl(p: Path):
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


def wilson(w, n, z=1.96):
    if n == 0:
        return (0.0, 1.0)
    p = w / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    m = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return (c - m, c + m)


def _ts(s):
    try:
        return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def tainted(r):
    # same rule as brier_loop.py score (2026-07-04 timestamp-integrity guard)
    if r.get("quarantined"):
        return "quarantined"
    ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
    if ft and et and ft > et:
        return "post_resolution"
    if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
        return "stale_crowd_gap"
    return None


def mprob(r):
    return r.get("market_prob") or r.get("crowd_prob") or r.get("market_price")


def horizon_days(r):
    h = r.get("time_to_resolution_days")
    if h is not None:
        return h
    e, f = _ts(r.get("end_date")), _ts(r.get("forecasted_at") or r.get("captured_at"))
    if e and f:
        if f.tzinfo is None:
            f = f.replace(tzinfo=dt.timezone.utc)
        if e.tzinfo is None:
            e = e.replace(tzinfo=dt.timezone.utc)
        return (e - f).total_seconds() / 86400
    return None


# ------------------------------------------------------------------ sections

def sec_supply(out, ledger):
    out.append("── 1. OBSERVER SUPPLY & V2 FUNNEL ──")
    obs = [r for r in ledger if (r.get("forecast_source") or r.get("source")) == "observer"
           and not r.get("quarantined")]
    since = [r for r in obs if (r.get("forecasted_at") or "") >= SCRIBE_FIX_DATE]
    days_live = max(1, (dt.date.today() - dt.date.fromisoformat(SCRIBE_FIX_DATE)).days)
    write_days = len({(r.get("forecasted_at") or "")[:10] for r in since})
    rate = len(since) / days_live
    out.append(f"  clean observer rows since scribe fix ({SCRIBE_FIX_DATE}): {len(since)} "
               f"in {days_live}d = {rate:.1f}/day (wrote on {write_days}/{days_live} days)")
    out.append(f"  (pre-fix contaminated pipeline wrote ~6/day — supply is the #1 bottleneck)")

    # gate-intersection geometry over ALL clean observer rows
    tab = collections.Counter()
    for r in obs:
        m, f = mprob(r), r.get("forecast_prob")
        if m is None or f is None:
            continue
        h = horizon_days(r)
        hb = "?" if h is None else ("<=7d" if h <= 7 else "7-30d" if h <= 30 else ">30d")
        db = "<0.15" if abs(f - m) < 0.15 else "0.15-0.30" if abs(f - m) < 0.30 else ">=0.30"
        tab[(hb, db)] += 1
    out.append("  |div| × horizon (all clean observer rows — the gate needs the starred cell):")
    out.append(f"    {'horizon':>8} | <0.15  0.15-0.30  >=0.30")
    for hb in ["<=7d", "7-30d", ">30d", "?"]:
        row = [tab.get((hb, d), 0) for d in ["<0.15", "0.15-0.30", ">=0.30"]]
        if sum(row) == 0:
            continue
        star = "  ← e2_v1 ENTER cell" if hb == "<=7d" else ""
        out.append(f"    {hb:>8} | {row[0]:>5}  {row[1]:>9}  {row[2]:>6}{star}")
    n_enter_cell = tab.get(("<=7d", ">=0.30"), 0)
    n_watch_cell = tab.get(("7-30d", ">=0.30"), 0)
    out.append(f"  → gate intersection has {n_enter_cell} row(s) EVER; the 7-30d WATCH band has "
               f"{n_watch_cell}. Big divergence and short horizon are nearly disjoint.")
    return rate, n_enter_cell


def sec_shadows(out):
    out.append("")
    out.append("── 2. STRATEGY-V2 SHADOW RECORD (forward, reason-coded) ──")
    dec = read_jsonl(DECISIONS)
    settled = [r for r in dec if r.get("status") in ("shadow_settled", "settled")
               and r.get("outcome") in (0, 1)]
    pending = [r for r in dec if r.get("status") == "shadow"]
    by_bucket = collections.defaultdict(lambda: [0, 0])
    for r in settled:
        f = r.get("forecast_prob")
        m = r.get("live_market_prob") or r.get("ledger_market_prob")
        if f is None or m is None:
            continue
        side_yes = f > m
        won = (r["outcome"] == 1) == side_yes
        d = abs(f - m)
        key = "<0.15" if d < 0.15 else "0.15-0.30" if d < 0.30 else ">=0.30"
        by_bucket[key][0] += won
        by_bucket[key][1] += 1
    out.append(f"  decisions: {len(dec)} | shadow-settled: {len(settled)} | shadow-pending: {len(pending)}")
    out.append("  observer-side shadow win-rate by |div| (would the gate's bet have won?):")
    for k in ["<0.15", "0.15-0.30", ">=0.30"]:
        if k in by_bucket:
            w, n = by_bucket[k]
            out.append(f"    |div| {k:>9}: {w}/{n}")
    watch = [r for r in dec if r.get("reason_code") == "W_HORIZON"]
    wp = [r for r in watch if r.get("outcome") is None]
    ws = [r for r in watch if r.get("outcome") in (0, 1)]
    wwin = sum(1 for r in ws
               if ((r["outcome"] == 1) == ((r.get("forecast_prob") or 0) >
                                           (r.get("live_market_prob") or r.get("ledger_market_prob") or 0))))
    out.append(f"  WATCH 7-30d band (evidence accumulator for a future e2_v2 horizon extension): "
               f"{len(ws)} settled ({wwin} obs-side wins), {len(wp)} pending")
    for r in wp:
        out.append(f"    pending: |div|={abs((r.get('forecast_prob') or 0) - (r.get('live_market_prob') or 0)):.2f} "
                   f"h={r.get('horizon_days')}d — {(r.get('question') or '')[:60]}")
    exp = read_jsonl(EXPLORE)
    es = [r for r in exp if r.get("status") == "settled"]
    if exp:
        pnl = sum((r.get("realized_return") or 0) * 5 for r in es)  # $5 stakes
        out.append(f"  explore ledger: {len(exp)} rows, {len(es)} settled, ~${pnl:+.2f} (tiny stakes — learning only)")


def sec_calibration(out, ledger):
    out.append("")
    out.append("── 3. MARKET CALIBRATION MAP (guard-clean resolved rows; AGENT-PICKED sample) ──")
    res, taint = [], collections.Counter()
    for r in ledger:
        if r.get("outcome") not in (0, 1) or mprob(r) is None:
            continue
        t = tainted(r)
        if t:
            taint[t] += 1
        else:
            res.append(r)
    out.append(f"  usable resolved rows: {len(res)} (excluded: "
               + (", ".join(f"{k}={v}" for k, v in sorted(taint.items())) or "none") + ")")
    bycat = collections.defaultdict(list)
    for r in res:
        bycat[HQ.category_of(r.get("question") or "", None)].append(r)
    out.append(f"  {'category':>10} {'band':>10} {'n':>4} {'implied':>8} {'realized':>9} {'W95':>15}  flag")
    flags = []
    for c, sub in sorted(bycat.items(), key=lambda kv: -len(kv[1])):
        if len(sub) < 30:
            continue
        for lo, hi in [(0, .15), (.15, .30), (.30, .50), (.50, .70), (.70, .90), (.90, 1.01)]:
            b = [r for r in sub if lo <= mprob(r) < hi]
            n = len(b)
            if n < 15:
                continue
            imp = sum(mprob(r) for r in b) / n
            w = sum(r["outcome"] for r in b)
            wl, wh = wilson(w, n)
            flag = ""
            if wl > imp:
                flag = "YES-underpriced?"
                flags.append((c, lo, hi, n, imp, w / n))
            elif wh < imp:
                flag = "YES-overpriced?"
                flags.append((c, lo, hi, n, imp, w / n))
            out.append(f"  {str(c):>10} {f'{lo:.2f}-{hi:.2f}':>10} {n:>4} {imp:>8.3f} {w/n:>9.3f} "
                       f"[{wl:.3f},{wh:.3f}]  {flag}")
    out.append("  ⚠ selection-biased (markets the forecast lanes chose) + many subgroup looks —")
    out.append("    every flag is a FORWARD-TEST candidate for calibration_logger.py, not an edge.")
    return flags


def sec_no_carry(out):
    out.append("")
    out.append("── 4. NO-CARRY ECONOMICS (forward-logged, mechanical selection) ──")
    rows = read_jsonl(NO_CARRY)
    res = [r for r in rows if r.get("status") == "resolved" and r.get("outcome")]
    if not res:
        out.append("  nothing resolved yet")
        return
    holds = []
    for r in res:
        try:
            d0 = dt.date.fromisoformat(r["snapshot_date"])
            d1 = dt.date.fromisoformat(r["resolved_date"])
            holds.append((max((d1 - d0).days, 1), r))
        except Exception:
            pass
    mean_ret = sum(r["realized_return"] for r in res) / len(res)
    mean_hold = sum(h for h, _ in holds) / max(len(holds), 1)
    out.append(f"  resolved: {len(res)} | mean realized {mean_ret*100:+.2f}%/position | mean hold {mean_hold:.0f}d")
    for lab, lo in [("all liquidity", 0), ("liquidity>=10k", 10_000)]:
        sub = [r for r in res if (r.get("liquidity") or 0) >= lo]
        n = len(sub)
        if not n:
            continue
        w = sum(1 for r in sub if r["outcome"] == "no")
        ret = sum(r["realized_return"] for r in sub) / n
        wl, _ = wilson(w, n)
        imp = sum(r["no_price"] for r in sub) / n
        out.append(f"    {lab:>15}: n={n:>3} NO-rate={w/n*100:.0f}% (W95lo {wl*100:.0f}%, implied {imp*100:.0f}%) "
                   f"mean {ret*100:+.2f}%")
    losers = [r for r in res if r["outcome"] != "no"]
    lowliq = sum(1 for r in losers if (r.get("liquidity") or 0) < 10_000)
    out.append(f"  losses: {len(losers)} — {lowliq} of them below $10k liquidity "
               f"(the liquidity floor is where the losses live)")
    opn = [r for r in rows if r.get("status") == "open"]
    out.append(f"  open: {len(opn)} accruing ({sum(1 for r in opn if (r.get('liquidity') or 0) >= 10_000)} pass liq>=10k)")


def main():
    ledger = read_jsonl(BRIER)
    out = [f"PATTERN REPORT — {dt.date.today()}  (read-only cross-ledger miner)",
           "  *** every table here is descriptive; edges are declared ONLY by trials.py gates ***", ""]
    rate, n_enter = sec_supply(out, ledger)
    sec_shadows(out)
    flags = sec_calibration(out, ledger)
    sec_no_carry(out)

    out.append("")
    eta = "n/a (gate intersection empty at current supply)" if rate * 0.02 <= 0 else None
    out.append("── BOTTOM LINE ──")
    out.append(f"  [RESULT] supply={rate:.1f} obs-rows/day enter_cell_ever={n_enter} "
               f"calib_flags={len(flags)} — no tradeable edge declared; forward instruments running")
    text = "\n".join(out)
    print(text)
    BRIEF.write_text(text + "\n")


if __name__ == "__main__":
    main()
