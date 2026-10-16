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


def line_strategy_v2():
    # The forward test of the ONLY live signal (OBSERVER divergence). Reads strategy_v2_brief.txt.
    if not fresh("strategy_v2_brief.txt"):
        return "🎯 **Strategy v2 (OBS-div):** ⏳ stale / didn't run today"
    t = read("strategy_v2_brief.txt")
    res = grab(t, r"\[RESULT\]\s*(\w+)")
    n = grab(t, r"\[RESULT\] \w+ n=(\d+)", "0")
    op = grab(t, r"open=(\d+)", "0")
    bank = grab(t, r"bankroll=([\d.]+)", "?")
    counts = grab(t, r"Today: \d+ decision\(s\) — ([^(]+)", "").strip()
    icon = {"EDGE": "🟡", "NO_EDGE": "🔴", "INCONCLUSIVE": "⚪"}.get(res, "•")
    return (f"🎯 **Strategy v2 (OBS-div):** {icon} {res} — book **${bank}**, settled {n}, open {op}"
            + (f" — today {counts}" if counts else ""))


def line_lp():
    if not fresh("lp_brief.txt"):
        return "🎁 **LP rewards:** ⏳ stale"
    t = read("lp_brief.txt")
    if "Status: TIMEOUT" in t:
        return "🎁 **LP rewards:** ⚠️ upstream CLOB/Gamma timeout — fresh fallback brief, no new LP candidates"
    gate = grab(t, r"(Gate: .+)")
    names = re.findall(r"•\s*'([^']+)'", t)
    if "RECOMMENDED" in t and names:
        picks = "; ".join(n[:42] for n in names[:3])
        return f"🎁 **LP rewards:** ✅ **{len(names)} recommended** → _{picks}_  ({gate})"
    return f"🎁 **LP rewards:** none cleared both gates  ({gate})"


def line_latency():
    if not fresh("latency_brief.txt"):
        # lane KILLED 2026-07-04 (never once showed edge; PM never follows Binance past the spread).
        # If the cron is ever re-enabled a fresh brief revives the live line automatically.
        return "⚡ **Latency arb:** 💤 retired 2026-07-04 (no edge ever measured)"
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
    # 2026-10-16: was BOT/wiki/… (never existed) — the climate cron writes into CLAUDE_TO_JARVIS/wiki.
    files = sorted(glob.glob(str(Path.home() / "code/CLAUDE_TO_JARVIS/wiki/market-signals/climate-*.md")))
    if not files:
        return None
    p = Path(files[-1])
    if dt.date.fromtimestamp(p.stat().st_mtime) != TODAY:
        return None
    t = p.read_text()
    mu = grab(t, r"mu_adj[^=\n]*=\s*([\d.]+)")          # "mu_adj (projected …) = 1.0468 °C"
    target = grab(t, r"\*\*Target:\*\*\s*([^\n]+)", "?")
    if "NO MATCHING MARKET" in t:
        return f"🌡️ **Climate signal:** mu_adj={mu}°C for {target} — no live Polymarket bucket to compare (target may be stale)"
    warn = len(re.findall(r"warning", t, re.I))
    return f"🌡️ **Climate signal:** mu_adj={mu}°C ({target})" + (f", {warn} warning(s) (false-matches discarded)" if warn else "")


