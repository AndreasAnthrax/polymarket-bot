#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: STABILITY SWEEP for the smart-money copy-trade lane. Re-runs the copy backtest across
#   MANY as-of dates (not one window), then breaks realized results down by trader, odds bucket, market
#   category, time-to-resolution, liquidity and spread — and treats each WALLET as ONE behavioral source
#   (effective-N = #wallets, NOT #positions). Emits a single verdict: EDGE / WEAK_EDGE / FALSE_POSITIVE /
#   NO_EDGE. Built to answer "is the +4.38% markout a real edge or one favorite-betting wallet + a lucky
#   as-of window?"
# @jarvis-why: The lane flashed EDGE on as-of 2026-05-18 (95.3% win, n=706) but −1.64%/−1.74% NO_EDGE and
#   even qualified=0 on nearby dates — all 706 bets from ONE wallet (Sharky6999), 84% favorites. One window
#   + one wallet ≠ an edge. This quantifies that instability instead of trusting a single run.
# @jarvis-warning: PAPER / BACKTEST / READ-ONLY. Reuses smart_money_sim's fetch/qualify/copy fns verbatim
#   (lookahead-safe: qualify pre-as-of, copy post-as-of, book at resolution). Does NOT write
#   smart_money_ledger.jsonl. Network = same as ONE smart_money_sim run: fills + resolution + gamma meta
#   fetched ONCE, then each as-of date is a pure in-memory ts re-split (gamma meta cached by harvest_quality).
# @jarvis-verify: python3 ~/code/polymarket-bot/smart_money_sweep.py --top 40 --dates 2026-05-25,2026-06-01,2026-06-08,2026-06-15

from __future__ import annotations

import argparse
import datetime as dt
import sys
from collections import defaultdict

import smart_money_sim as SM
import harvest_quality as HQ

try:
    import trials
except Exception:
    trials = None


def _as_of_ts(date_str: str) -> int:
    return int(dt.datetime.fromisoformat(date_str).replace(tzinfo=dt.timezone.utc).timestamp())


def _default_dates() -> list[str]:
    # weekly cadence across the harvested window; 05-18 is the original "EDGE" window (Sharky6999)
    return ["2026-05-18", "2026-05-25", "2026-06-01", "2026-06-08", "2026-06-15", "2026-06-22"]


def _enrich(rec, cache, slug2cid) -> dict:
    cid = slug2cid.get(rec.get("slug"))
    m = cache.get(f"cid:{cid}") if cid else None
    m = m or {}
    rec = dict(rec)
    rec["category"] = HQ.category_of(rec.get("title"), m.get("category"))
    rec["odds_bucket"] = HQ.odds_bucket(rec.get("entry") or rec.get("fill_price"))
    h = HQ.horizon_days(rec.get("ts"), m.get("end_date"))
    rec["horizon_band"] = HQ.horizon_band(h)
    rec["liquidity"] = m.get("liquidity")
    rec["liquidity_band"] = HQ.liquidity_band(m.get("liquidity"))
    rec["spread"] = m.get("spread")
    return rec


