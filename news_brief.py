#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily directional/news RECOMMENDATION brief (paper/watchlist — recommends, does NOT trade). Surfaces markets that are MOVING right now (largest recent price change with room to run) as directional candidates to watch/paper-test. NO wallet, NO orders.
# @jarvis-why: news_logger proved the @Polymarket breaking FEED lags the market — reacting to it is too late. The actionable version of the directional lane is watching live MOVERS yourself. This ranks current movers honestly, with the lag caveat front and center.
# @jarvis-warning: PAPER / WATCHLIST. This is momentum surfacing, NOT a verified edge — a market already moving may be done moving, and you'd be chasing. Public data only, no orders. Directional trades carry real loss risk; treat as exercise candidates to track, not signals to act on.
# @jarvis-verify: python3 ~/code/polymarket-bot/news_brief.py && cat ~/code/polymarket-bot/news_brief.txt
"""Daily directional-mover recommendation brief. Writes news_brief.txt."""

from __future__ import annotations

import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
GAMMA = "https://gamma-api.polymarket.com/markets"
BOT_DIR = Path.home() / "code" / "polymarket-bot"
OUT = BOT_DIR / "news_brief.txt"

MIN_VOL24 = 5000.0      # ignore illiquid movers
MIN_MOVE_1H = 0.03      # at least a 3c move in the last hour to be "moving"
ROOM = (0.06, 0.94)     # price must have room to run (not already ~resolved)
TOP = 10


def get(url, params=None, t=30):
    if params:
        url += "?" + urllib.parse.urlencode(params)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def fnum(m, k):
    try:
        return float(m.get(k) or 0)
    except Exception:
        return 0.0


def yes_price(m):
    op = m.get("outcomePrices")
    if isinstance(op, str):
        try: op = json.loads(op)
        except Exception: op = None
    try:
        return float(op[0])
    except Exception:
        return None


def main() -> int:
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"Polymarket directional/news scan — {stamp}", "",
             "PAPER / WATCHLIST ONLY — no wallet, no orders. These are MOVERS to watch, not signals to act on.",
             "(Reminder: the breaking-news FEED lags the market — by the time news posts, the move is usually done.",
             " So this watches live price moves directly. It is momentum surfacing, NOT a verified edge.)", ""]
    try:
        # pull active markets ordered by 24h volume (liquid first), scan several pages
        movers = []
        for off in range(0, 600, 100):
            b = get(GAMMA, {"active": "true", "closed": "false", "order": "volume24hr",
                            "ascending": "false", "limit": "100", "offset": str(off)})
            if not b:
                break
            movers += b
            if len(b) < 100:
                break
        cands = []
        for m in movers:
            v = fnum(m, "volume24hr"); mv1 = fnum(m, "oneHourPriceChange"); p = yes_price(m)
            if v < MIN_VOL24 or abs(mv1) < MIN_MOVE_1H or p is None or not (ROOM[0] <= p <= ROOM[1]):
                continue
            cands.append({"q": str(m.get("question", ""))[:50], "p": p, "mv1": mv1,
                          "mvd": fnum(m, "oneDayPriceChange"), "v": v, "slug": m.get("slug", "")})
        cands.sort(key=lambda c: abs(c["mv1"]), reverse=True)

        lines.append(f"Scanned {len(movers)} liquid active markets; {len(cands)} are moving "
                     f">={MIN_MOVE_1H*100:.0f}c in the last hour with room to run.")
        lines.append("")
        if not cands:
            lines.append("No notable directional movers right now.")
        else:
            lines.append(f"TOP MOVERS TO WATCH (paper):")
            for c in cands[:TOP]:
                arrow = "↑" if c["mv1"] > 0 else "↓"
                lines.append(f"  {arrow} {c['mv1']*100:+5.1f}c/1h  ({c['mvd']*100:+5.1f}c/24h)  "
                             f"now {c['p']*100:4.1f}%  vol ${c['v']:,.0f}  {c['q']!r}")
        lines.append("")
        lines.append("Next: to test the lane, paper-log entries (news_logger.py) and check if buying NOW beats resolution.")
    except Exception as e:
        lines += ["", f"Status: ERROR — {e}"]

    text = "\n".join(lines).rstrip() + "\n"
    OUT.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