def line_market_observer():
    """2026-10-16: MARKET OBSERVER agent intake (observer_intake.py) — macro regime + NO-carry by regime."""
    if not fresh("market_observer_brief.txt"):
        return None
    t = read("market_observer_brief.txt")
    reg = grab(t, r"today: (\w+)", "?")
    n = grab(t, r"(\d+) snapshots", "?")
    ro = grab(t, r"risk_off n=(\d+)", "")
    ro_ret = grab(t, r"risk_off .*?ret/leg ([+\-\d.]+%)", "")
    tail = f" · NO-carry logged on risk-off days: n={ro}, ret/leg {ro_ret} (descriptive)" if ro else ""
    return f"🛰️ **Market observer:** {reg} regime · {n} snapshots ingested{tail}"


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
    # weekly cadence since 2026-07-04 (lane NO_EDGE/unstable; Monday tripwire only)
    p = BOT / "smart_money_brief.txt"
    if not p.exists():
        return "🧠 **Copy-trade:** ⏳ no brief"
    age = (TODAY - dt.date.fromtimestamp(p.stat().st_mtime)).days
    if age > 8:
        return "🧠 **Copy-trade:** ⏳ stale (weekly Monday cadence — killed lane, tripwire only)"
    t = read("smart_money_brief.txt")
    res = grab(t, r"\[RESULT\]\s*(\w+)")
    mk = grab(t, r"markout=([+\-\d.]+%)", "")
    win = grab(t, r"win=([\d.]+%)", "")
    wk = " (weekly)" if age >= 1 else ""
    if res == "EDGE":
        return f"🧠 **Copy-trade:** ⚠️ **EDGE** — markout {mk}, win {win} → investigate{wk}"
    if res in ("NO_TRADERS", "NO_DATA"):
        return f"🧠 **Copy-trade:** 🟢 no qualified traders / no settled copies yet{wk}"
    return f"🧠 **Copy-trade:** 🟢 no edge (markout {mk}, win {win} — favorite-betting trap){wk}"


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
    wq = BOT / "win_quality_brief.txt"
    age = (TODAY - dt.date.fromtimestamp(wq.stat().st_mtime)).days if wq.exists() else None
    if age is None or age > 8:   # runs weekly with the Monday copy-trade check
        return "🛡️ **Win-quality:** ⏳ stale (weekly — missed its Monday run)"
    t = read("win_quality_brief.txt")
    grade = grab(t, r"\[GRADE\]\s*(\w+)")
    why = grab(t, r"\[WHY\]\s*(.+)", "")
    icon = {"EDGE": "🟢", "WEAK_EDGE": "🟡", "FALSE_POSITIVE": "🔴", "NO_EDGE": "🟢", "NO_DATA": "⚪"}.get(grade, "•")
    tail = f" — _{why[:80]}_" if (why and grade not in ("EDGE",)) else ""
    if grade == "?":
        grade = grab(t, r"Verdict:\s*(\w+)")
        icon = {"EDGE": "🟢", "WEAK_EDGE": "🟡", "FALSE_POSITIVE": "🔴", "NO_EDGE": "🟢", "NO_DATA": "⚪"}.get(grade, "•")
    return f"🛡️ **Win-quality:** {icon} **{grade}**{tail} _(weekly, {age}d ago)_"


def line_retired():
    # 2026-10-14: retired lanes each printed their own "⏳ stale" / frozen-P&L line every day,
    # which buried real staleness warnings. One line, no false alarms.
    return ("💤 **Retired:** latency arb (07-04, no edge) · arb paper-sim (window ended 06-12, "
            "−11.7% on 2 phantom-era trades) · day-trade lab (10-12, gross-negative)")


def line_releases():
    # release_tape.py (2026-10-14): what printed vs what the market expected, how the Fed markets
    # reacted, and the next dated release — from the guardians' own Polymarket end dates.
    p = BOT / "release_tape.json"
    if not p.exists() or (dt.datetime.now().timestamp() - p.stat().st_mtime) > 6 * 3600:
        return "📅 **Releases:** ⏳ release tape stale"
    d = json.loads(p.read_text())
    bits = []
    for r in d.get("recent", [])[-1:]:
        v = next((x for x in r.get("ladders", []) if x.startswith("VERDICT")), "")
        wrong = re.search(r"WRONG on (\d+ of \d+)", v)
        rx = (r.get("reaction") or [""])[0]
        mv = re.search(r"biggest move ([+\-][\d.]+pt).*\((.+)\)", rx)
        bits.append(f"{r['kind']} printed" + (f" — favourite wrong {wrong.group(1)}" if wrong else "")
                    + (f", Fed hold {mv.group(1)}, {mv.group(2)}" if mv else ""))
    up = d.get("upcoming", [])[:2]
    if up:
        bits.append("next: " + " · ".join(
            f"{r['kind']} {dt.datetime.fromisoformat(r['at']):%a %b %d}" + (f" ({r['odds']})" if r.get("odds") else "")
            for r in up))
    return "📅 **Releases:** " + ("; ".join(bits) if bits else "nothing scheduled in 30d")


