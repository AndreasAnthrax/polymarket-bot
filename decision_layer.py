#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Compose a paper-only daily decision layer from existing Polymarket scan outputs.
#   It does not fetch markets, place orders, or change any lane. It turns the scan firehose into
#   structured candidate reads for PolyDesk and later post-resolution grading.
# @jarvis-warning: READ-ONLY aggregator. Scores are triage labels, not trading advice.
# @jarvis-verify: python3 ~/code/polymarket-bot/decision_layer.py && cat ~/code/polymarket-bot/daily_decision_layer.txt
"""Daily decision layer for the Polymarket bot.

The desk already has many scanners. This script sits above them and asks:
"What candidates exist today, which REFLEX/context pathways support or veto them, and what should
Andy look at?" It is intentionally conservative: interesting context improves a paper-test read,
but only trials/Wilson-style evidence can promote a lane toward real capital.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

BOT = Path.home() / "code" / "polymarket-bot"
OUT_JSON = BOT / "daily_decision_layer.json"
OUT_TEXT = BOT / "daily_decision_layer.txt"
OUT_DISCORD = BOT / "daily_decision_layer_discord.txt"
TODAY = dt.date.today()


@dataclass
class SourceDetail:
    name: str
    path: str
    exists: bool
    fresh: bool
    modified_at: str | None = None
    age_hours: float | None = None
    note: str = ""


@dataclass
class TimelineEvent:
    label: str
    at: str
    detail: str


@dataclass
class Candidate:
    id: str
    title: str
    lane: str
    read: str
    action: str
    score: int
    reasons: list[str] = field(default_factory=list)
    vetoes: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    next_action: str = ""
    source_details: list[SourceDetail] = field(default_factory=list)
    # --- accrual (2026-08-17). Filled by enrich_with_history() from decision_ledger.jsonl. ---
    first_seen: str = ""        # ISO date this candidate id was first written
    days_seen: int = 0          # number of distinct days it has appeared
    read_prev: str = ""         # yesterday's read for this id, "" if new
    read_flips: int = 0         # times the read changed across its whole history
    churn: str = ""             # "new" | "stable" | "flipped" | "returned"


def read(name: str) -> str:
    p = BOT / name
    if not p.exists():
        return ""
    return p.read_text(errors="replace")


def read_json(name: str) -> dict[str, Any]:
    p = BOT / name
    if not p.exists():
        return {}
    try:
        return json.loads(p.read_text(errors="replace"))
    except Exception:
        return {}


def fresh(name: str) -> bool:
    p = BOT / name
    return p.exists() and dt.date.fromtimestamp(p.stat().st_mtime) == TODAY


def resolve_source(name: str) -> Path:
    if name.startswith("~/"):
        return Path(name).expanduser()
    return BOT / name


def source_detail(name: str, now: dt.datetime | None = None) -> SourceDetail:
    now = now or dt.datetime.now()
    p = resolve_source(name)
    exists = p.exists()
    modified_at: str | None = None
    age_hours: float | None = None
    is_fresh = False
    note = "missing source file"
    if exists:
        modified = dt.datetime.fromtimestamp(p.stat().st_mtime)
        modified_at = modified.replace(microsecond=0).isoformat()
        age_hours = round(max(0.0, (now - modified).total_seconds() / 3600), 2)
        is_fresh = modified.date() == TODAY
        if is_fresh:
            note = "updated today"
        elif age_hours >= 72:
            note = "stale over 72h"
        else:
            note = "older than today"
    return SourceDetail(
        name=name,
        path=str(p),
        exists=exists,
        fresh=is_fresh,
        modified_at=modified_at,
        age_hours=age_hours,
        note=note,
    )


def grab(text: str, pat: str, default: str = "") -> str:
    m = re.search(pat, text, re.M)
    return m.group(1).strip() if m else default


def clamp_score(n: int) -> int:
    return max(0, min(100, n))


def read_for(score: int, vetoes: list[str]) -> tuple[str, str]:
    if vetoes:
        return "veto", "do not paper-trade"
    if score >= 75:
        return "paper-test", "paper-test candidate"
    if score >= 55:
        return "watch", "watch / collect evidence"
    if score >= 35:
        return "stale", "hold for more evidence"
    return "blocked", "ignore today"


def add_scoreboard(candidates: list[Candidate]) -> None:
    t = read("scoreboard.txt")
    if not t:
        candidates.append(Candidate(
            id="scoreboard_missing",
            title="Scoreboard missing",
            lane="ops",
            read="stale",
            action="repair ops before trusting reads",
            score=20,
            vetoes=["scoreboard.txt not present"],
            sources=["scoreboard.txt"],
            notes=["Decision Layer cannot trust lane verdicts until scoreboard.txt exists."],
            evidence=["scoreboard.txt missing from bot root"],
            next_action="repair the scoreboard run before reading daily decisions",
        ))
        return

    verdicts = dict(re.findall(r"^\s*[^\w]*(\w[\w_]*):\s+([A-Z_]+)", t, re.M))
    if verdicts.get("smart_money") == "EDGE":
        candidates.append(Candidate(
            id="smart_money_edge_false_positive",
            title="Copy-trade lane says EDGE, but prior win-quality marked it unstable",
            lane="smart_money",
            read="veto",
            action="investigate only",
            score=25,
            reasons=["trials gate currently shows EDGE"],
            vetoes=["documented false-positive / one-wallet favorite-betting trap until win-quality improves"],
            sources=["scoreboard.txt", "smart_money_brief.txt", "win_quality_brief.txt"],
            notes=["This lane can look strong when one wallet repeatedly wins favorites; that is not enough independent signal."],
            evidence=["scoreboard says EDGE", "win-quality history still flags the lane as unstable"],
            next_action="keep it research-only until win-quality improves across independent wallets",
        ))


def add_no_carry(candidates: list[Candidate]) -> None:
    t = read("no_carry_edge.txt")
    if not t:
        return
    # 2026-08-16: [SPLIT] switched from leg counts to EVENT counts (n= became events=, win=
    # became ev_win=), and gained pipe-delimited legs/primary sections. The old patterns here
    # produced "n=?" and swallowed the whole tail into eta. Anchor on the new keys and stop
    # eta at the first pipe. "no edge" contains a space, so read= cannot use \S+.
    rd = grab(t, r"read=(.+?) eta=", "unknown")
    n = grab(t, r"\[SPLIT\] events=(\d+)", "?")
    win = grab(t, r"ev_win=([\d.]+%)", "?")
    wl = grab(t, r"w95lo=([\d.]+%)", "?")
    implied = grab(t, r"implied=([\d.]+%)", "?")
    eta = grab(t, r"eta=([^|]+)", "").strip()
    legs = grab(t, r"legs=(\d+)", "")
    biggest = grab(t, r"biggest_event=(\d+)legs", "")
    score = 70 if rd == "edge" else 50
    reasons = [f"{win} NO resolution rate across {n} events"
               + (f" ({legs} legs, biggest event {biggest})" if legs and biggest else ""),
               f"Wilson lower {wl} vs implied {implied}"]
    if eta:
        reasons.append(eta)
    vetoes: list[str] = []
    if not fresh("no_carry_edge.txt"):
        score -= 20
        vetoes.append("NO-carry edge file stale")
    read_label, action = read_for(score, vetoes)
    if rd == "edge":
        action = "pilot decision time (human approval only)"
    candidates.append(Candidate(
        id="no_carry_edge_watch",
        title="NO-carry edge watch",
        lane="no_carry",
        read=read_label if rd != "edge" else "paper-test",
        action=action,
        score=clamp_score(score),
        reasons=reasons,
        vetoes=vetoes,
        sources=["no_carry_edge.txt", "no_carry_ledger.jsonl", "trials.db"],
        notes=[
            "This is the closest statistical lane, but the gate uses Wilson lower bound instead of raw win rate.",
            "Raw win rate can look better than the price-implied hurdle; the lower-bound check is the guardrail.",
        ],
        evidence=reasons,
        next_action=eta or "keep collecting resolved samples until Wilson lower clears implied probability",
    ))


def add_lp(candidates: list[Candidate]) -> None:
    t = read("lp_brief.txt")
    if not t:
        return
    names = re.findall(r"^\s*•\s*'([^']+)'", t, re.M)
    gate = grab(t, r"(Gate:\s*.+)", "")
    if "RECOMMENDED PAPER LP CANDIDATES" in t and names:
        for idx, name in enumerate(names[:5], start=1):
            score = 78
            vetoes: list[str] = []
            if not fresh("lp_brief.txt"):
                score -= 18
                vetoes.append("LP brief stale")
            if "real-path" in t:
                score += 4
            read_label, action = read_for(score, vetoes)
            candidates.append(Candidate(
                # Was `lp_reward_{idx}` — positional, so "lp_reward_1" meant a different market
                # each day and nothing could be tracked across runs. Title-derived is stable.
                id=stable_id("lp_rewards", name),
                title=name,
                lane="lp_rewards",
                read=read_label,
                action=action,
                score=clamp_score(score),
                reasons=["passed LP robustness gate", "passed live real-path replay", gate],
                vetoes=vetoes,
                sources=["lp_brief.txt", "lp_robust.py", "lp_paper.py"],
                notes=["LP candidates are paper sizing tests, not directional bets."],
                evidence=["robustness gate passed", "live real-path replay passed", gate],
                next_action="paper-test only; grade fees, adverse selection, and slippage after the run",
            ))
        return

    closest = grab(t, r"closest: '([^']+)'", "")
    title = closest or "No LP reward candidate cleared both gates"
    candidates.append(Candidate(
        id="lp_reward_watch",
        title=title,
        lane="lp_rewards",
        read="watch",
        action="collect more LP evidence",
        score=45,
        reasons=[gate or "LP gate ran"],
        vetoes=[] if closest else ["no LP candidate cleared both robustness and real-path replay"],
        sources=["lp_brief.txt"],
        notes=["The Fed-rate lane is visible because the scanner found qualifying markets, but it has not found a usable LP setup."],
        evidence=[gate or "LP gate ran", f"closest candidate: {closest}" if closest else "no closest candidate reported"],
        next_action="rerun after the next market refresh and require robustness plus real-path replay",
    ))


def add_strategy_v2(candidates: list[Candidate]) -> None:
    t = read("strategy_v2_brief.txt")
    if not t:
        return
    res = grab(t, r"\[RESULT\]\s*(\w+)", "UNKNOWN")
    settled = grab(t, r"settled:\s*(.+)", "")
    score = {"EDGE": 62, "INCONCLUSIVE": 45, "NO_EDGE": 30}.get(res, 35)
    vetoes: list[str] = []
    if res != "EDGE":
        vetoes.append(f"trials result is {res}")
    if not fresh("strategy_v2_brief.txt"):
        vetoes.append("strategy v2 brief stale")
        score -= 15
    candidates.append(Candidate(
        id="strategy_v2_observer_divergence",
        title="Strategy v2 observer-divergence lane",
        lane="strategy_v2",
        read="watch" if res == "EDGE" else "veto",
        action="paper only until trials gate clears with enough n",
        score=clamp_score(score),
        reasons=[settled] if settled else [f"[RESULT] {res}"],
        vetoes=vetoes,
        sources=["strategy_v2_brief.txt", "strategy_v2_decisions.jsonl", "trials.db"],
        notes=["Observer-divergence is a learning lane until trials produces a clear EDGE with enough settled decisions."],
        evidence=[settled] if settled else [f"[RESULT] {res}"],
        next_action="continue paper-only logging; do not promote while trials result is inconclusive or stale",
    ))


def add_context(candidates: list[Candidate]) -> dict[str, Any]:
    cb = read("cb_patterns_brief.txt")
    doc = read("cb_doc_brief.txt")
    movers = read("news_brief.txt")
    trip = read("crypto_taker_tripwire.txt")
    analyst = read("analyst_note.txt")
    xvenue = read("xvenue_brief.txt")
    divergence = read("forecast_divergence.txt")
    weather = read("weather_brief.txt")
    patterns = read("patterns_brief.txt")
    world = read_json("world_intel_snapshot.json")
    pmxt = read_json("pmxt_readonly_snapshot.json")
    context: dict[str, Any] = {
        "fresh": {
            "cb_patterns": fresh("cb_patterns_brief.txt"),
            "cb_docs": fresh("cb_doc_brief.txt"),
            "movers": fresh("news_brief.txt"),
            "btc_tripwire": fresh("crypto_taker_tripwire.txt"),
            "analyst": fresh("analyst_note.txt"),
            "xvenue": fresh("xvenue_brief.txt"),
            "forecast_divergence": fresh("forecast_divergence.txt"),
            "weather": fresh("weather_brief.txt"),
            "patterns": fresh("patterns_brief.txt"),
            "world_intel": fresh("world_intel_snapshot.json"),
            "pmxt_readonly": fresh("pmxt_readonly_snapshot.json"),
            "market_observer": fresh("market_observer_snapshot.json"),
        },
        "signals": [],
        "veto_themes": [],
        "improvement_hooks": [],
    }

    gmove = grab(cb, r"gmove=([^\s]+)", "")
    stale = grab(cb, r"stale=(\d+)", "0")
    events = grab(cb, r"events=(\d+)", "")
    powers = grab(cb, r"powers=(\d+)", "")
    if cb:
        context["signals"].append(f"CB/powers: {events or '?'} events, {powers or '?'} powers, top guardian move {gmove or 'n/a'}")
        guardians = []
        for label, price, delta, extra in re.findall(r"^\s{2,}([^:\n]+):\s+([0-9.]+)\s+([+\-][0-9.]+)(.*)$", cb, re.M):
            guardians.append(f"Guardian {label.strip()}: {price} ({delta}) {extra.strip()}".strip())
        context["signals"].extend(guardians[:6])
    if stale and stale != "0":
        context["veto_themes"].append(f"{stale} stale guardian(s) need roll check")
    mo = read_json("market_observer_snapshot.json")
    if mo and fresh("market_observer_snapshot.json"):
        context["signals"].append(f"Market observer: {mo.get('regime', '?')} regime ({mo.get('snapshots', '?')} snapshots ingested)")
        if mo.get("regime") == "risk_off":
            context["veto_themes"].append("market observer: RISK-OFF day — NO-carry legs logged on risk-off days have "
                                          "underperformed (descriptive, small n); prefer no new tail/carry entries")
    if "docs analyzed today: 0" in cb or "new=0" in doc:
        context["signals"].append("PDF analyst found no new docs today")
    elif doc:
        context["signals"].append("PDF analyst processed new central-bank document(s)")
    moving = grab(movers, r"(\d+) are moving")
    if moving:
        context["signals"].append(f"{moving} liquid markets moving >=3c/hr")
        context["improvement_hooks"].append("Use mover data as a volatility/tail-risk veto before paper picks.")
    if trip.lstrip().startswith("QUIET"):
        context["signals"].append("BTC-taker tripwire quiet")
    elif trip:
        context["veto_themes"].append("BTC-taker tripwire alert requires manual review")
    if xvenue:
        if "QUIET" in xvenue:
            context["signals"].append("Cross-venue/Kalshi divergence quiet")
        else:
            n = grab(xvenue, r"\((\d+) divergence", "?")
            context["signals"].append(f"Cross-venue/Kalshi flagged {n} divergence(s)")
            context["improvement_hooks"].append("Grade cross-venue divergence against later resolution before treating it as edge.")
    if divergence:
        if "QUIET" in divergence:
            context["signals"].append("Forecast divergence quiet")
        else:
            n = grab(divergence, r"\((\d+) flagged\)", "?")
            context["signals"].append(f"Forecast divergence flagged {n} possible gap(s)")
            context["improvement_hooks"].append("Keep forecast gaps paper-only until Brier beats the crowd by segment.")
    if weather:
        modeled = grab(weather, r"\((\d+) temp markets modeled\)", "")
        context["signals"].append(f"Weather edge modeled {modeled or '?'} temp markets")
    if patterns:
        res = grab(patterns, r"\[RESULT\]\s*(.+)", "")
        if res:
            context["signals"].append(f"Pattern miner: {res[:90]}")
    if world:
        quotes = [q for q in (world.get("quotes") or []) if q.get("ok")]
        tags = world.get("risk_tags") or []
        context["signals"].append(f"World intel: {len(quotes)} macro/commodity quote(s), {len(tags)} risk tag(s)")
        for tag in tags[:4]:
            context["veto_themes"].append(f"world-intel: {tag}")
        context["improvement_hooks"].append("Grade world-intel tags against later losses: did macro/oil/gold/rates stress precede bad entries?")
    if pmxt:
        themes = pmxt.get("themes") or {}
        tags = pmxt.get("context_tags") or []
        theme_bits = [f"{k}:{len(v)}" for k, v in themes.items() if v]
        if theme_bits:
            context["signals"].append("PMXT-style themes: " + ", ".join(theme_bits[:8]))
        for tag in tags[:4]:
            context["signals"].append(f"PMXT read-only: {tag}")
        context["improvement_hooks"].append("Use PMXT-style theme rows to spot liquid politics/macro markets before promoting any candidate.")
    tldr = grab(analyst, r"TLDR:\s*(.+)", "")
    if tldr:
        context["signals"].append(f"Macro analyst: {tldr[:140]}")
        context["improvement_hooks"].append("Convert macro themes (oil, rates, war, politics, economies) into veto/support tags, then grade them after resolution.")

    # Context-level issue card for stale guardians, because these can poison candidate reads.
    if stale and stale != "0":
        candidates.append(Candidate(
            id="guardian_roll_check",
            title="REFLEX guardian roll check",
            lane="reflex_macro",
            read="stale",
            action="roll stale market IDs before trusting guardian context",
            score=35,
            reasons=[f"{stale} stale guardian(s) reported"],
            vetoes=["stale guardian data can mislead daily reads"],
            sources=["cb_patterns_brief.txt", "~/.openclaw/reflexes/macro"],
            notes=["Guardian markets are context sensors. If the market IDs are old or closed, their prices can poison support/veto labels."],
            evidence=[f"{stale} stale guardian(s) reported by cb_patterns_brief.txt"],
            next_action="roll stale guardian IDs to current markets before trusting macro context",
        ))
    return context


# ------------------------------------------------------------------ accrual
#
# 2026-08-17: daily_decision_layer.json is OVERWRITTEN every run, so until now every read this
# layer ever made was discarded — which made the file's own stated purpose ("later post-resolution
# grading") impossible, and hid instability. Concrete case: on 08-16 the LP lane produced two
# "paper-test / 82" candidates; by 08-17 09:30 lp_brief reported "0 passed robustness → 0
# confirmed". A recommendation flipped 2 → 0 overnight and nothing recorded it.
#
# This appends one row per (date, candidate id) so reads accrue, flips become measurable, and a
# later grader has something to grade. Append-only and cheap: a few rows a day.

LEDGER = BOT / "decision_ledger.jsonl"


def _norm_title(title: str) -> str:
    """Lowercase alphanumeric skeleton of a title — stable across punctuation/whitespace drift."""
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")[:80]


def stable_id(lane: str, title: str) -> str:
    """Identity that survives across days.

    The old ids were POSITIONAL (`lp_reward_1`, `lp_reward_2`), so "lp_reward_1" meant a different
    market from one day to the next and nothing could be tracked over time. Derive from the title
    instead, with a short hash to keep the id bounded and collision-resistant.
    """
    skeleton = _norm_title(title)
    digest = hashlib.sha1(f"{lane}\x1f{skeleton}".encode()).hexdigest()[:8]
    return f"{lane}:{skeleton[:40] or 'untitled'}:{digest}"


def load_ledger() -> list[dict[str, Any]]:
    if not LEDGER.exists():
        return []
    rows: list[dict[str, Any]] = []
    for line in LEDGER.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue        # torn final line from a killed run — skip, never crash the layer
    return rows


def enrich_with_history(candidates: list[Candidate], rows: list[dict[str, Any]]) -> None:
    """Attach persistence + flip history, and let churn veto an over-eager read.

    A candidate whose read oscillates is not evidence, it is noise — the same failure mode that
    made smart_money's EDGE a false positive. Surfacing it at triage time is the point.
    """
    by_id: dict[str, list[dict[str, Any]]] = {}
    for row in rows:
        by_id.setdefault(row.get("id", ""), []).append(row)

    today = str(TODAY)
    for candidate in candidates:
        history = [r for r in by_id.get(candidate.id, []) if r.get("date") != today]
        history.sort(key=lambda r: r.get("date", ""))
        if not history:
            candidate.churn = "new"
            candidate.days_seen = 1
            candidate.first_seen = today
            continue

        candidate.first_seen = history[0].get("date", today)
        candidate.days_seen = len({r.get("date") for r in history}) + 1
        candidate.read_prev = history[-1].get("read", "")

        reads = [r.get("read", "") for r in history] + [candidate.read]
        candidate.read_flips = sum(1 for a, b in zip(reads, reads[1:]) if a != b)

        last_date = history[-1].get("date", "")
        gap = (TODAY - dt.date.fromisoformat(last_date)).days if last_date else 99
        if candidate.read_prev and candidate.read_prev != candidate.read:
            candidate.churn = "flipped"
            candidate.vetoes.append(
                f"read flipped {candidate.read_prev} → {candidate.read} since {last_date}")
        elif gap > 1:
            candidate.churn = "returned"
            candidate.notes.append(f"absent {gap - 1} day(s) before today — intermittent candidate")
        else:
            candidate.churn = "stable"

        if candidate.read_flips >= 3:
            candidate.vetoes.append(
                f"unstable read: {candidate.read_flips} flips over {candidate.days_seen} day(s)")


def append_ledger(candidates: list[Candidate], rows: list[dict[str, Any]], stamp: str) -> int:
    """Append today's rows. Idempotent: re-running the layer the same day rewrites nothing."""
    today = str(TODAY)
    already = {r.get("id") for r in rows if r.get("date") == today}
    new = [c for c in candidates if c.id not in already]
    if not new:
        return 0
    with LEDGER.open("a") as fh:
        for candidate in new:
            fh.write(json.dumps({
                "date": today,
                "logged_at": stamp,
                "id": candidate.id,
                "lane": candidate.lane,
                "title": candidate.title,
                "read": candidate.read,
                "score": candidate.score,
                "churn": candidate.churn,
                "days_seen": candidate.days_seen,
                "read_flips": candidate.read_flips,
                "veto_count": len(candidate.vetoes),
                "reasons": candidate.reasons[:4],
                "vetoes": candidate.vetoes[:4],
                # Outcome grading is deliberately NOT faked here. These stay null until a grader
                # can resolve them against what actually happened.
                "outcome": None,
                "graded_at": None,
            }, sort_keys=True) + "\n")
    return len(new)


