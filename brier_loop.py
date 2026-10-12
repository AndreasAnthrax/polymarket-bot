#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Brier-scored forecast loop for the DIRECTIONAL lane — the one lane retail can win (knowledge race, not speed race). Tests whether an independent forecaster (OBSERVER) can beat the Polymarket crowd's calibration. `baseline` measures the crowd's Brier (the bar) on resolved markets; `snapshot` logs open markets + market-implied prob for OBSERVER to forecast; `score` compares Brier(forecast) vs Brier(market) after resolution. NO trading.
# @jarvis-why: pnl_decompose showed the $1M wallet's edge is DIRECTIONAL (being right), and OBSERVER is a Brier-calibrated OSINT/forecast agent — the signal pipeline the directional lane needs. Forecasting alpha needs no HFT infra, only being better-calibrated than the crowd. This is the honest paper test of that.
# @jarvis-warning: PAPER. The crowd is a strong forecaster; beating its Brier is hard and the realistic edge is niche (specific event types OSINT sees first). `baseline` is the bar; if OBSERVER can't beat it on a category, that category isn't worth betting. Forecast input comes from OBSERVER (predict mode) — the loop scores it, it does not generate alpha itself.
# @jarvis-verify: python3 ~/code/polymarket-bot/brier_loop.py baseline --days 10
"""
Brier forecast loop vs the Polymarket crowd.

baseline  — on recently-resolved markets, take the market-implied prob at T-minus
            <window-hours> before resolution and the outcome; compute the crowd's
            Brier (mean (p-outcome)^2) + calibration buckets, segmented to find
            WHERE the crowd is least calibrated (= where a forecaster can win).
snapshot  — log open binary markets (slug, market_prob, end_date) to the ledger;
            OBSERVER (predict mode) fills forecast_prob; nothing scored yet.
score     — resolve ledger entries via Gamma; compute Brier(market) vs
            Brier(forecast) → directional alpha.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

from market_data import ipv4_only
try:
    import trials                             # multiple-testing correction (deflated Wilson + tamper-evident trial log)
except Exception:
    trials = None

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB = "https://clob.polymarket.com"
LEDGER = os.path.expanduser("~/code/polymarket-bot/brier_ledger.jsonl")
SCORE_GAMMA_TIMEOUT = float(os.environ.get("BRIER_SCORE_GAMMA_TIMEOUT", "6"))
SCORE_BUDGET_SECONDS = float(os.environ.get("BRIER_SCORE_BUDGET_SECONDS", "45"))


def get(url, params=None, t=25):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    # 2026-08-18: pinned to IPv4 — this host's IPv6 route to gamma blackholes and urllib has
    # no happy-eyeballs fallback, so each call stalled ~60s. See market_data.ipv4_only.
    with ipv4_only(), urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def get_paged(url, params=None, want=100, page=100, t=25):
    """Fetch up to `want` rows from a gamma list endpoint, paging correctly.

    2026-08-21: gamma silently CAPS a page at 100 rows no matter what `limit` you ask for —
    verified, limit=150/200/400/500 all return exactly 100. So a single call asking for more than
    100 does not error, it just quietly returns a quarter (or half) of what the caller believes it
    got. That is how weather_edge (asked 400) and forecaster (asked 200) were silently
    under-sampling their candidate pools.

    Advances by the number of rows ACTUALLY returned, never by the requested limit — the same
    mistake, in its skipping form, is what blinded no_carry_backfill for two months. A short page
    or an error ends the walk; gamma 422s past offset ~2100, and that ceiling is logged rather
    than swallowed.
    """
    params = dict(params or {})
    out, seen, off = [], set(), 0
    while len(out) < want:
        asked = min(page, want - len(out))
        params["limit"] = str(asked)
        params["offset"] = str(off)
        try:
            rows = get(url, params, t)
        except Exception as exc:
            print(f"  paged fetch stopped at offset {off}: {type(exc).__name__}: {exc}")
            break
        if not rows:
            break
        got = len(rows)
        # De-duplicate by market id. A volume-ordered walk can hand back the same row twice when
        # ranks shift between calls (observed: want=400 -> 398 unique). Callers here APPEND to
        # ledgers, so a repeat would inflate n with a market that only resolved once — the exact
        # kind of silent contamination the Brier ledger was already burned by.
        for m in rows:
            key = m.get("id") or m.get("conditionId") or m.get("slug")
            if key is not None and key in seen:
                continue
            if key is not None:
                seen.add(key)
            out.append(m)
        off += got                       # NOT `asked` — the server decides how much it gave us
        if got < asked:                  # short page = no more data
            break
    return out[:want]


def parse_json_field(v):
    if isinstance(v, str):
        try: return json.loads(v)
        except Exception: return None
    return v


def yes_token(m):
    toks = parse_json_field(m.get("clobTokenIds")) or []
    return toks[0] if toks else None


def winner_index(m):
    op = parse_json_field(m.get("outcomePrices"))
    if not op:
        return None
    vals = [float(x) for x in op]
    if max(vals) > 0.99 and m.get("closed"):
        return vals.index(max(vals))
    return None


def price_at(token, ts):
    # tight startTs/endTs window around the target (works for <7d ranges;
    # interval=max returns empty for many closed markets).
    try:
        ph = get(f"{CLOB}/prices-history",
                 {"market": token, "startTs": int(ts - 6 * 3600), "endTs": int(ts + 6 * 3600), "fidelity": 30})
        pts = [(int(x["t"]), float(x["p"])) for x in (ph.get("history", []) if isinstance(ph, dict) else ph)]
    except Exception:
        return None
    if not pts:
        return None
    best, bd = None, 1e18
    for t, p in pts:
        d = abs(t - ts)
        if d < bd:
            best, bd = p, d
    return best if bd < 12 * 3600 else None


def is_binary(m):
    outs = parse_json_field(m.get("outcomes")) or []
    return len(outs) == 2


def churny(q):
    q = (q or "").lower()
    return any(t in q for t in ("up or down", "up/down", " o/u", "spread:"))


def cmd_baseline(args):
    now = dt.datetime.now(dt.timezone.utc)
    mn = (now - dt.timedelta(days=args.days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    mx = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    # paginate recently-ENDED markets (end_date_min/max = real resolution window)
    pool = []
    for off in range(0, 600, 100):
        b = get(GAMMA, {"closed": "true", "end_date_min": mn, "end_date_max": mx,
                        "limit": "100", "offset": str(off), "order": "endDate", "ascending": "false"})
        if not b:
            break
        pool += b
        if len(b) < 100:
            break
    rows = []
    for m in pool:
        if not is_binary(m) or churny(m.get("question")):   # forecast EVENTS, not 5-min crypto churn
            continue
        wi = winner_index(m)
        if wi is None:
            continue
        try:
            end_ts = dt.datetime.fromisoformat((m.get("endDate") or "").replace("Z", "+00:00")).timestamp()
        except Exception:
            continue
        try:
            v = float(m.get("volumeNum") or m.get("volume") or 0)
        except Exception:
            v = 0
        if v < args.min_vol:
            continue
        tok = yes_token(m)
        if not tok:
            continue
        p = price_at(tok, int(end_ts - args.window_hours * 3600))   # market's YES prob T-window before resolution
        if p is None:
            continue
        outcome = 1 if wi == 0 else 0   # did YES win?
        rows.append({"slug": m.get("slug"), "q": m.get("question"), "p": p, "outcome": outcome, "vol": v})
        if len(rows) >= args.limit:
            break
    if not rows:
        print("no resolved binary markets found in window", file=sys.stderr); return 1
    brier = statistics.mean((r["p"] - r["outcome"]) ** 2 for r in rows)
    # calibration buckets
    buck = defaultdict(list)
    for r in rows:
        buck[int(min(r["p"], 0.999) * 10) * 10].append(r["outcome"])
    print(f"\nCrowd calibration BASELINE — {len(rows)} resolved binary markets, last {args.days}d, "
          f">${args.min_vol:,.0f} vol, priced {args.window_hours:.0f}h before resolution\n")
    print(f"  crowd Brier score: {brier:.4f}   (0.25=coinflip; lower=better; this is the BAR to beat)")
    print(f"  calibration (predicted% → actual%):")
    for b in sorted(buck):
        v = buck[b]
        print(f"    {b:>2}-{b+9}%: actual {100*sum(v)/len(v):4.0f}%  (n={len(v)})")
    # where is the crowd WORST? segment by how far from 0/1 (uncertain markets) and low volume
    mid = [r for r in rows if 0.2 <= r["p"] <= 0.8]
    if mid:
        bmid = statistics.mean((r["p"]-r["outcome"])**2 for r in mid)
        print(f"\n  on UNCERTAIN markets (20-80%): Brier {bmid:.4f} (n={len(mid)}) — "
              f"{'more room for a forecaster' if bmid>brier else 'still tight'}")
    print(f"\n  → A forecaster (OBSERVER) needs Brier < {brier:.4f} to have directional alpha.")
    return 0


def cmd_snapshot(args):
    ms = get_paged(GAMMA, {"active": "true", "closed": "false", "order": "volume24hr",
                           "ascending": "false"}, want=150)
    now = dt.datetime.now(dt.timezone.utc)
    logged = 0
    with open(LEDGER, "a", encoding="utf-8") as f:
        for m in ms:
            if not is_binary(m):
                continue
            try:
                end = dt.datetime.fromisoformat((m.get("endDate") or "").replace("Z", "+00:00"))
            except Exception:
                continue
            days_left = (end - now).total_seconds() / 86400
            if not (args.min_days <= days_left <= args.max_days):
                continue
            op = parse_json_field(m.get("outcomePrices")) or []
            try:
                mp = float(op[0]) if op else None
            except Exception:
                mp = None
            if mp is None or not (0.05 <= mp <= 0.95):   # skip near-certain (no forecasting value)
                continue
            rec = {"captured_at": now.isoformat(), "slug": m.get("slug"), "question": m.get("question"),
                   "market_prob": round(mp, 4), "forecast_prob": None, "forecast_source": None,
                   "end_date": m.get("endDate"), "outcome": None}
            f.write(json.dumps(rec) + "\n"); logged += 1
            if logged >= args.limit:
                break
    print(f"snapshot: logged {logged} open binary markets (5-95%, {args.min_days:.0f}-{args.max_days:.0f}d out) → {LEDGER}")
    print("next: OBSERVER predict mode fills forecast_prob for these; then `brier_loop.py score` after they resolve.")
    return 0


def cmd_pending(args):
    """List open ledger rows still needing a forecast (machine-readable)."""
    if not os.path.exists(LEDGER):
        print("(no ledger; run snapshot first)"); return 0
    rows = [json.loads(l) for l in open(LEDGER) if l.strip()]
    pend = [r for r in rows if r.get("outcome") is None and r.get("forecast_prob") is None]
    pend = pend[-args.limit:] if args.limit else pend
    for r in pend:
        print(f"{r['slug']} | market_prob={r['market_prob']} | ends={r.get('end_date','?')[:10]} | {r['question'][:80]}")
    print(f"({len(pend)} markets need a forecast)")
    return 0


def cmd_forecast(args):
    """Fill forecast_prob for the most-recent open row matching --slug.
    HARD-DEPRECATED 2026-07-04: this path caused the lookahead contamination — it fills forecasts
    into STALE captured rows with no freshness/closed check (e.g. 'Morocco 99%' logged 4h after the
    match ended). Use observer_scribe.py forecast, which re-captures live state and refuses
    contaminated writes. Kept behind --force-legacy for emergencies only."""
    if not getattr(args, "force_legacy", False):
        print("REFUSED: brier_loop forecast is deprecated (lookahead-contamination vector, 2026-07-04).\n"
              "Use: python3 observer_scribe.py forecast --slug <slug> --prob <p> [--sources --evidence --confidence]\n"
              "(observer_scribe re-checks live market state and refuses closed/ended/started markets.)",
              file=sys.stderr)
        return 3
    if not (0.0 <= args.prob <= 1.0):
        print("error: --prob must be in [0,1]", file=sys.stderr); return 2
    rows = [json.loads(l) for l in open(LEDGER) if l.strip()] if os.path.exists(LEDGER) else []
    hit = None
    for r in rows:                      # last matching open row wins
        if r.get("slug") == args.slug and r.get("outcome") is None:
            hit = r
    if not hit:
        print(f"error: no open market with slug {args.slug!r}", file=sys.stderr); return 1
    hit["forecast_prob"] = round(args.prob, 4)
    hit["forecast_source"] = args.source
    hit["forecasted_at"] = dt.datetime.now(dt.timezone.utc).isoformat()
    with open(LEDGER, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    print(json.dumps({"forecast_set": args.slug, "prob": hit["forecast_prob"], "source": args.source}))
    return 0


def cmd_score(args):
    if not os.path.exists(LEDGER):
        print("no ledger yet", file=sys.stderr); return 1
    rows = [json.loads(l) for l in open(LEDGER) if l.strip()]
    now = dt.datetime.now(dt.timezone.utc)

    def _ts(s):
        try:
            return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
        except Exception:
            return None

    # 2026-10-12 HEAD-OF-LINE FIX. Rows were checked in ledger order under a 25-check cap, and the
    # oldest rows can NEVER resolve: voided markets (tennis retirements settle 0.5/0.5, which
    # winner_index rightly refuses) and slugs gamma no longer returns. They took all 25 checks every
    # day, so from ~early August nothing behind them was ever scored — 816 past-end forecasts sat
    # ungraded and every forecast verdict froze at July's n. Now: void/missing are TERMINAL states,
    # and the least-recently-checked rows go first so no row can starve the rest.
    open_rows = []
    for r in rows:
        if r.get("outcome") is not None or r.get("score_terminal"):
            continue
        end = _ts(r.get("end_date"))
        if end and end > now:
            continue
        open_rows.append(r)
    open_rows.sort(key=lambda r: r.get("last_checked_at") or "")
    resolved_now = voided_now = 0
    checked = skipped_budget = score_errors = 0
    deadline = time.monotonic() + max(1, args.budget_seconds)
    for r in open_rows:
        if checked >= args.max_checks or time.monotonic() >= deadline:
            skipped_budget += 1
            continue
        try:
            g = get(GAMMA, {"slug": r["slug"], "closed": "true"}, t=args.gamma_timeout)
            checked += 1
        except Exception as e:
            checked += 1
            score_errors += 1
            r["last_score_error"] = f"{type(e).__name__}: {e}"
            g = None
        r["last_checked_at"] = now.isoformat()
        if g is None:
            continue
        if not g:
            r["score_misses"] = int(r.get("score_misses") or 0) + 1
            if r["score_misses"] >= 3:
                r["score_terminal"] = "missing_from_gamma"
            continue
        wi = winner_index(g[0])
        if wi is not None:
            r["outcome"] = 1 if wi == 0 else 0; resolved_now += 1
        elif g[0].get("closed"):
            prices = [float(x) for x in (parse_json_field(g[0].get("outcomePrices")) or [])]
            if prices and max(prices) < 0.99:
                r["score_terminal"] = "void"; voided_now += 1
    with open(LEDGER, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    scored = [r for r in rows if r.get("outcome") is not None]
    with_f = [r for r in scored if r.get("forecast_prob") is not None]

    if skipped_budget or score_errors or voided_now:
        print(f"  score resolver: checked {checked}, resolved {resolved_now}, voided {voided_now}, "
              f"errors {score_errors}, skipped_by_budget {skipped_budget}")

    # timestamp-integrity guard (2026-07-04): a "forecast" logged AFTER the market ended, or logged
    # hours after the crowd price it's graded against, is lookahead — not a forecast. Found live:
    # observer row 'Will Morocco win on 2026-07-04?' 99% logged 4h post-match vs a 29h-old crowd
    # price. 12 post-resolution + 81 stale-gap observer rows were inflating the OBSERVER verdict
    # (clean-only rows: crowd BEATS observer). Excluded rows are counted, never silently dropped.
    def _tainted(r):
        if r.get("quarantined"):
            return "quarantined"
        ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
        if ft and et and ft > et:
            return "post_resolution"
        if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
            return "stale_crowd_gap"
        return None

    taint, kept = {}, []
    for r in with_f:
        t = _tainted(r)
        if t:
            taint[t] = taint.get(t, 0) + 1
        else:
            kept.append(r)
    if taint:
        print("  ⚠ excluded from scoring (timestamp integrity): "
              + ", ".join(f"{k}={v}" for k, v in sorted(taint.items())))
    with_f = kept
    pending_f = [r for r in rows if r.get("outcome") is None and r.get("forecast_prob") is not None]
    print(f"score: {resolved_now} newly resolved; {len(scored)} resolved, {len(with_f)} scored-with-forecast, "
          f"{len(pending_f)} forecasts awaiting resolution")
    if scored:
        bm = statistics.mean((r["market_prob"] - r["outcome"]) ** 2 for r in scored)
        print(f"  market Brier (all resolved): {bm:.4f}")
    if with_f:
        bm_all = statistics.mean((r["market_prob"] - r["outcome"]) ** 2 for r in with_f)
        bf_all = statistics.mean((r["forecast_prob"] - r["outcome"]) ** 2 for r in with_f)
        print(f"  forecasted set (ALL sources, n={len(with_f)}): market {bm_all:.4f}  vs  forecast {bf_all:.4f}")
        # PER-SOURCE verdict — each forecast_source is a distinct hypothesis with its own multiplicity family.
        # Paired per-market sign test + Wilson lower bound DEFLATED by distinct hypotheses tested (trials.py).
        groups = defaultdict(list)
        for r in with_f:
            groups[r.get("forecast_source") or "unknown"].append(r)
        for src in sorted(groups):
            g = groups[src]; nb = len(g)
            bm2 = statistics.mean((r["market_prob"] - r["outcome"]) ** 2 for r in g)
            bf = statistics.mean((r["forecast_prob"] - r["outcome"]) ** 2 for r in g)
            wins = sum(1 for r in g
                       if (r["forecast_prob"] - r["outcome"]) ** 2 < (r["market_prob"] - r["outcome"]) ** 2)
            tid = f"observer_vs_crowd|src={src}"
            N, wl_def = None, None
            if trials:
                try:
                    N = trials.family_N("brier", tid)
                    wl_def = trials.wilson_lower_deflated(wins / nb, nb, N)
                except Exception as e:
                    print(f"  (trials unavailable: {e})", file=sys.stderr)
            if wl_def is None:
                wl_def = trials.wilson_lower(wins / nb, nb) if trials else wins / nb
            edge = (bf < bm2) and wl_def > 0.5
            print(f"\n  [{src}] n={nb}: market {bm2:.4f}  vs  forecast {bf:.4f}")
            print(f"    paired win-rate (forecast more accurate per market): {wins}/{nb} = {wins/nb*100:.1f}%"
                  + (f" | deflated↓ {wl_def*100:.1f}% (N={N})" if N else ""))
            print(f"    → {'BEATS the market (directional alpha, survives multiplicity)' if edge else 'no alpha — not better-calibrated with confidence'}")
            if trials and N:
                try:
                    trials.record("brier", tid, n=nb, stat=round(bf - bm2, 4), verdict=("EDGE" if edge else "NO_EDGE"))
                except Exception:
                    pass
            print(f"    [RESULT] {'EDGE' if edge else 'NO_EDGE'} src={src} n={nb} paired_win={wins/nb*100:.1f}% "
                  f"market_brier={bm2:.4f} forecast_brier={bf:.4f} trials={N if N else '-'}")
    elif pending_f:
        print(f"  ({len(pending_f)} OBSERVER forecasts logged, awaiting market resolution — Brier comparison pending)")
    else:
        print("  (no forecasts logged yet)")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Brier forecast loop vs the Polymarket crowd")
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("baseline"); b.add_argument("--days", type=float, default=10); b.add_argument("--window-hours", type=float, default=48); b.add_argument("--min-vol", type=float, default=20000); b.add_argument("--limit", type=int, default=120)
    s = sub.add_parser("snapshot"); s.add_argument("--min-days", type=float, default=1); s.add_argument("--max-days", type=float, default=21); s.add_argument("--limit", type=int, default=25)
    p = sub.add_parser("pending"); p.add_argument("--limit", type=int, default=10)
    fc = sub.add_parser("forecast"); fc.add_argument("--slug", required=True); fc.add_argument("--prob", type=float, required=True); fc.add_argument("--source", default="observer"); fc.add_argument("--force-legacy", action="store_true", help="bypass the 2026-07-04 deprecation (emergencies only — no contamination checks)")
    sc = sub.add_parser("score")
    sc.add_argument("--gamma-timeout", type=float, default=SCORE_GAMMA_TIMEOUT)
    sc.add_argument("--budget-seconds", type=float, default=SCORE_BUDGET_SECONDS)
    sc.add_argument("--max-checks", type=int, default=200)
    args = ap.parse_args()
    return {"baseline": cmd_baseline, "snapshot": cmd_snapshot, "pending": cmd_pending,
            "forecast": cmd_forecast, "score": cmd_score}[args.cmd](args)


if __name__ == "__main__":
    sys.exit(main())
