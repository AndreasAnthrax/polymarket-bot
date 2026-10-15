#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily PolyLLM "desk analyst" note, v2 THEMED: desk briefs (patterns_brief,
#   strategy_v2_brief, no_carry_edge, scan_summary) PLUS the world intel the reflexes collect —
#   last-24h power/CB/macro headlines, guardian prices with Δ1d, CB doc TLDRs — synthesized into
#   fixed sections (## OIL & ENERGY / ## EMPLOYMENT & US DATA / ## GEOPOLITICS /
#   ## CENTRAL BANKS / ## DESK), each with bullets + an optional "Watch:" line, ending with the
#   TLDR: line the digest greps. Written to analyst_note.txt; PolyDesk renders the sections as
#   themed cards.
# @jarvis-why: Andy: "summaries from the intel — oil prices, employment, possible predictions,
#   energy." The reflexes harvest the raw material hourly; this turns it into one readable page.
#   "Predictions" are framed as market-implied odds (the guardians ARE the market's forecast) +
#   what-would-move-them — never trading advice; trials.py owns all verdicts.
# @jarvis-warning: NEVER a decision-maker — advisory text only. Hard timeout, non-fatal (digest
#   and PolyDesk render fine when this file is stale/absent). Runs inside poly_digest.sh at
#   13:20, after cb_intel 12:45, so every input is fresh.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/analyst_note.py && cat ~/code/polymarket-bot/analyst_note.txt

from __future__ import annotations

import datetime as dt
import json
import re
import sys
import urllib.request
from pathlib import Path

BOT_DIR = Path.home() / "code" / "polymarket-bot"
REFLEX = Path.home() / ".openclaw" / "reflexes" / "macro" / "pilot"
OUT = BOT_DIR / "analyst_note.txt"
POLYLLM = "http://127.0.0.1:8765/chat"

BRIEFS = ["patterns_brief.txt", "strategy_v2_brief.txt", "no_carry_edge.txt", "scan_summary.txt"]

# theme -> watch-name prefixes (artifact headlines + guardians grouped per section)
THEMES = [
    ("OIL & ENERGY", ["pw_opec", "pw_uae", "pw_oil"]),
    ("EMPLOYMENT & US DATA", ["macro_jobs", "macro_cpi", "macro_bea", "macro_treasury"]),
    ("GEOPOLITICS", ["pw_iran", "pw_russia", "pw_china", "pw_mexico"]),
    ("CENTRAL BANKS", ["cb_fed", "cb_boe", "cb_boj", "macro_ecb"]),
]

GUARDIAN_LABELS = {
    "cb_fed_july_nochange": "Fed July no-change (retired 2026-08-16 — market closed)",
    "cb_fed_hike_2026_mkt": "Fed rate hike in 2026",
    "cb_fed_sept_nochange": "Fed September no-change",
    "pw_iran_invade_mkt": "US invades Iran <2027", "pw_russia_peace_mkt": "Russia-Ukraine peace <2027",
    "pw_china_taiwan_mkt": "China-Taiwan clash <2027", "pw_oil_wti_mkt": "WTI hits $90 this month",
}

# 2026-10-13: only guardians that guardian_roll.py last saw on a LIVE market reach the prompt,
# labelled by the market's own question. On 10-12 this fed a settled, pinned-1.00 "Fed rate hike in
# 2026" market as live odds and the note said "Fed hike seen as certain" (real Oct odds: 18.5%).
sys.path.insert(0, str(BOT_DIR))
try:
    from guardian_roll import live_guardian_rows
    LIVE = live_guardian_rows(REFLEX)
except Exception:
    LIVE = None

PROMPT = """You are the desk analyst for a PAPER-ONLY Polymarket research bot. House rules you must
respect: a high win COUNT is not edge; an edge exists only when a trials-gated Wilson bound clears
the price; lane verdicts come from those gates, not from you. NEVER give trading advice or position
suggestions. "Outlook" means: state the market-implied odds (given below — they ARE the market's
forecast), and say what upcoming event or data would move them. Be skeptical and concrete.
RELEASES: data under "ALREADY RELEASED" has printed — report the printed number, what the market
had expected, and how the Fed markets reacted; NEVER call it upcoming. Only name a dated event in a
"Watch:" line if it appears under "SCHEDULED NEXT", and use that date.

Write the daily analyst note with EXACTLY these section headers, in this order:
## OIL & ENERGY
## EMPLOYMENT & US DATA
## GEOPOLITICS
## CENTRAL BANKS
## DESK

Rules per section: 1-3 short factual bullets from the inputs (start each with "- "); if the theme
had no news, write a single bullet "- quiet — no fresh signals."; optionally end the section with
one line starting exactly "Watch: " naming the next event/data/level that matters. The DESK section
covers the bot's own lanes (supply, gates, edge countdown) from the desk briefs.
After all sections, end with one line starting exactly "TLDR: " — max 130 characters, plain language.

=== WORLD INTEL (last 24h headlines by theme, market-implied odds, document analyses) ===
{intel}

=== DESK BRIEFS ===
{briefs}"""


def read_brief(name: str) -> str:
    p = BOT_DIR / name
    if not p.exists():
        return f"--- {name}: MISSING ---"
    age_h = (dt.datetime.now().timestamp() - p.stat().st_mtime) / 3600
    body = p.read_text()[:1200]
    return f"--- {name} (age {age_h:.0f}h) ---\n{body}"