def dropped_since_yesterday(candidates: list[Candidate],
                            rows: list[dict[str, Any]]) -> list[dict[str, str]]:
    """Candidates present on the most recent prior day but gone today.

    A vanished candidate is information — an LP name that was "paper-test" yesterday and is simply
    absent today has been silently withdrawn, which the overwrite-in-place file could never show.
    """
    prior_dates = sorted({r.get("date", "") for r in rows if r.get("date") != str(TODAY)})
    if not prior_dates:
        return []
    last = prior_dates[-1]
    today_ids = {c.id for c in candidates}
    return [
        {"id": r.get("id", ""), "title": r.get("title", ""), "lane": r.get("lane", ""),
         "last_read": r.get("read", ""), "last_seen": last}
        for r in rows
        if r.get("date") == last and r.get("id") not in today_ids
    ]


def enrich_candidates(candidates: list[Candidate], now: dt.datetime) -> None:
    for candidate in candidates:
        candidate.source_details = [source_detail(source, now) for source in candidate.sources]
        if not candidate.next_action:
            candidate.next_action = candidate.action
        if not candidate.evidence:
            candidate.evidence = [item for item in candidate.reasons if item]
        stale_sources = [s.name for s in candidate.source_details if s.exists and not s.fresh]
        missing_sources = [s.name for s in candidate.source_details if not s.exists]
        if stale_sources:
            candidate.notes.append("Older source data: " + ", ".join(stale_sources[:4]))
        if missing_sources:
            candidate.notes.append("Missing source data: " + ", ".join(missing_sources[:4]))