def line_nocarry():
    # NO-carry edge watch (2026-07-16): the >=$10k liquidity split's Wilson read + distance to the
    # edge flip. Parses the machine [SPLIT] line no_carry_edge_alert.py writes daily.
    if not fresh("no_carry_edge.txt"):
        return "💰 **NO-carry:** ⏳ stale"
    t = read("no_carry_edge.txt")
    # 2026-08-16: [SPLIT] now leads with EVENT counts, not legs (n= became events=). Legs are
    # not independent trials — 47 legs above the floor are only 25 events, one of which is 22
    # legs of the same World Cup. Parse the event fields; keep legs as secondary context.
    n = grab(t, r"\[SPLIT\] events=(\d+)")
    win = grab(t, r"ev_win=([\d.]+%)")
    wl = grab(t, r"w95lo=([\d.]+%)")
    imp = grab(t, r"implied=([\d.]+%)")
    # "no edge" contains a space, so \S+ truncated it to "no". Anchor on the next key.
    rd = grab(t, r"read=(.+?) eta=")
    eta = grab(t, r"eta=([^|]+)", "")
    legs = grab(t, r"legs=(\d+)", "")
    biggest = grab(t, r"biggest_event=(\d+)legs", "")
    icon = {"edge": "🟢", "noisy+": "🟡"}.get(rd, "⚪")
    tail = " — **EDGE FLIPPED, pilot decision time**" if rd == "edge" else (f" _({eta.strip()})_" if eta else "")
    ctx = f" _[{legs} legs, biggest event {biggest}]_" if legs and biggest else ""
    return (f"💰 **NO-carry (≥$10k):** {icon} {rd} — {win} of {n} events resolved NO, "
            f"W95↓ {wl} vs {imp} paid{ctx}{tail}")


def line_analyst():
    # PolyLLM commentary layer (advisory only — verdicts stay with trials.py). TLDR line only.
    if not fresh("analyst_note.txt"):
        return None                      # silently absent when polyllm didn't run — never a failure
    tldr = grab(read("analyst_note.txt"), r"TLDR:\s*(.+)", "")
    if not tldr:
        return None
    return f"🧠 **Analyst (PolyLLM):** _{tldr.strip()[:160]}_"


def line_cb():
    # CB/powers intel (2026-07-17): cb_intel.sh 12:45 — doc analyst [DOCAI] + patterns [CBPAT].
    if not (fresh("cb_patterns_brief.txt") or fresh("cb_doc_brief.txt")):
        return "🏛️ **CB/powers intel:** ⏳ stale / didn't run today"
    pat, doc = read("cb_patterns_brief.txt"), read("cb_doc_brief.txt")
    ev = grab(pat, r"\[CBPAT\][^\n]*?events=(\d+)")
    gm = grab(pat, r"gmove=(\S+)", "")
    # 2026-08-16: was reporting new= (docs ATTEMPTED) as "analyzed". A doc whose LLM call died
    # counted the same as one that was actually read. Report ok= and surface llm_fail= loudly.
    analyzed = grab(doc, r"\[DOCAI\][^\n]*?\bok=(\d+)", "0")
    llm_fail = grab(doc, r"\[DOCAI\][^\n]*?\bllm_fail=(\d+)", "0")
    stale = grab(pat, r"stale=(\d+)", "0")
    bits = [f"{ev} events",
            f"top guardian move {gm}" if gm not in ("", "none") else "guardians quiet",
            f"**{analyzed} doc(s)** analyzed" if analyzed != "0" else "no new docs"]
    if llm_fail != "0":
        bits.append(f"🚨 **{llm_fail} doc(s) NOT analyzed — LLM failed** (check :8765 shim)")
    if stale != "0":
        bits.append(f"⚠️ {stale} stale guardian(s) — roll check")
    return "🏛️ **CB/powers intel:** " + ", ".join(bits)


