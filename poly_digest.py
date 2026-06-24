#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Compose ONE friendly, emoji'd daily digest of all Polymarket scans (arb, paper sim, LP
#   rewards, latency, movers, toxicity, climate, forecasts, tripwires) from the local brief files each lane
#   writes, and save it to poly_digest.txt for the wrapper to post to #poly-summary. Human-readable TL;DR so
#   you don't have to read the whole firehose.
# @jarvis-why: Andy asked for a single roundup channel after all scans — the per-lane messages are a lot to
#   parse. Each parser is defensive: missing/stale file → a clearly-labeled line, never a crash.
# @jarvis-warning: READ-ONLY summary of paper scans. No trades. "Stale" = the lane's file wasn't updated today
#   (its scan may have failed). Numbers are lifted verbatim from the briefs; this adds no new analysis.
# @jarvis-verify: python3 ~/code/polymarket-bot/poly_digest.py && cat ~/code/polymarket-bot/poly_digest.txt

from __future__ import annotations

import datetime as dt
import glob
import json
import os
import re
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
OUT = BOT / "poly_digest.txt"
TODAY = dt.date.today()


def fresh(fname) -> bool:
    p = BOT / fname
    if not p.exists():
        return False
    return dt.date.fromtimestamp(p.stat().st_mtime) == TODAY


def read(fname) -> str:
    p = BOT / fname
    return p.read_text() if p.exists() else ""


def grab(text, pat, default="?"):
    m = re.search(pat, text)
    return m.group(1).strip() if m else default


def line_arb():
    if not fresh("scan_summary.txt"):
        return "🔍 **Arb scan:** ⏳ stale / didn't run today"
    t = read("scan_summary.txt")
    mk = grab(t, r"Markets scanned:\s*([\d,]+)")
    opps = grab(t, r"Opportunities found:\s*(\d+)")
    tag = "✅ none (expected — structural)" if opps == "0" else f"⚠️ **{opps}**"
    return f"🔍 **Arb scan:** {mk} markets → {tag}"


def line_sim():
    if not fresh("paper_sim_summary.txt"):
        return "💰 **Paper book:** ⏳ stale"
    t = read("paper_sim_summary.txt")
    bank = grab(t, r"Current bankroll:\s*\$([\d,.]+)")
    pnl = grab(t, r"Cumulative P&L:\s*(\$[+\-\d,.]+\s*\([+\-\d.]+%\))")
    trades = grab(t, r"Trades (?:booked|settled):\s*(\d+ \(wins \d+, losses \d+\))")
    return f"💰 **Paper book:** **${bank}** — P&L {pnl}, {trades}"


def line_lp():
    if not fresh("lp_brief.txt"):
        return "🎁 **LP rewards:** ⏳ stale"
    t = read("lp_brief.txt")
    gate = grab(t, r"(Gate: .+)")
    names = re.findall(r"•\s*'([^']+)'", t)
    if "RECOMMENDED" in t and names:
        picks = "; ".join(n[:42] for n in names[:3])
        return f"🎁 **LP rewards:** ✅ **{len(names)} recommended** → _{picks}_  ({gate})"
    return f"🎁 **LP rewards:** none cleared both gates  ({gate})"


def line_latency():
    if not fresh("latency_brief.txt"):
        return "⚡ **Latency arb:** ⏳ stale"
    t = read("latency_brief.txt")
    if "NO capturable edge" in t:
        return "⚡ **Latency arb:** ✅ no edge (PM doesn't follow Binance past the spread)"
    return "⚡ **Latency arb:** ⚠️ possible follow detected — check the brief"


def line_movers():
    if not fresh("news_brief.txt"):
        return "📈 **Movers:** ⏳ stale"
    t = read("news_brief.txt")
    n = grab(t, r"(\d+) are moving")
    # first mover row (line starting with an arrow)
    m = re.search(r"^\s*([↑↓].+?vol .+)$", t, re.M)
    top = ""
    if m:
        row = re.sub(r"\s+", " ", m.group(1)).strip()
        top = " — top: " + row[:70]
    return f"📈 **Movers:** {n} moving ≥3c/hr _(watchlist, not signals)_{top}"