def run_timeline(context: dict[str, Any], candidates: list[Candidate], now: dt.datetime) -> list[TimelineEvent]:
    events = [
        TimelineEvent("Decision Layer generated", now.replace(microsecond=0).isoformat(), "decision_layer.py composed the paper-only triage board"),
    ]
    all_sources: dict[str, SourceDetail] = {}
    for candidate in candidates:
        for detail in candidate.source_details:
            all_sources[detail.name] = detail
    for name, is_fresh in sorted((context.get("fresh") or {}).items()):
        detail = source_detail(name if "." in name else f"{name}.txt", now)
        if detail.exists:
            all_sources.setdefault(detail.name, detail)
        elif is_fresh:
            events.append(TimelineEvent(f"{name} fresh flag", now.replace(microsecond=0).isoformat(), "context scanner reported fresh data"))
    recent = sorted(
        [detail for detail in all_sources.values() if detail.modified_at],
        key=lambda detail: detail.modified_at or "",
        reverse=True,
    )
    for detail in recent[:10]:
        age = f"{detail.age_hours}h old" if detail.age_hours is not None else "age unknown"
        events.append(TimelineEvent(detail.name, detail.modified_at or "", f"{detail.note}; {age}"))
    return events


def research_notes() -> list[dict[str, str]]:
    return [
        {
            "title": "Paper Lab stock-engine scope",
            "note": "Stock/backtesting engines can be added for paper-only research and reporting, because they do not touch wallets or orders.",
            "guardrail": "Keep stock-style engines out of live Polymarket decision promotion until their outputs are separately graded.",
        },
        {
            "title": "Borrowed code pattern",
            "note": "Use the useful GitHub pattern only: config-driven runs, reproducible ledgers, and period summaries.",
            "guardrail": "Do not import a stock-trading engine as the Polymarket strategy brain.",
        },
    ]