# ------------------------------------------------------------------ world intel gathering

def recent_titles_by_theme(hours: int = 24) -> dict[str, list[str]]:
    """Last-N-hours artifact headline titles, grouped by theme prefix."""
    out: dict[str, list[str]] = {theme: [] for theme, _ in THEMES}
    art_dir = REFLEX / "artifacts"
    cutoff = dt.datetime.now() - dt.timedelta(hours=hours)
    for p in sorted(art_dir.glob("*.md"), reverse=True) if art_dir.exists() else []:
        m = re.search(r"_(\d{8}_\d{6})\.md$", p.name)
        if m:
            try:
                if dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S") < cutoff:
                    continue
            except ValueError:
                pass
        theme = next((t for t, prefixes in THEMES
                      if any(p.name.startswith(pref) for pref in prefixes)), None)
        if not theme or len(out[theme]) >= 12:
            continue
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        tm = re.search(r"- \*\*title:\*\* ([^\n]+)", text)
        if tm:
            out[theme].append(tm.group(1).strip()[:160])
    return out


def guardian_lines() -> list[str]:
    """Live guardian prices with Δ1d vs yesterday's cb_events_daily.jsonl row."""
    prev: dict[str, float] = {}
    rollup = BOT_DIR / "cb_events_daily.jsonl"
    if rollup.exists():
        rows = [json.loads(l) for l in rollup.read_text().splitlines() if l.strip()]
        today = dt.date.today().isoformat()
        for row in reversed(rows):
            if row.get("date", "") < today:
                prev = row.get("guardians", {}) or {}
                break
    lines = []
    snap_dir = REFLEX / "snapshots"
    for p in sorted(snap_dir.glob("*.json")) if snap_dir.exists() else []:
        try:
            snap = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        name = snap.get("name", "")
        if not ("nochange" in name or name.endswith("_mkt")):
            continue
        if LIVE is not None and name not in LIVE:
            continue
        try:
            price = float(snap.get("value"))
        except (TypeError, ValueError):
            continue
        rolled = ((LIVE or {}).get(name) or {}).get("rolled_at") or ""
        delta = (" (new market today)" if rolled[:10] == dt.date.today().isoformat()
                 else f" (Δ1d {price - prev[name]:+.2f})" if name in prev else "")
        label = (LIVE or {}).get(name, {}).get("question") or GUARDIAN_LABELS.get(name, name)
        lines.append(f"  market-implied: {label} = {price:.0%}{delta}")
    return lines


def doc_tldrs(limit: int = 3) -> list[str]:
    ledger = BOT_DIR / "cb_doc_ledger.jsonl"
    if not ledger.exists():
        return []
    rows = [json.loads(l) for l in ledger.read_text().splitlines() if l.strip()]
    return [f"  doc [{r.get('watch', '?')}]: {r.get('tldr')}"
            for r in rows[-limit:] if r.get("tldr")]


def release_tape() -> list[str]:
    """release_tape.py output: what printed, the Fed-market reaction, and the dated calendar."""
    p = BOT_DIR / "release_tape.txt"
    try:
        if (dt.datetime.now().timestamp() - p.stat().st_mtime) < 6 * 3600:
            return p.read_text().splitlines()[1:]
    except OSError:
        pass
    return []


def gather_intel() -> str:
    titles = recent_titles_by_theme()
    parts = release_tape()
    for theme, _ in THEMES:
        parts.append(f"[{theme}]")
        parts += [f"  headline: {t}" for t in titles[theme]] or ["  (no fresh headlines)"]
    parts.append("[MARKET-IMPLIED ODDS — the market's own forecast]")
    parts += guardian_lines() or ["  (none)"]
    docs = doc_tldrs()
    if docs:
        parts.append("[DOCUMENT ANALYSES (docai)]")
        parts += docs
    return "\n".join(parts)[:6000]


# ------------------------------------------------------------------ main

def main() -> int:
    briefs = "\n\n".join(read_brief(n) for n in BRIEFS)
    prompt = PROMPT.format(intel=gather_intel(), briefs=briefs)
    body = json.dumps({
        "tier": "reasoning", "temperature": 0.3, "max_tokens": 3000,   # reasoning models think in-budget
        "caller": "polymarket-analyst",
        "messages": [{"role": "user", "content": prompt}],
    }).encode()
    try:
        req = urllib.request.Request(POLYLLM, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=150) as r:
            d = json.loads(r.read())
        text = re.sub(r"<think>.*?</think>", "", d.get("content") or "", flags=re.S).strip()
        model = d.get("model_used") or "?"
    except Exception as e:
        print(f"polyllm unavailable ({e}) — leaving analyst_note.txt untouched", file=sys.stderr)
        return 0                      # non-fatal: stale note is handled by the digest's fresh() check
    if not text:
        return 0
    if "TLDR:" not in text:
        # model ran out of budget before the TLDR — synthesize one from the first bullet so the
        # digest line never goes missing
        first = next((l.lstrip("-• ").strip() for l in text.splitlines() if l.strip().startswith(("-", "•"))), "")
        if first:
            text += f"\n\nTLDR: {first[:130]}"
    OUT.write_text(f"ANALYST NOTE — {dt.date.today()} (model: {model})\n\n{text}\n")
    print(f"analyst note written ({model}, {len(text)} chars)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