def line_toxicity():
    if not fresh("toxicity_brief.txt"):
        return "☣️ **Toxicity:** ⏳ stale"
    t = read("toxicity_brief.txt")
    tox = grab(t, r"TOXICITY \(adverse-fill fraction @ \+3 trades\):\s*(\d+%)")
    mkt = grab(t, r"markout\) — '([^']+)'", "")
    return f"☣️ **Toxicity:** **{tox}** adverse fills _{('('+mkt[:34]+')') if mkt else ''}_ → feeds the MM sims"


def line_climate():
    files = sorted(glob.glob(str(BOT / "wiki/market-signals/climate-*.md")))
    if not files:
        return None
    p = Path(files[-1])
    if dt.date.fromtimestamp(p.stat().st_mtime) != TODAY:
        return None
    t = p.read_text()
    mu = grab(t, r"mu_adj=([\d.]+)")
    warn = len(re.findall(r"warning", t, re.I))
    return f"🌡️ **Climate signal:** mu_adj={mu}" + (f", {warn} warning(s) (false-matches discarded)" if warn else "")


def line_forecasts():
    p = BOT / "brier_ledger.jsonl"
    if not p.exists():
        return None
    rows = [json.loads(l) for l in p.read_text().splitlines() if l.strip()]
    today = [r for r in rows if r.get("forecasted_at", "").startswith(str(TODAY))]
    if not today:
        return "🔮 **Forecasts:** none logged today"
    # biggest market-vs-OBSERVER disagreement
    gaps = sorted(today, key=lambda r: abs((r.get("market_prob") or 0) - (r.get("forecast_prob") or 0)), reverse=True)
    g = gaps[0]
    gq = (g.get("question") or g.get("slug") or "")[:38]
    gap = abs((g.get("market_prob") or 0) - (g.get("forecast_prob") or 0))
    return (f"🔮 **Forecasts:** {len(today)} logged — biggest gap _{gq}_ "
            f"(mkt {int((g.get('market_prob') or 0)*100)}% vs OBS {int((g.get('forecast_prob') or 0)*100)}%, Δ{int(gap*100)}pt)")


def line_tripwire():
    t = read("crypto_taker_tripwire.txt")
    if not t:
        return "🚨 **Tripwires:** —"
    if t.lstrip().startswith("QUIET"):
        return "🚨 **BTC-taker tripwire:** 🟢 quiet (no edge)"
    return "🚨 **BTC-taker tripwire:** ⚠️ **ALERT** — possible edge, investigate"


def line_smartmoney():
    if not fresh("smart_money_brief.txt"):
        return "🧠 **Copy-trade:** ⏳ stale"
    t = read("smart_money_brief.txt")
    res = grab(t, r"\[RESULT\]\s*(\w+)")
    mk = grab(t, r"markout=([+\-\d.]+%)", "")
    win = grab(t, r"win=([\d.]+%)", "")
    if res == "EDGE":
        return f"🧠 **Copy-trade:** ⚠️ **EDGE** — markout {mk}, win {win} → investigate"
    if res in ("NO_TRADERS", "NO_DATA"):
        return "🧠 **Copy-trade:** 🟢 no qualified traders / no settled copies yet"
    return f"🧠 **Copy-trade:** 🟢 no edge (markout {mk}, win {win} — favorite-betting trap)"


def line_divergence():
    if not fresh("forecast_divergence.txt"):
        return None
    t = read("forecast_divergence.txt")
    if "QUIET" in t:
        return "🔭 **Forecast divergence:** 🟢 quiet (no qualified gaps)"
    n = grab(t, r"\((\d+) flagged\)", "?")
    return f"🔭 **Forecast divergence:** ⚠️ **{n}** live gap(s) from not-disproven sources — see brief"


def line_xvenue():
    if not fresh("xvenue_brief.txt"):
        return None
    t = read("xvenue_brief.txt")
    if "QUIET" in t:
        return "🔀 **Cross-venue (Kalshi):** 🟢 quiet (no enabled pairs / none diverge)"
    n = grab(t, r"\((\d+) divergence", "?")
    return f"🔀 **Cross-venue (Kalshi):** ⚠️ **{n}** divergence(s) — verify resolution, see brief"