def sweep(dates, top, period, q, cp, max_trade_pages) -> dict:
    print(f"Fetching leaderboard ({period}) top {top}…", file=sys.stderr)
    board = SM.fetch_leaderboard(period, top)
    if not board:
        return {"error": "no leaderboard rows"}

    # fetch every wallet's fills ONCE; build slug→conditionId (trade slugs ≠ gamma slugs, so we
    # enrich by cid, which gamma serves via condition_ids+closed=true)
    traders, all_cids, slug2cid = [], set(), {}
    for row in board:
        w = row.get("proxyWallet")
        if not w:
            continue
        fills = SM.fetch_trades(w, max_trade_pages)
        for t in fills:
            if t.get("conditionId"):
                all_cids.add(t["conditionId"])
                if t.get("slug"):
                    slug2cid[t["slug"]] = t["conditionId"]
        traders.append({"wallet": w, "name": row.get("userName") or w[:10], "fills": fills})
    print(f"  {len(traders)} traders, {len(all_cids)} markets; resolving + enriching once…", file=sys.stderr)

    res = SM.batch_resolve(all_cids)                 # winner index per resolved market
    print(f"  resolved {len(res)}/{len(all_cids)}", file=sys.stderr)

    # per as-of window: split, qualify, copy, book (enrichment deferred until we know the copied slugs)
    per_window, window_settled = [], {}
    for date in dates:
        as_of_ts = _as_of_ts(date)
        positions, qualified = [], 0
        for tr in traders:
            pre = [t for t in tr["fills"] if t.get("timestamp", 0) < as_of_ts]
            post = [t for t in tr["fills"] if t.get("timestamp", 0) >= as_of_ts]
            passed, _m = SM.qualify(pre, res, q)
            if not passed:
                continue
            qualified += 1
            for r in SM.copy_fills(post, res, cp, want_mid=False):
                r["wallet"] = tr["wallet"]
                r["trader_name"] = tr["name"]
                r["as_of"] = date
                positions.append(r)
        settled = [r for r in positions if r.get("status") == "settled"]
        window_settled[date] = settled
        per_window.append({"as_of": date, "qualified": qualified, "n_raw": len(settled)})

    # enrich ONLY the markets actually copied (by conditionId; closed-aware fetch in harvest_quality)
    need_cids = sorted({slug2cid.get(r.get("slug")) for s in window_settled.values()
                        for r in s if slug2cid.get(r.get("slug"))})
    print(f"  enriching {len(need_cids)} copied markets (by conditionId)…", file=sys.stderr)
    meta_cache = HQ.fetch_market_meta(condition_ids=need_cids)

    all_settled = []
    for w in per_window:
        enriched = [_enrich(r, meta_cache, slug2cid) for r in window_settled[w["as_of"]]]
        all_settled.extend(enriched)
        mk = HQ.pooled_markout(enriched)
        eff = HQ.effective_n(enriched, "wallet")
        wr = (sum(1 for r in enriched if r.get("win")) / len(enriched)) if enriched else 0.0
        w.update({"n": len(enriched), "eff_n": eff, "markout": mk, "winrate": wr})
        print(f"    {w['as_of']}: qualified={w['qualified']} settled={len(enriched)} "
              f"eff_n={eff} markout={mk*100:+.2f}% win={wr*100:.1f}%", file=sys.stderr)

    return {"per_window": per_window, "settled": all_settled, "n_traders": len(traders), "top": top,
            "period": period, "q": q, "cp": cp, "dates": dates}


def _breakdown(positions, dim) -> list[dict]:
    by = defaultdict(list)
    for p in positions:
        by[p.get(dim, "n/a")].append(p)
    rows = []
    for k, ps in by.items():
        rows.append({"key": k, "n": len(ps), "eff_n": HQ.effective_n(ps, "wallet"),
                     "markout": HQ.pooled_markout(ps),
                     "winrate": sum(1 for x in ps if x.get("win")) / len(ps) if ps else 0.0})
    return sorted(rows, key=lambda r: r["markout"])


def analyze(result: dict) -> dict:
    pw = result["per_window"]
    settled = result["settled"]
    window_mks = [w["markout"] for w in pw if w["n"] > 0]
    window_signs = [m > 0 for m in window_mks]
    pooled = HQ.pooled_markout(settled)
    eff_n = HQ.effective_n(settled, "wallet")
    fav = HQ.favorite_share(settled)
    wr = (sum(1 for r in settled if r.get("win")) / len(settled)) if settled else 0.0
    tid = (f"top={result['top']}|wr={result['q']['min_winrate']}|pf={result['q']['min_profit_factor']}"
           f"|pnl={result['q']['min_total_pnl']}|windows={len(pw)}")
    dlo = HQ.deflated_lower(wr, eff_n, "smart_money_sweep", tid)
    verdict = HQ.classify_edge(pooled, window_signs, eff_n, eff_n <= 1, fav, dlo)
    gate = HQ.win_quality_gate({
        "pooled_markout": pooled, "window_signs": window_signs, "eff_n": eff_n,
        "fav_share": fav, "deflated_lo": dlo, "source": "leaderboard-copy", "category": "mixed",
    })
    breakdowns = {dim: _breakdown(settled, dim) for dim in
                  ("trader_name", "odds_bucket", "category", "horizon_band", "liquidity_band")}
    if trials:
        try:
            trials.record("smart_money_sweep", tid, n=eff_n, stat=round(pooled, 4), verdict=verdict,
                          note=f"windows={len(pw)} eff_n={eff_n} fav={fav:.2f}")
        except Exception:
            pass
    return {"verdict": verdict, "pooled_markout": pooled, "eff_n": eff_n, "fav_share": fav,
            "winrate": wr, "deflated_lo": dlo, "window_mks": window_mks, "gate": gate,
            "breakdowns": breakdowns, "per_window": pw, "n_settled": len(settled)}


