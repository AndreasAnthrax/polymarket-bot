#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Intake for the MARKET OBSERVER agent (OpenClaw `market-observer`, skill
#   market-observer-readonly). It has written a 28-quote yfinance snapshot every weekday since
#   2026-05-31, plus Market Wall briefs and geo-impact reports. None of it reached the bot. This ingests
#   the snapshots into market_observer_ledger.jsonl, labels each day's macro regime, and grades
#   NO-carry outcomes by the regime on the day they were logged. The bot's own world_intel ledger only
#   starts 2026-08-08, so this backfills 10 weeks of macro context for the same window.
# @jarvis-why: Andy 2026-10-16: "are u collecting data from market observer agent". Answer was no.
# @jarvis-warning: READ-ONLY on the observer's files. Writes only here. The regime split is DESCRIPTIVE
#   (no trials verdict, no gating). Small n per regime; treat it as a hypothesis generator.
# @jarvis-verify: python3 ~/code/polymarket-bot/observer_intake.py && cat ~/code/polymarket-bot/market_observer_brief.txt

from __future__ import annotations

import bisect
import collections
import datetime as dt
import glob
import json
import math
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
SKILL = Path.home() / ".openclaw" / "skills" / "market-observer-readonly"
SNAPS = SKILL / "data" / "cache"
REPORTS = SKILL / "reports"
OBS_FORECASTS = SKILL / "data" / "processed" / "market_forecasts.jsonl"
LEDGER = BOT / "market_observer_ledger.jsonl"
BRIEF = BOT / "market_observer_brief.txt"
SNAPSHOT_OUT = BOT / "market_observer_snapshot.json"
NO_CARRY = BOT / "no_carry_ledger.jsonl"

KEEP = {"^GSPC": "spx", "^VIX": "vix", "^TNX": "us10y", "GC=F": "gold", "CL=F": "wti",
        "DX-Y.NYB": "dxy", "HYG": "hyg", "BTC-USD": "btc"}


def regime(q: dict) -> str:
    """risk_off: equities down ≥1%, VIX up ≥8%, or credit (HYG) down ≥0.5%. risk_on: SPX up ≥0.75% with
    VIX falling. Otherwise neutral. Thresholds are round numbers chosen before looking at outcomes."""
    spx = (q.get("spx") or {}).get("pct")
    vix = (q.get("vix") or {}).get("pct")
    hyg = (q.get("hyg") or {}).get("pct")
    if (spx is not None and spx <= -1.0) or (vix is not None and vix >= 8.0) or (hyg is not None and hyg <= -0.5):
        return "risk_off"
    if spx is not None and spx >= 0.75 and (vix is None or vix < 0):
        return "risk_on"
    return "neutral"


def ingest() -> list[dict]:
    have = {}
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            if line.strip():
                r = json.loads(line)
                have[r["generated_at"]] = r
    new = 0
    for f in sorted(glob.glob(str(SNAPS / "snapshot_*.json"))):
        try:
            s = json.loads(Path(f).read_text())
        except Exception:
            continue
        g = s.get("generated_at")
        if not g or g in have:
            continue
        q = {}
        for sym, key in KEEP.items():
            x = (s.get("quotes") or {}).get(sym)
            if x and x.get("last") is not None:
                q[key] = {"last": x["last"], "pct": x.get("pct_change"), "asof": x.get("asof")}
        when = dt.datetime.strptime(g, "%Y%m%dT%H%M%SZ").replace(tzinfo=dt.timezone.utc)
        have[g] = {"generated_at": g, "date": when.strftime("%Y-%m-%d"), "source": "market-observer",
                   "file": Path(f).name, "quotes": q, "regime": regime(q), "errors": len(s.get("errors") or [])}
        new += 1
    rows = sorted(have.values(), key=lambda r: r["generated_at"])
    if new:
        LEDGER.write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in rows))
    return rows