def summarize_counts(candidates: list[Candidate]) -> str:
    counts: dict[str, int] = {}
    for c in candidates:
        counts[c.read] = counts.get(c.read, 0) + 1
    parts = []
    for key in ("paper-test", "watch", "stale", "veto", "blocked"):
        if counts.get(key):
            parts.append(f"{counts[key]} {key}")
    return ", ".join(parts) if parts else "no candidates"


def discord_card(payload: dict[str, Any], candidates: list[Candidate]) -> str:
    context = payload["context"]
    paper = [c for c in candidates if c.read == "paper-test"]
    watch = [c for c in candidates if c.read == "watch"]
    veto = [c for c in candidates if c.read in {"veto", "stale", "blocked"}]
    lines = [
        f"🧭 **Poly Decision Layer — {TODAY}**",
        "_Paper-only. This is where the scans vote: possible wins, risk vetoes, and what improves after resolution._",
        "",
        f"**Candidates:** {summarize_counts(candidates)}",
    ]
    if paper:
        lines.append("**Possible wins / paper tests:**")
        for c in paper[:3]:
            reason = next((r for r in c.reasons if r), "scan-supported")
            lines.append(f"- **{c.title[:70]}** — score {c.score}; {reason[:110]}")
    elif watch:
        lines.append("**Closest watches:**")
        for c in watch[:3]:
            reason = next((r for r in c.reasons if r), c.action)
            lines.append(f"- **{c.title[:70]}** — score {c.score}; {reason[:110]}")
    if veto:
        lines.append("**Risk / veto stack:**")
        for c in veto[:4]:
            why = next((v for v in c.vetoes if v), c.action)
            lines.append(f"- **{c.title[:60]}** — {why[:120]}")
    for v in (context.get("veto_themes") or [])[:3]:
        lines.append(f"- **Context** — {v[:130]}")
    sigs = context.get("signals") or []
    if sigs:
        priority = [
            s for s in sigs
            if s.startswith("World intel") or s.startswith("PMXT") or s.startswith("PMXT read-only")
        ]
        display_sigs = priority + [s for s in sigs if s not in priority]
        lines.append("**Data read today:**")
        for s in display_sigs[:9]:
            lines.append(f"- {s[:150]}")
    hooks = context.get("improvement_hooks") or []
    if hooks:
        lines.append("**How this improves wins:**")
        for h in hooks[:3]:
            lines.append(f"- {h[:150]}")
    lines += [
        "",
        "_No wallet. No orders. Grade these decisions later against resolved markets._",
    ]
    body = "\n".join(lines)
    return body[:1990]