def format_report(result: dict, an: dict) -> str:
    L = []
    L.append("## Smart-money copy-trade — STABILITY SWEEP")
    L.append("_Paper / backtest. Each WALLET counts as ONE source (effective-N = #wallets, not #bets)._\n")
    L.append(f"Verdict: **{an['verdict']}**   pooled markout {an['pooled_markout']*100:+.2f}%   "
             f"effective-N (wallets) {an['eff_n']}   raw win-rate {an['winrate']*100:.1f}%   "
             f"deflated win↓ {an['deflated_lo']*100:.1f}%   favorite-share {an['fav_share']*100:.0f}%\n")
    L.append("### Stability across as-of windows")
    L.append("| as-of | qualified | settled | eff-N | markout | win% |")
    L.append("|---|---|---|---|---|---|")
    for w in an["per_window"]:
        L.append(f"| {w['as_of']} | {w['qualified']} | {w['n']} | {w['eff_n']} | "
                 f"{w['markout']*100:+.2f}% | {w['winrate']*100:.0f}% |")
    flips = "stable" if all(m > 0 for m in an["window_mks"]) or all(m <= 0 for m in an["window_mks"]) else "SIGN-FLIPS"
    L.append(f"\n→ window markouts: {[round(m*100,2) for m in an['window_mks']]}  → **{flips}**\n")
    for dim, rows in an["breakdowns"].items():
        L.append(f"### By {dim.replace('_',' ')}")
        L.append("| slice | n | eff-N | markout | win% |")
        L.append("|---|---|---|---|---|")
        for r in rows:
            L.append(f"| {r['key']} | {r['n']} | {r['eff_n']} | {r['markout']*100:+.2f}% | {r['winrate']*100:.0f}% |")
        L.append("")
    g = an["gate"]
    L.append("### Win-quality gate")
    L.append(f"pass={g['pass']} verdict={g['verdict']}")
    for r in g["reasons"]:
        L.append(f"- ✗ {r}")
    return "\n".join(L)


def main() -> int:
    cfg = SM.load_config()
    q0, c0, l0 = cfg.get("qualify", {}), cfg.get("copy", {}), cfg.get("limits", {})
    ap = argparse.ArgumentParser(description="Smart-money copy-trade stability sweep (paper)")
    ap.add_argument("--top", type=int, default=cfg.get("top_n", 40))
    ap.add_argument("--period", default=cfg.get("leaderboard_period", "month"))
    ap.add_argument("--dates", default=",".join(_default_dates()), help="comma-separated YYYY-MM-DD as-of dates")
    a = ap.parse_args()

    q = {"min_winrate": q0.get("min_winrate", 0.60), "min_profit_factor": q0.get("min_profit_factor", 1.5),
         "min_consistency": q0.get("min_consistency", 0.70), "min_total_pnl": q0.get("min_total_pnl", 500.0),
         "whale_max_share": q0.get("whale_max_share", 0.30), "min_closed": q0.get("min_closed", 15),
         "consistency_window": q0.get("consistency_window", 20)}
    cp = {"size_scale": c0.get("size_scale", 0.10), "max_size_usd": c0.get("max_size_usd", 50.0),
          "slippage_c": c0.get("slippage_c", 1.0), "fee_c": c0.get("fee_c", 0.0)}
    dates = [d.strip() for d in a.dates.split(",") if d.strip()]

    result = sweep(dates, a.top, a.period, q, cp, l0.get("max_trade_pages", 4))
    if result.get("error"):
        print(result["error"], file=sys.stderr); return 1
    an = analyze(result)
    print("\n" + format_report(result, an))
    print(f"\n[RESULT] {an['verdict']} eff_n={an['eff_n']} markout={an['pooled_markout']*100:+.2f}% "
          f"win={an['winrate']*100:.1f}% windows={len(an['per_window'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
