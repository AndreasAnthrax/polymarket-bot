#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Paper news-reaction logger / backtester for the directional-news lane. For each breaking headline, measures whether a fast trader could have profited AT the headline — or whether the market had already repriced before the news surfaced. De-risks the news-latency strategy before any execution build (same philosophy as the arb/LP paper sims).
# @jarvis-why: The betguy1718 play ($5K on Claude-4.8-by-May-31, 84c->100c) is the directional lane. The open question: is the edge capturable from a news FEED, or is the feed too slow? This answers it with real price-history data.
# @jarvis-warning: PAPER / BACKTEST. It does not trade. The headline timestamps come from feeds (e.g. @Polymarket breaking ticker) that may themselves LAG the market — that lag is precisely what this measures. A "capturable" verdict here is necessary but NOT sufficient for live edge (you'd still need to beat other bots to the fill).
# @jarvis-verify: python3 ~/code/polymarket-bot/news_logger.py
"""
News-reaction backtester for Polymarket.

For each (headline, timestamp, market_slug, side) event it:
  1. Resolves the market (Gamma, incl. closed/archived) -> YES clobTokenId + final price.
  2. Pulls CLOB price-history in a window around the headline timestamp.
  3. Measures the LATENCY EDGE:
       - price 30m BEFORE the headline   (could an early/conviction trader have gotten in cheap?)
       - price AT the headline            (what a feed-driven bot could realistically pay)
       - price 15m AFTER                  (did it keep moving?)
       - final / resolution price
     and computes the would-be P&L of buying `side` at each, to resolution.
  4. Verdict per event:
       - "ALREADY PRICED"  : market moved >threshold toward resolution BEFORE the headline
                             -> the news feed is too slow to be a tradeable signal.
       - "CAPTURABLE"      : meaningful gap still open at headline time.

Seed events below are real, drawn from the @Polymarket breaking ticker scraped
2026-05-28. Add more via a JSON file: --events path.json  (list of objects with
headline / ts_utc / slug / side).
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.parse
import urllib.request

GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB_HIST = "https://clob.polymarket.com/prices-history"
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}

# Real breaking events (UTC). side = the outcome the news confirms.
SEED_EVENTS = [
    {"headline": "Anthropic officially releases Claude 4.8",
     "ts_utc": "2026-05-28T16:52:00Z", "slug": "claude-4pt8-released-by-may-31", "side": "YES"},
    {"headline": "White House 'aliens.gov' revealed as immigrant-reporting site",
     "ts_utc": "2026-05-28T22:51:00Z", "slug": "aliensgov-confirmed-as-immigration-website", "side": "YES"},
]


def _get(url, params=None, timeout=25):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
        return json.loads(r.read())


def resolve_market(slug):
    for params in ({"slug": slug}, {"slug": slug, "closed": "true"},
                   {"slug": slug, "closed": "true", "archived": "true"}):
        try:
            r = _get(GAMMA, params)
        except Exception:
            r = []
        if r:
            return r[0]
    return None


def yes_token(m):
    toks = m.get("clobTokenIds")
    if isinstance(toks, str):
        toks = json.loads(toks)
    return toks[0] if toks else None


def final_price(m):
    op = m.get("outcomePrices")
    if isinstance(op, str):
        op = json.loads(op)
    try:
        return float(op[0])  # YES price
    except Exception:
        return None


def price_at(hist, target_ts, tol=900):
    """Closest price point within tol seconds of target_ts, else None."""
    best, bestd = None, tol + 1
    for p in hist:
        d = abs(p["t"] - target_ts)
        if d < bestd:
            best, bestd = p, d
    return best["p"] if best else None


def pnl(side, entry, exitp):
    """P&L per $1 staked buying `side` at `entry`, exiting at `exitp` (both YES-prices)."""
    if entry is None or exitp is None or entry <= 0 or entry >= 1:
        return None
    if side.upper() == "YES":
        return (exitp - entry) / entry
    else:  # buying NO at (1-entry), pays out (1-exitp)
        no_entry = 1 - entry
        return ((1 - exitp) - no_entry) / no_entry if no_entry > 0 else None


def main() -> int:
    ap = argparse.ArgumentParser(description="Polymarket news-reaction backtester")
    ap.add_argument("--events", help="JSON file of events (overrides built-in seed)")
    ap.add_argument("--threshold", type=float, default=0.05,
                    help="pre-move toward resolution above which the feed is 'too slow' (default 0.05 = 5c)")
    ap.add_argument("--min-edge", type=float, default=0.03,
                    help="min would-be gain buying AT the headline to call it capturable (default 0.03 = 3%)")
    args = ap.parse_args()

    events = SEED_EVENTS
    if args.events:
        events = json.loads(open(args.events).read())

    print(f"News-reaction backtest — {len(events)} event(s)")
    print("(does buying at the HEADLINE still capture edge, or did the market move FIRST?)\n")

    already, capturable, noedge, n = 0, 0, 0, 0
    for ev in events:
        m = resolve_market(ev["slug"])
        if not m:
            print(f"✗ {ev['headline'][:50]!r}: market '{ev['slug']}' not found"); continue
        tok = yes_token(m)
        ts = int(dt.datetime.fromisoformat(ev["ts_utc"].replace("Z", "+00:00")).timestamp())
        try:
            ph = _get(CLOB_HIST, {"market": tok, "startTs": ts - 3600, "endTs": ts + 3600, "fidelity": 5})
        except Exception as e:
            print(f"✗ {ev['headline'][:50]!r}: price-history error {e}"); continue
        hist = ph.get("history", []) if isinstance(ph, dict) else ph
        if not hist:
            print(f"✗ {ev['headline'][:50]!r}: no price history"); continue

        side = ev["side"]
        fin = final_price(m)
        exitp = fin if (fin in (0.0, 1.0)) else hist[-1]["p"]   # resolution if settled, else last
        p_pre = price_at(hist, ts - 1800)   # 30m before
        p_head = price_at(hist, ts)         # at headline
        p_post = price_at(hist, ts + 900)   # 15m after

        gain_pre = pnl(side, p_pre, exitp)
        gain_head = pnl(side, p_head, exitp)
        # how much did it already move toward resolution before the headline?
        premove = None
        if p_pre is not None and p_head is not None:
            premove = (p_head - p_pre) if side.upper() == "YES" else (p_pre - p_head)

        n += 1
        # Verdict keys off the gain you'd actually get BUYING AT THE HEADLINE.
        if gain_head is not None and gain_head >= args.min_edge:
            verdict = "CAPTURABLE at headline"; capturable += 1
        elif premove is not None and premove >= args.threshold:
            verdict = "ALREADY PRICED — market moved before the feed posted"; already += 1
        else:
            verdict = "NO EDGE at headline — priced in before the window"; noedge += 1

        print(f"● {ev['headline'][:60]!r}  [{side}]")
        print(f"    market: {m.get('question')[:56]!r}  (closed={m.get('closed')})")
        def fmt(x): return f"{x:.3f}" if x is not None else "  —  "
        def pct(x): return f"{x*100:+.1f}%" if x is not None else "  — "
        print(f"    price  30m-before={fmt(p_pre)}  @headline={fmt(p_head)}  +15m={fmt(p_post)}  final={fmt(exitp)}")
        print(f"    would-be gain  buying 30m-EARLY={pct(gain_pre)}   buying @HEADLINE={pct(gain_head)}")
        print(f"    pre-headline move toward resolution: {fmt(premove)}   →  {verdict}\n")

    print("─" * 60)
    print(f"summary: {n} measured | CAPTURABLE at headline: {capturable} | "
          f"already-priced (feed too slow): {already} | no-edge (priced in earlier): {noedge}")
    if n and capturable == 0:
        print("read: in every measured case the edge was GONE by the time the feed posted — buying at the\n"
              "      headline captured ~0%. The breaking-feed is too slow to trade; the directional edge\n"
              "      lived BEFORE the headline (pre-event conviction) or needs a source faster than the market.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