def daily_regime(rows: list[dict]) -> tuple[list[str], list[str]]:
    by_day = {}
    for r in rows:                                    # last snapshot of the day wins
        by_day[r["date"]] = r["regime"]
    days = sorted(by_day)
    return days, [by_day[d] for d in days]


def wilson_lower(p: float, n: int, z: float = 1.6449) -> float:
    if not n:
        return 0.0
    d = 1 + z * z / n
    return (p + z * z / (2 * n) - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


def no_carry_by_regime(days: list[str], regimes: list[str]) -> dict:
    """Each resolved NO-carry row gets the regime of the latest observer day ≤ its snapshot_date."""
    out = collections.defaultdict(lambda: {"n": 0, "wins": 0, "paid": 0.0, "ret": 0.0})
    seen = set()
    if not NO_CARRY.exists() or not days:
        return {}
    for line in NO_CARRY.read_text().splitlines():
        if not line.strip():
            continue
        r = json.loads(line)
        if r.get("status") != "resolved" or r["slug"] in seen:
            continue
        seen.add(r["slug"])
        i = bisect.bisect_right(days, r["snapshot_date"]) - 1
        if i < 0:
            continue
        b = out[regimes[i]]
        b["n"] += 1
        b["wins"] += r.get("outcome") == "no"
        b["paid"] += r["entry"]
        b["ret"] += r.get("realized_return") or 0.0
    return dict(out)


def main() -> int:
    rows = ingest()
    if not rows:
        BRIEF.write_text("QUIET 🛰️ market observer intake — no snapshots found\n")
        return 0
    days, regimes = daily_regime(rows)
    last = rows[-1]
    q = last["quotes"]
    fmt = lambda k: (f"{q[k]['pct']:+.2f}%" if q.get(k) and q[k].get("pct") is not None else "n/a")
    walls = sorted(glob.glob(str(REPORTS / "market_wall_*.md")))
    geo = glob.glob(str(REPORTS / "geo_impact_*.md"))
    obs_fc = [json.loads(l) for l in OBS_FORECASTS.read_text().splitlines() if l.strip()] if OBS_FORECASTS.exists() else []
    split = no_carry_by_regime(days, regimes)
    mix = collections.Counter(regimes)
    lines = [f"🛰️ MARKET OBSERVER intake — {last['date']} · {len(rows)} snapshots {rows[0]['date']}→{last['date']}",
             f"today: {last['regime'].upper()} · SPX {fmt('spx')} · VIX {fmt('vix')} · HYG {fmt('hyg')} · gold {fmt('gold')} · WTI {fmt('wti')} · 10Y {q.get('us10y', {}).get('last', 'n/a')}",
             f"regime days: " + ", ".join(f"{k} {v}" for k, v in mix.most_common()),
             f"also on disk: {len(walls)} Market Wall briefs, {len(geo)} geo-impact reports, {len(obs_fc)} observer forecasts"
             + (" (stalled since " + obs_fc[-1]["ts"][:10] + ")" if obs_fc else ""),
             "NO-carry outcomes by regime on the day logged (descriptive, not a verdict):"]
    for k in ("risk_off", "neutral", "risk_on"):
        b = split.get(k)
        if not b or not b["n"]:
            continue
        wr = b["wins"] / b["n"]
        lines.append(f"  {k:8} n={b['n']:<4} win {wr:.1%}  W95↓ {wilson_lower(wr, b['n']):.1%}  paid {b['paid'] / b['n']:.1%}  ret/leg {b['ret'] / b['n']:+.2%}")
    lines.append(f"[MARKET_OBSERVER] snapshots={len(rows)} regime={last['regime']} "
                 + " ".join(f"{k}={v['n']}" for k, v in sorted(split.items())))
    BRIEF.write_text("\n".join(lines) + "\n")
    SNAPSHOT_OUT.write_text(json.dumps({"date": last["date"], "regime": last["regime"], "quotes": q,
                                        "snapshots": len(rows), "no_carry_by_regime": split}, indent=2) + "\n")
    print(BRIEF.read_text(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
