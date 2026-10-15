#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: The "what doesn't kill us makes us stronger" ledger. Harvests every realized
#   paper loss (paper_state.closed_positions), every documented reversal/guard (paper_state.history
#   notes), and every tested-and-killed lane (trials.db NO_EDGE/DEAD verdicts), tags each with a
#   ROOT CAUSE, and writes lessons_ledger.jsonl (deduped) + lessons.md (human). Closes the
#   learn-from-losses loop so the desk doesn't relearn the same lesson.
# @jarvis-warning: READ-ONLY over bot state. Writes only lessons_ledger.jsonl + lessons.md. No trades.
# @jarvis-verify: python3 ~/code/polymarket-bot/lessons.py && cat ~/code/polymarket-bot/lessons.md
from __future__ import annotations

import datetime as dt
import hashlib
import json
import re
import os
import sqlite3
from pathlib import Path

BOT = Path(os.environ.get("POLYMARKET_BOT_DIR", Path.home() / "code" / "polymarket-bot"))
STATE = BOT / "paper_state.json"
TRIALS_DB = BOT / "trials.db"
LEDGER = BOT / "lessons_ledger.jsonl"
DAY_DAILY = BOT / "day_trade_daily.jsonl"
OUT_MD = BOT / "lessons.md"

# keyword → root-cause tag. First match wins.
CAUSE_RULES = [
    ("phantom", "phantom-profit"),
    ("dead_leg", "dead-leg / non-fillable"),
    ("non-fillable", "dead-leg / non-fillable"),
    ("exhaustive", "non-exhaustive-cluster"),
    ("mutex", "non-exhaustive-cluster"),
    ("cluster", "non-exhaustive-cluster"),
    ("favorite", "favorite-betting trap"),
    ("longshot", "favorite-betting trap"),
    ("toxic", "toxicity / adverse-selection"),
    ("adverse", "toxicity / adverse-selection"),
    ("cost-drag", "cost-drag / stop-too-tight"),
    ("directional", "signal / directional"),
    ("slippage", "cost-drag / stop-too-tight"),
    ("stop too tight", "cost-drag / stop-too-tight"),
    ("latency", "speed-gated"),
    ("sub-second", "speed-gated"),
    ("hft", "speed-gated"),
    ("stale", "stale-data"),
]


def tag_cause(text: str, hint: str = "") -> str:
    t = (text + " " + hint).lower()
    for kw, cause in CAUSE_RULES:
        if kw in t:
            return cause
    return "other"


def _key(*parts) -> str:
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


def harvest(state: dict) -> list[dict]:
    out = []
    # 1) realized paper losses
    for pos in (state or {}).get("closed_positions", []) or []:
        pnl = pos.get("realized_pnl")
        if pnl is None or pnl >= 0:
            continue
        typ = pos.get("type", "ARB")
        q = (pos.get("legs", [{}])[0].get("question") if pos.get("legs") else "") or pos.get("id", "")
        # mutex YES/NO "arb" losses are the non-exhaustive-cluster lesson
        cause = "non-exhaustive-cluster" if "ARB" in typ.upper() else tag_cause(q, typ)
        out.append({
            "kind": "paper_loss", "key": _key("loss", pos.get("id")),
            "cause": cause, "amount": round(pnl, 2),
            "text": f"Lost ${pnl:,.2f} on {typ} — {q[:70]}",
            "date": pos.get("opened_date"),
        })
    # 2) documented notes in the daily history (reversals, guard additions)
    for h in (state or {}).get("history", []) or []:
        note = (h.get("note") or "").strip()
        if not note:
            continue
        out.append({
            "kind": "note", "key": _key("note", h.get("date"), note[:40]),
            "cause": tag_cause(note), "amount": None,
            "text": note, "date": h.get("date"),
        })
    return out


def harvest_trials() -> list[dict]:
    if not TRIALS_DB.exists():
        return []
    try:
        con = sqlite3.connect(f"file:{TRIALS_DB}?mode=ro", uri=True)
        rows = con.execute(
            "SELECT lane, test_id, verdict, note, ts FROM trials t "
            "WHERE ts=(SELECT MAX(ts) FROM trials WHERE lane=t.lane AND test_id=t.test_id) "
            "GROUP BY lane, test_id"
        ).fetchall()
        con.close()
    except Exception:
        return []
    out = []
    for lane, test_id, verdict, note, ts in rows:
        v = (verdict or "").upper()
        if v not in ("NO_EDGE", "DEAD", "MARGINAL"):
            continue
        out.append({
            "kind": "verdict", "key": _key("verdict", lane, test_id, v),
            "cause": tag_cause(note or "", lane), "amount": None,
            "text": f"Tested {lane} ({test_id}) → {v}" + (f": {note[:80]}" if note else ""),
            "date": (ts or "")[:10],
        })
    return out


