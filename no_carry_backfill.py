#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: HISTORICAL NO-carry backtest. Reconstructs (entry NO price, days-held, resolved outcome) for RESOLVED long-tail Polymarket markets using the FREE public data-api trades feed (no subgraph, no paid Goldsky) + gamma resolution. Produces the favorite-longshot-bias calibration (NO-price bucket → realized NO-resolution rate, Wilson-95 lower bound) and realized carry P&L — i.e. the edge test for the NO-carry lane, from history, NOW (vs waiting months for no_carry_logger).
# @jarvis-why: The on-chain subgraph path is dead (Goldsky: Polymarket left subgraphs at the 2026-04-28 v2 migration; public endpoints return incomplete data; replacement is paid). But data-api/trades?market=<conditionId> is public/free and serves historical fills (price+timestamp+outcome) for resolved markets. Combined with gamma outcomePrices that gives the (entry,outcome) pairs the backtest needs.
# @jarvis-warning: PAPER / BACKTEST. No orders. Entry NO price = median of fills within a window around (resolution − lookback); a fill price is a proxy for the market mid. data-api/trades is recent-first, paginated by offset (cap --max-pages); very high-volume markets may not page back far enough → such markets are SKIPPED (logged), not faked. "Historical simulation only." A position wins (resolves NO) → +carry; loses (resolves YES) → −100%.
# @jarvis-verify: python3 ~/code/polymarket-bot/no_carry_backfill.py --max-markets 80

from __future__ import annotations

import argparse
import datetime as dt
import json
import statistics
import sys
import time
from pathlib import Path

import no_carry_scan as S                    # get(), parse_iso(), GAMMA
from crypto_taker_sim import wilson_lower
try:
    import trials                             # multiple-testing correction (deflated Wilson + tamper-evident trial log)
except Exception:
    trials = None

DATA_TRADES = "https://data-api.polymarket.com/trades"
BOT_DIR = Path.home() / "code" / "polymarket-bot"
OUT = BOT_DIR / "no_carry_backfill_records.jsonl"


def parse_ts(s):
    """gamma closedTime ('2026-03-19 23:20:15+00') or ISO endDate → unix seconds, or None."""
    if not s:
        return None
    s = s.strip().replace(" ", "T", 1)
    if s.endswith("+00"):
        s = s[:-3] + "+00:00"
    s = s.replace("Z", "+00:00")
    try:
        return int(dt.datetime.fromisoformat(s).timestamp())
    except Exception:
        return None


def fetch_resolved(max_markets, min_volume=50000):
    """Resolved binary Yes/No markets with a conditionId + resolution timestamp.

    `min_volume` is a SAMPLE-EFFICIENCY filter, not a new hypothesis. Long-lived markets are under
    1% of all resolutions — the feed is overwhelmingly same-day sports/crypto micro-markets — so an
    unfiltered scan spends its whole offset budget on rows this lane can never use. Measured hit
    rate for life>=21d: 4% unfiltered, 37% at 50k volume, 47% at 250k. This does NOT narrow the
    study's universe: the NO-carry lane already restricts itself to >=$10k-liquidity markets, so
    illiquid rows were never candidates. It is stated here because it IS a selection choice.
    """
    # 2026-08-21 PAGINATION FIX. This asked gamma for limit=200 and then advanced `off += 200`.
    # Gamma silently CAPS a page at 100 rows (verified: limit=200 and limit=500 both return 100),
    # so every page skipped rows 100-199 — the loop read half the dataset and then terminated
    # early. That is what blinded this lane from ~2026-06-21: scanned markets fell from ~1500 to
    # ~370 and the weekly trial n collapsed from 24 to 1-2. Advance by what the server ACTUALLY
    # returned, so a future cap change cannot reintroduce the hole.
    PAGE = 100
    out, off = [], 0
    while len(out) < max_markets:
        try:
            params = {"closed": "true", "limit": str(PAGE), "offset": str(off),
                      "order": "volume", "ascending": "false"}
            if min_volume:
                params["volume_num_min"] = str(int(min_volume))
            ms = S.get(S.GAMMA, params)
        except Exception as exc:
            # Gamma 500s past offset ~2000-3000. This used to `break` SILENTLY, so the lane's
            # hard ceiling was invisible and looked like "that is all the data there is".
            print(f"  page fetch stopped at offset {off}: {type(exc).__name__}: {exc}")
            break
        if not ms:
            break
        got = len(ms)
        for m in ms:
            try:
                outs = [o.lower() for o in json.loads(m.get("outcomes"))]
                prices = [float(x) for x in json.loads(m.get("outcomePrices"))]
            except Exception:
                continue
            if outs != ["yes", "no"] or set(prices) != {0.0, 1.0} or not m.get("conditionId"):
                continue
            rts = parse_ts(m.get("closedTime")) or parse_ts(m.get("endDate"))
            cts = parse_ts(m.get("createdAt")) or parse_ts(m.get("startDate"))
            if not rts or not cts:
                continue
            out.append({"q": (m.get("question") or "")[:70], "slug": m.get("slug"),
                        "cid": m["conditionId"], "no_won": prices[1] == 1.0,
                        "resolve_ts": rts, "life_days": (rts - cts) / 86400.0})
            if len(out) >= max_markets:
                break
        off += got                      # NOT the requested limit — see the fix note above
        if got < PAGE:                  # short page = last page
            break
    return out