def main() -> int:
    candidates: list[Candidate] = []
    add_scoreboard(candidates)
    add_no_carry(candidates)
    add_lp(candidates)
    add_strategy_v2(candidates)
    context = add_context(candidates)

    now = dt.datetime.now()
    enrich_candidates(candidates, now)

    # Accrual must run BEFORE the sort/serialise so churn vetoes land in the written payload.
    ledger_rows = load_ledger()
    enrich_with_history(candidates, ledger_rows)
    dropped = dropped_since_yesterday(candidates, ledger_rows)

    candidates.sort(key=lambda c: (c.read == "paper-test", c.score), reverse=True)
    stamp = now.replace(microsecond=0).isoformat()
    appended = append_ledger(candidates, ledger_rows, stamp)
    payload = {
        "history": {
            "ledger": LEDGER.name,
            "rows_total": len(ledger_rows) + appended,
            "appended_today": appended,
            "days_tracked": len({r.get("date") for r in ledger_rows} | {str(TODAY)}),
            "dropped_since_last_run": dropped,
            "flipped_today": [
                {"id": c.id, "title": c.title, "from": c.read_prev, "to": c.read}
                for c in candidates if c.churn == "flipped"
            ],
        },
        "date": str(TODAY),
        "generated_at": stamp,
        "mode": "paper_only_decision_layer",
        "thesis": "Use all scans as candidate evidence, risk filters, and later post-resolution grading inputs.",
        "run_timeline": [asdict(event) for event in run_timeline(context, candidates, now)],
        "research_notes": research_notes(),
        "context": context,
        "candidates": [asdict(c) for c in candidates],
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    OUT_DISCORD.write_text(discord_card(payload, candidates) + "\n")

    lines = [
        f"DAILY DECISION LAYER — {TODAY}",
        "PAPER ONLY — no wallet, no orders. This sheet ranks candidates and vetoes from existing scans.",
        "",
        "Context:",
    ]
    for item in context["signals"][:8]:
        lines.append(f"  • {item}")
    for item in context["veto_themes"][:8]:
        lines.append(f"  ⚠ {item}")
    lines += ["", "Candidates:"]
    if not candidates:
        lines.append("  none")
    for c in candidates:
        lines.append(f"  [{c.read.upper()} {c.score:02d}] {c.title} — {c.action}")
        for reason in c.reasons[:3]:
            if reason:
                lines.append(f"      + {reason}")
        for veto in c.vetoes[:3]:
            if veto:
                lines.append(f"      ! {veto}")
        for note in c.notes[:3]:
            if note:
                lines.append(f"      note: {note}")
        if c.next_action:
            lines.append(f"      next: {c.next_action}")
        if c.sources:
            lines.append(f"      src: {', '.join(c.sources[:4])}")
        for detail in c.source_details[:4]:
            if detail.modified_at:
                lines.append(f"      time: {detail.name} @ {detail.modified_at} ({detail.note}, {detail.age_hours}h old)")
    OUT_TEXT.write_text("\n".join(lines).rstrip() + "\n")
    print(OUT_TEXT.read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