def line_weather():
    if not fresh("weather_brief.txt"):
        return None
    t = read("weather_brief.txt")
    modeled = grab(t, r"\((\d+) temp markets modeled\)", "?")
    if "QUIET" in t:
        return f"🌡️ **Weather edge:** {modeled} modeled, 🟢 no gap (logged for Brier grading)"
    return f"🌡️ **Weather edge:** {modeled} modeled — model-vs-market gaps logged (Brier-graded)"


def line_scoreboard():
    if not fresh("scoreboard.txt"):
        return None  # only surface when today's scorecard exists
    t = read("scoreboard.txt")
    bottom = grab(t, r"\*\*Bottom line:\*\*\s*(.+)")
    brier = grab(t, r"crowd Brier \*\*([\d.]+)\*\*", "")
    return f"🏆 **Scoreboard:** {bottom}" + (f"  _(crowd Brier {brier})_" if brier else "")


def line_winquality():
    # Advisory honesty check: is today's candidate signal a real edge or good-looking statistics?
    if not fresh("win_quality_brief.txt"):
        return "🛡️ **Win-quality:** ⏳ stale"
    t = read("win_quality_brief.txt")
    grade = grab(t, r"\[GRADE\]\s*(\w+)")
    why = grab(t, r"\[WHY\]\s*(.+)", "")
    icon = {"EDGE": "🟢", "WEAK_EDGE": "🟡", "FALSE_POSITIVE": "🔴", "NO_EDGE": "🟢", "NO_DATA": "⚪"}.get(grade, "•")
    tail = f" — _{why[:80]}_" if (why and grade not in ("EDGE",)) else ""
    return f"🛡️ **Win-quality:** {icon} **{grade}**{tail}"


def line_lessons():
    p = BOT / "lessons.md"
    if not p.exists():
        return None
    t = p.read_text()
    n = grab(t, r"(\d+) lessons", "?")
    loss = grab(t, r"Total paper losses logged: (\$[\-\d,.]+)", "")
    return f"📓 **Lessons:** {n} logged" + (f", {loss} tuition paid — see lessons.md" if loss else "")


def main() -> int:
    lines = [f"📊 **Polymarket Daily Digest — {TODAY}**",
             "_One-glance TL;DR of today's scans. Paper only — no live trades._", ""]
    for fn in (line_scoreboard, line_arb, line_sim, line_lp, line_latency, line_movers,
               line_toxicity, line_climate, line_forecasts, line_divergence, line_weather,
               line_xvenue, line_tripwire, line_smartmoney, line_winquality, line_lessons):
        try:
            l = fn()
        except Exception as e:  # never crash the digest on one bad parser
            l = f"• _(parser error: {e})_"
        if l:
            lines.append(l)

    # bottom line
    lp_hot = fresh("lp_brief.txt") and "RECOMMENDED" in read("lp_brief.txt")
    tw_alert = read("crypto_taker_tripwire.txt").lstrip().startswith("ALERT") or "⚠️" in read("crypto_taker_tripwire.txt")[:30]
    sm_alert = fresh("smart_money_brief.txt") and "[RESULT] EDGE" in read("smart_money_brief.txt")
    wq_grade = grab(read("win_quality_brief.txt"), r"\[GRADE\]\s*(\w+)", "") if fresh("win_quality_brief.txt") else ""
    stale = [n for n in ("scan_summary.txt", "lp_brief.txt", "latency_brief.txt", "news_brief.txt",
                         "toxicity_brief.txt") if not fresh(n)]
    bits = []
    if tw_alert:
        bits.append("🚨 a tripwire fired — look")
    if sm_alert and wq_grade == "FALSE_POSITIVE":
        bits.append("🧠 copy-trade flashes EDGE but win-quality gate says 🔴 FALSE_POSITIVE — ignore (bad stats)")
    elif sm_alert:
        bits.append("🧠 copy-trade lane shows EDGE — look")
    if lp_hot:
        bits.append("🎁 an LP candidate is worth a paper-test")
    if stale:
        bits.append(f"⏳ {len(stale)} lane(s) didn't run")
    if not bits:
        bits.append("🟢 desk healthy, nothing actionable — all lanes no-edge")
    lines += ["", "**Bottom line:** " + "; ".join(bits) + "."]

    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