def no_entry_price(cid, target_ts, window_days, max_pages):
    """Median NO price among fills within ±window of target_ts, paging trades (recent-first) back to it.
    NO price of a fill = price if outcome=='No' else 1-price. Returns (no_price, actual_lookback_days)
    or (None, reason)."""
    win = window_days * 86400
    collected = []           # (ts, no_price)
    oldest_seen = None
    for pg in range(max_pages):
        try:
            tr = S.get(DATA_TRADES, {"market": cid, "limit": "1000", "offset": str(pg * 1000)})
        except Exception:
            break
        if not tr:
            break
        for t in tr:
            ts = t.get("timestamp"); pr = t.get("price"); oc = (t.get("outcome") or "").lower()
            if ts is None or pr is None or oc not in ("yes", "no"):
                continue
            no_p = float(pr) if oc == "no" else 1.0 - float(pr)
            collected.append((ts, no_p))
            oldest_seen = ts if oldest_seen is None else min(oldest_seen, ts)
        if oldest_seen is not None and oldest_seen <= target_ts - win:
            break                                  # paged back past the entry window
        if len(tr) < 1000:
            break                                  # exhausted all trades
    if not collected:
        return None, "no_trades"
    near = [p for ts, p in collected if abs(ts - target_ts) <= win]
    if near:
        return statistics.median(near), None
    # no fills in the window; if our oldest trade is still AFTER the target, we couldn't page deep enough
    if oldest_seen > target_ts:
        return None, "too_shallow"
    # else use the nearest fill at/older than target
    older = [(ts, p) for ts, p in collected if ts <= target_ts]
    if older:
        ts, p = max(older, key=lambda x: x[0])
        return p, None
    return None, "no_prior_fill"