def harvest_day_sessions() -> list[dict]:
    """One lesson per LOSING day-trading session.

    Deliberately per-session, not per-trade: the ledger is ~70% small losers, so a 1:1
    harvest would add ~50 rows at once and turn lessons.md into a trade blotter. The arb
    lane logs a handful of large losses; this keeps day-trading at the same granularity.

    Books that never reach n=20 never reach trials.db, so this is the only path by which an
    early, still-unproven book teaches anything.
    """
    out = []
    if not DAY_DAILY.exists():
        return out
    for line in DAY_DAILY.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        pnl = float(r.get("realized_pnl") or 0.0)
        if pnl >= 0:
            continue
        session = r.get("session")
        ex = r.get("by_exit") or {}
        stops, targets = ex.get("stop", 0), ex.get("target", 0)
        costs = float(r.get("costs") or 0.0)
        gross = float(r.get("gross_pnl") or 0.0)
        # Name the dominant cause so tag_cause buckets it instead of dumping to "other".
        # Fees are the culprit when the signal was flat-or-better and still lost, or when
        # they ate a large share of the loss; otherwise the direction was simply wrong.
        if gross >= 0 > pnl or costs >= 0.35 * abs(pnl):
            hint = "cost-drag"
        else:
            hint = "directional"
        text = (f"Lost ${pnl:,.2f} over {r.get('trades')} day trades "
                f"({stops} stops vs {targets} targets; gross ${gross:+,.2f} "
                f"− costs ${costs:,.2f})")
        out.append({
            "kind": "paper_loss",
            "key": _key("day_session", session),
            "cause": tag_cause(text, hint),
            "amount": round(pnl, 2),
            "text": text,
            "date": session,
        })
    return out


def load_existing_keys() -> set:
    if not LEDGER.exists():
        return set()
    keys = set()
    for line in LEDGER.read_text().splitlines():
        try:
            keys.add(json.loads(line).get("key"))
        except Exception:
            pass
    return keys


def salvage_hand_edits() -> list[dict]:
    """10-13: a lesson typed straight into lessons.md was erased by the next render. Before
    rebuilding, any bullet in the rendered file with no ledger row is promoted INTO the ledger
    (under the section it was written in), so the render can never delete a human's note."""
    if not OUT_MD.exists():
        return []
    known = set()
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            try:
                known.add(" ".join(str(json.loads(line).get("text", "")).split()))
            except Exception:
                pass
    out, cause = [], "other"
    for line in OUT_MD.read_text().splitlines():
        h = re.match(r"^## (.+?)\s+\(\d+\)$", line)
        if h:
            cause = h.group(1)
        m = re.match(r"^- _([^_]+)_ — (.+)$", line)
        if m and " ".join(m.group(2).split()) not in known:
            text = m.group(2).strip()
            out.append({"kind": "note", "key": hashlib.sha256(("manual|" + text).encode()).hexdigest()[:16],
                        "cause": cause, "amount": None, "date": m.group(1), "text": text, "salvaged": True})
    if out:
        print(f"  salvaged {len(out)} hand-written line(s) from lessons.md into the ledger")
    return out


def main() -> int:
    state = None
    try:
        state = json.loads(STATE.read_text())
    except Exception:
        pass

    items = salvage_hand_edits() + harvest(state) + harvest_trials() + harvest_day_sessions()
    existing = load_existing_keys()
    new = [i for i in items if i["key"] not in existing]
    now = dt.date.today().isoformat()
    if new:
        with LEDGER.open("a") as f:
            for i in new:
                f.write(json.dumps({**i, "recorded": now}) + "\n")

    # rebuild lessons.md grouped by cause from the full ledger
    all_items = []
    if LEDGER.exists():
        for line in LEDGER.read_text().splitlines():
            try:
                all_items.append(json.loads(line))
            except Exception:
                pass
    by_cause: dict[str, list] = {}
    for i in all_items:
        by_cause.setdefault(i.get("cause", "other"), []).append(i)

    md = ["# Polymarket lessons — what doesn't kill us makes us stronger", "",
          f"_Auto-harvested from paper losses, reversal notes, and killed lanes. {len(all_items)} lessons "
          f"across {len(by_cause)} root causes. Updated {now}._", ""]
    total_loss = sum(i.get("amount") or 0 for i in all_items if i.get("kind") == "paper_loss")
    if total_loss:
        md.append(f"**Total paper losses logged: ${total_loss:,.2f}** (tuition paid).")
        md.append("")
    for cause in sorted(by_cause, key=lambda c: -len(by_cause[c])):
        md.append(f"## {cause}  ({len(by_cause[cause])})")
        for i in sorted(by_cause[cause], key=lambda x: str(x.get("date"))):
            d = i.get("date") or i.get("recorded") or "?"
            md.append(f"- _{d}_ — {i['text']}")
        md.append("")
    OUT_MD.write_text("\n".join(md))

    print(f"lessons: {len(all_items)} total ({len(new)} new this run) across {len(by_cause)} causes "
          f"→ {OUT_MD}")
    if total_loss:
        print(f"  total paper losses logged: ${total_loss:,.2f}")
    for cause in sorted(by_cause, key=lambda c: -len(by_cause[c])):
        print(f"  {cause:32} {len(by_cause[cause])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