def line_daytrade():
    # Day-trading paper lab (2026-08-18): day_trade.sh 16:10 ET weekdays, AFTER the close.
    # The digest runs 14:15, so the newest finished session is always YESTERDAY's from the
    # digest's point of view — say so rather than implying it is live.
    if not fresh("day_trade_brief.txt"):
        return "📈 **Day-trade lab:** ⏳ stale / didn't run"
    t = read("day_trade_brief.txt")
    sess = grab(t, r"\[DAYTRADE\][^\n]*?\bsession=(\S+)", "?")
    # 2026-08-18 fix: this used to grab trades=/pnl= — which are ALL-TIME totals — and print
    # them under a "session {sess}" label, so the digest reported a cumulative number as a
    # daily one. session_trades=/session_pnl= are the per-session figures.
    n = grab(t, r"\[DAYTRADE\][^\n]*?\bsession_trades=(\d+)", "0")
    pnl = grab(t, r"\[DAYTRADE\][^\n]*?\bsession_pnl=(\S+)", "?")
    edge = grab(t, r"\[DAYTRADE\][^\n]*?\bedge=(\d+)", "0")
    gate = grab(t, r"\[DAYTRADE\][^\n]*?\bgate=(\w+)", "?")
    bits = [f"last session {sess}", f"{n} trades", f"${pnl}",
            f"macro gate {'🟢 open' if gate == 'open' else '⚪ closed'}"]
    bits.append(f"🟡 **{edge} book(s) at EDGE**" if edge != "0" else "no edge")
    return "📈 **Day-trade lab:** " + ", ".join(bits)


def line_reflex_health():
    # REFLEX fleet health (2026-08-18): reflex_health.py, run from day_trade.sh. Surfaces the
    # degraded polls the per-cycle pilot runlogs record but nothing ever reported. A QUIET
    # watch is NOT reported as broken — checked 2026-08-18, cb_fed_speeches looked dead and
    # the Fed RSS was healthy, just on recess.
    if not fresh("reflex_health_brief.txt"):
        return None
    t = read("reflex_health_brief.txt")
    deg = grab(t, r"\[REFLEXHEALTH\][^\n]*?\bdegraded=(\d+)", "0")
    rate = grab(t, r"\[REFLEXHEALTH\][^\n]*?\brate=([\d.]+)%", "0")
    quiet = grab(t, r"\[REFLEXHEALTH\][^\n]*?\bquiet=(\d+)", "0")
    if deg == "0" and quiet == "0":
        return None
    # Terse on purpose: the digest has a 1980-char guard that drops the analyst line when
    # exceeded, so every line competes for that budget.
    return f"\U0001FA7A **Reflex health:** {deg} degraded ({rate}%), {quiet} quiet \u22657d"