def main() -> int:
    ap = argparse.ArgumentParser(description="Historical NO-carry backtest via free data-api trades")
    ap.add_argument("--min-no", type=float, default=0.85, help="long-tail band low (NO entry price)")
    ap.add_argument("--max-no", type=float, default=0.97, help="long-tail band high")
    ap.add_argument("--lookback-days", type=float, default=14.0, help="enter this many days before resolution")
    ap.add_argument("--window-days", type=float, default=3.0, help="± window around the entry point to median fills")
    ap.add_argument("--cross-c", type=float, default=1.0, help="cents crossed to buy NO (taker)")
    ap.add_argument("--max-markets", type=int, default=400, help="resolved markets to scan")
    ap.add_argument("--min-life-days", type=float, default=21.0, help="only markets that lived >= this long (NO-carry is a long-duration lane; short daily/sports markets excluded)")
    ap.add_argument("--min-volume", type=float, default=50000.0,
                    help="volume floor for sample efficiency (0 = off); see fetch_resolved")
    ap.add_argument("--max-pages", type=int, default=6, help="trade pages (×1000) to page back per market")
    ap.add_argument("--stake", type=float, default=100.0, help="$/position for basket P&L")
    ap.add_argument("--write", action="store_true", help="write per-position records to no_carry_backfill_records.jsonl")
    a = ap.parse_args()

    print(f"Fetching up to {a.max_markets} resolved binary markets…", file=sys.stderr)
    mkts = fetch_resolved(a.max_markets)
    print(f"  {len(mkts)} resolved Yes/No markets; reconstructing NO entry @ {a.lookback_days:.0f}d before resolution…", file=sys.stderr)

    long_lived = [m for m in mkts if m["life_days"] >= a.min_life_days]
    print(f"  {len(long_lived)}/{len(mkts)} lived >= {a.min_life_days:.0f}d (NO-carry's long-duration regime)", file=sys.stderr)

    recs, skips = [], {"no_trades": 0, "too_shallow": 0, "no_prior_fill": 0, "not_longtail": 0, "short_life": len(mkts) - len(long_lived)}
    for i, m in enumerate(long_lived):
        target = m["resolve_ts"] - int(a.lookback_days * 86400)
        no_p, why = no_entry_price(m["cid"], target, a.window_days, a.max_pages)
        if no_p is None:
            skips[why] = skips.get(why, 0) + 1
            continue
        if not (a.min_no <= no_p <= a.max_no):
            skips["not_longtail"] += 1
            continue
        entry = min(no_p + a.cross_c / 100.0, 0.999)
        ret = (1 - entry) / entry if m["no_won"] else -1.0
        recs.append({"slug": m["slug"], "q": m["q"], "no_entry": round(no_p, 4),
                     "entry_cost": round(entry, 4), "no_won": m["no_won"],
                     "lookback_days": a.lookback_days, "realized_return": round(ret, 4)})
        if (i + 1) % 25 == 0:
            print(f"    …{i+1}/{len(long_lived)} scanned, {len(recs)} long-tail positions", file=sys.stderr)
        time.sleep(0.02)

    print(f"\nHistorical NO-carry backtest — REAL resolved markets (data-api trades + gamma resolution)")
    print(f"  *** Historical simulation only. Not a trade recommendation. ***")
    print(f"  band NO {a.min_no:.2f}–{a.max_no:.2f} | entry {a.lookback_days:.0f}d pre-resolution | +{a.cross_c}c cross\n")
    print(f"  resolved scanned: {len(mkts)}   long-lived (>= {a.min_life_days:.0f}d): {len(long_lived)}   "
          f"long-tail positions reconstructed: {len(recs)}")
    print(f"  skipped: short-life {skips['short_life']}, not-long-tail {skips['not_longtail']}, "
          f"no-trades {skips['no_trades']}, too-deep-to-page {skips['too_shallow']}, no-prior-fill {skips.get('no_prior_fill',0)}")
    if not recs:
        print("\n  no long-tail positions reconstructed — widen band or raise --max-markets/--max-pages.")
        return 0

    wins = sum(1 for r in recs if r["no_won"])
    mean_ret = statistics.mean(r["realized_return"] for r in recs)
    worst = min(r["realized_return"] for r in recs)
    n = len(recs)
    print(f"\n  REALIZED (equal-weight ${a.stake:.0f}/position):")
    print(f"    win rate (resolved NO):  {wins/n*100:.1f}%  ({wins}/{n})")
    print(f"    mean realized return:    {mean_ret*100:+.2f}%   (carry on wins, -100% on losses)")
    print(f"    worst single position:   {worst*100:+.0f}%")
    print(f"    basket P&L on ${a.stake*n:.0f} deployed: ${mean_ret*a.stake*n:+.2f}")

    print(f"\n  CALIBRATION — the edge test (realized NO-rate vs price implied at entry):")
    print(f"    {'NO band':>11} {'n':>4} {'implied':>8} {'realized':>9} {'Wilson95↓':>10}  read")
    for lo, hi in [(0.85, 0.90), (0.90, 0.93), (0.93, 0.95), (0.95, 0.971)]:
        b = [r for r in recs if lo <= r["no_entry"] < hi]
        if not b:
            continue
        k = sum(1 for r in b if r["no_won"]); nb = len(b)
        implied = statistics.mean(r["no_entry"] for r in b); realized = k / nb
        wl = wilson_lower(realized, nb)
        read = "EDGE" if wl > implied else ("noisy+" if realized > implied else "no edge")
        print(f"    {lo:.2f}-{hi:.2f} {nb:>4} {implied*100:>7.1f}% {realized*100:>8.1f}% {wl*100:>9.1f}%  {read}")

    overall_wl = wilson_lower(wins / n, n)
    overall_imp = statistics.mean(r["no_entry"] for r in recs)
    bar = overall_imp + a.cross_c / 100.0
    # multiple-testing correction: deflate the Wilson bar by the number of distinct hypotheses ever tested
    tid = f"band={a.min_no}-{a.max_no}|lookback={a.lookback_days}|window={a.window_days}|cross={a.cross_c}|minlife={a.min_life_days}"
    N, overall_wl_def = None, overall_wl
    if trials:
        try:
            N = trials.family_N("no_carry", tid)
            overall_wl_def = trials.wilson_lower_deflated(wins / n, n, N)
        except Exception as e:
            print(f"  (trials unavailable: {e}; using raw Wilson)", file=sys.stderr)
    edge_flag = overall_wl_def > bar
    verdict = ("EDGE: deflated Wilson lower bound of realized NO-rate beats the price paid — favorite-longshot bias survives multiplicity"
               if edge_flag else
               "NO MEASURABLE EDGE: realized NO-rate doesn't beat price+cross with confidence — carry ≈ fair (calibrated)")
    print(f"\n  overall: implied {overall_imp*100:.1f}% | realized {wins/n*100:.1f}% | Wilson95↓ {overall_wl*100:.1f}%"
          + (f" | deflated↓ {overall_wl_def*100:.1f}% (N={N})" if N else ""))
    print(f"  → {verdict}")
    if trials and N:
        try:
            trials.record("no_carry", tid, n=n, stat=round(wins / n, 4), verdict=("EDGE" if edge_flag else "NO_EDGE"))
        except Exception:
            pass
    # machine-readable marker for the cron wrapper (QUIET/ALERT classification)
    print(f"\n  [RESULT] {'EDGE' if edge_flag else 'NO_EDGE'} n={n} win={wins/n*100:.1f}% mean_ret={mean_ret*100:+.2f}% trials={N if N else '-'}")

    if a.write:
        OUT.write_text("".join(json.dumps(r) + "\n" for r in recs))
        print(f"\n  wrote {len(recs)} records → {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