def line_decision_layer():
    if not fresh("daily_decision_layer.json"):
        return "🧭 **Decision layer:** ⏳ stale / not generated today"
    try:
        data = json.loads(read("daily_decision_layer.json"))
    except Exception:
        return "🧭 **Decision layer:** ⚠️ parse issue — check daily_decision_layer.json"
    candidates = data.get("candidates") or []
    counts = {}
    for row in candidates:
        counts[row.get("read") or "?"] = counts.get(row.get("read") or "?", 0) + 1
    top = candidates[0] if candidates else {}
    parts = []
    for key in ("paper-test", "watch", "stale", "veto", "blocked"):
        if counts.get(key):
            parts.append(f"{counts[key]} {key}")
    top_text = ""
    if top:
        top_text = f" — top: {str(top.get('title') or '')[:48]} ({top.get('read')}, {top.get('score')})"
    return "🧭 **Decision layer:** " + (", ".join(parts) if parts else "no candidates") + top_text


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
    for fn in (line_scoreboard, line_arb, line_strategy_v2, line_nocarry, line_lp,
               line_releases, line_market_observer, line_movers, line_toxicity, line_climate, line_forecasts,
               line_divergence, line_weather, line_xvenue, line_tripwire, line_smartmoney,
               line_winquality, line_cb, line_reflex_health,
               line_decision_layer, line_analyst,
               line_lessons, line_retired):
        try:
            l = fn()
        except Exception as e:  # never crash the digest on one bad parser
            l = f"• _(parser error: {e})_"
        if l:
            lines.append(l)

    # bottom line
    lp_hot = fresh("lp_brief.txt") and "RECOMMENDED" in read("lp_brief.txt")
    lp_timeout = fresh("lp_brief.txt") and "Status: TIMEOUT" in read("lp_brief.txt")
    tw_alert = read("crypto_taker_tripwire.txt").lstrip().startswith("ALERT") or "⚠️" in read("crypto_taker_tripwire.txt")[:30]
    sm_p = BOT / "smart_money_brief.txt"
    sm_recent = sm_p.exists() and (TODAY - dt.date.fromtimestamp(sm_p.stat().st_mtime)).days <= 7
    sm_alert = sm_recent and "[RESULT] EDGE" in read("smart_money_brief.txt")
    wq_grade = grab(read("win_quality_brief.txt"), r"\[GRADE\]\s*(\w+)", "") if fresh("win_quality_brief.txt") else ""
    # latency dropped 2026-07-04: lane retired, its cron is disabled — staleness is expected, not a failure
    stale = [n for n in ("scan_summary.txt", "lp_brief.txt", "news_brief.txt",
                         "toxicity_brief.txt", "strategy_v2_brief.txt") if not fresh(n)]
    nc_edge = fresh("no_carry_edge.txt") and "read=edge" in read("no_carry_edge.txt")
    bits = []
    if nc_edge:
        bits.append("💰 NO-carry flipped to EDGE — pilot decision time (see #poly-tripwires)")
    if tw_alert:
        bits.append("🚨 a tripwire fired — look")
    if sm_alert and wq_grade == "FALSE_POSITIVE":
        bits.append("🧠 copy-trade flashes EDGE but win-quality gate says 🔴 FALSE_POSITIVE — ignore (bad stats)")
    elif sm_alert:
        bits.append("🧠 copy-trade lane shows EDGE — look")
    if lp_hot:
        bits.append("🎁 an LP candidate is worth a paper-test")
    if lp_timeout:
        bits.append("🎁 LP scan hit upstream timeout — no new LP candidates")
    if stale:
        bits.append(f"⏳ {len(stale)} lane(s) didn't run")
    if not bits:
        bits.append("🟢 desk healthy, nothing actionable — all lanes no-edge")
    lines += ["", "**Bottom line:** " + "; ".join(bits) + "."]

    # Discord caps at 2000 and the poster slices at 1990. Shedding only the analyst line was
    # enough until 2026-08-18, when four scanners that had been silently hanging (the IPv6
    # blackhole) came back and pushed the digest to ~2150 chars — which truncated the BOTTOM
    # LINE, i.e. exactly the conclusions. So shed in priority order until it fits, and never
    # touch the header or the bottom line.
    # Match the ASCII label, not the emoji: several of these carry a U+FE0F variation
    # selector and prefix comparison against a literal silently fails to match.
    # Order matters: shed the least decision-relevant lines FIRST and keep the analyst TLDR
    # until last. The original guard sacrificed the analyst line immediately, which was fine
    # when the digest ran ~1400 chars — but once the four IPv6-stalled scanners came back it
    # ran ~2120, so the analyst line was being dropped every single day.
    SHEDDABLE = ("**Retired:", "**Movers:", "**Toxicity:", "**Cross-venue", "**Weather edge:",
                 "**Reflex health:", "**Forecast divergence:", "**Analyst")
    for label in SHEDDABLE:
        if len("\n".join(lines)) <= 1980:
            break
        lines = [l for l in lines if not (isinstance(l, str) and label in l)]

    OUT.write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
