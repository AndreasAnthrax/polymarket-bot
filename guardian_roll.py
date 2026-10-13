#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: GUARDIAN ROLLER — keeps a reflex variant's Polymarket "guardian" watches pointed
#   at LIVE markets. For every watch with `"guardian": true` (or a `roll` spec) it asks gamma
#   whether the market is still open. A closed market with a `roll` spec is rolled to its
#   successor (nearest-ending open event whose title matches `event_title_regex`, leg picked by
#   exact `leg`/`leg_prefix` or `leg_pick: closest_to_half`; candidates come from gamma
#   /public-search on the spec's `search` query); the old snapshot is removed so pilot_watch
#   re-baselines silently (first-seen never writes an artifact). A closed guardian WITHOUT a roll
#   spec is reported CLOSED_NO_ROLL — homeostasis turns that into a FAIL. Writes
#   guardian_state.json beside the pilot dir; cb_patterns.py and analyst_note.py read it so a
#   resolved market is never fed to the analyst as a live forecast.
# @jarvis-why: 2026-10-13 — three macro guardians sat on settled markets for 26–42 days (Fed hike
#   2026 pinned 1.00, Fed Sep no-change 0.00, WTI-$90-August 0.00). cb_patterns flagged them
#   daily and nobody rolled them; worse, the PolyLLM analyst read the pinned 1.00 as "Fed hike
#   seen as certain" while the real October hike odds were 18.5%. A warning that needs a human
#   every month is a stall waiting to happen; a deterministic roll is not. The 08-16 note said
#   "no Oct/Nov/Dec Fed market is listed yet" — the October one existed since 06-17 under a
#   timestamp-suffixed slug, which is why matching is by TITLE, not slug.
# @jarvis-warning: Edits ONLY the variant's watchlist.json (timestamped backup first) and deletes
#   ONLY the rolled watch's snapshot. Without --apply it writes nothing but the state file. Never
#   trades, never posts.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/guardian_roll.py --base-dir ~/.openclaw/reflexes/macro/pilot && cat ~/.openclaw/reflexes/macro/pilot/guardian_state.json

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import shutil
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from market_data import ipv4_only  # noqa: E402

GAMMA = "https://gamma-api.polymarket.com"
UA = "Mozilla/5.0 (polymarket-bot guardian_roll)"
DEFAULT_BASE = Path.home() / ".openclaw" / "reflexes" / "macro" / "pilot"
ENDING_SOON_H = 48


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def parse_ts(s) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def get(path: str):
    req = urllib.request.Request(GAMMA + path, headers={"User-Agent": UA, "Accept": "application/json"})
    with ipv4_only(), urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def yes_price(m: dict) -> float | None:
    op = m.get("outcomePrices")
    try:
        return float((json.loads(op) if isinstance(op, str) else op)[0])
    except Exception:
        return None


def is_guardian(w: dict) -> bool:
    return w.get("source") == "polymarket" and (w.get("guardian") is True or "roll" in w)


def market_status(m: dict) -> str:
    if m.get("closed"):
        return "CLOSED"
    end = parse_ts(m.get("endDate"))
    if end and end < now_utc():
        return "PAST_END"
    if end and end - now_utc() < dt.timedelta(hours=ENDING_SOON_H):
        return "ENDING_SOON"
    return "OPEN"


def candidate_events(spec: dict) -> list[dict]:
    """Open events for a roll spec via gamma /public-search (`search` query), re-fetched by slug so
    every leg carries outcomePrices/groupItemTitle. Volume-ordered offset paging was tried first
    and is a trap here: gamma caps `limit` at 100 and 422s past offset ~2,100, so a thin successor
    (a fresh monthly CPI event) can sit outside the window — same wall no_carry_scan.py hit."""
    q = urllib.parse.urlencode({"q": spec["search"], "events_status": "active", "limit_per_type": 50})
    out = []
    for hit in get(f"/public-search?{q}").get("events") or []:
        if hit.get("closed") or not hit.get("slug"):
            continue
        full = get(f"/events?slug={urllib.parse.quote(hit['slug'])}")
        out += full if isinstance(full, list) else [full]
    return out


def find_successor(spec: dict, exclude_market: str) -> tuple[dict, dict] | None:
    """Nearest-ending open event matching the title regex → (event, leg market). Named groups in
    the regex (e.g. (?P<month>…)) feed the optional `label_fmt`, alongside {leg}."""
    rx = re.compile(spec["event_title_regex"])
    floor = now_utc() + dt.timedelta(hours=1)
    events = [e for e in candidate_events(spec) if rx.search(e.get("title") or "")
              and (parse_ts(e.get("endDate")) or floor) >= floor]
    events.sort(key=lambda e: parse_ts(e.get("endDate")) or floor)
    for ev in events:
        legs = [m for m in ev.get("markets", []) if not m.get("closed") and str(m.get("id")) != exclude_market
                and yes_price(m) is not None]
        if spec.get("leg"):
            legs = [m for m in legs if (m.get("groupItemTitle") or "").strip() == spec["leg"]]
        if spec.get("leg_prefix"):
            legs = [m for m in legs if (m.get("groupItemTitle") or "").startswith(spec["leg_prefix"])]
        if not legs:
            continue
        if spec.get("leg_pick") == "closest_to_half":
            legs.sort(key=lambda m: abs(yes_price(m) - 0.5))
        return ev, legs[0]
    return None


def main() -> int:
    ap = argparse.ArgumentParser(description="roll closed Polymarket guardians to their successors")
    ap.add_argument("--base-dir", type=Path, default=DEFAULT_BASE, help="variant pilot dir")
    ap.add_argument("--apply", action="store_true", help="rewrite watchlist.json (default: report only)")
    a = ap.parse_args()

    wl_path = a.base_dir / "watchlist.json"
    if not wl_path.exists():
        return 0
    data = json.loads(wl_path.read_text())
    watches = data.get("watches", []) if isinstance(data, dict) else data
    guardians = [w for w in watches if is_guardian(w)]
    if not guardians:
        return 0

    rows, rolled, backed_up = [], [], False
    for w in guardians:
        row = {"name": w["name"], "label": w.get("label", w["name"]), "market_id": str(w.get("market_id")),
               "rolled_at": (w.get("roll_history") or [{}])[-1].get("at")}
        try:
            m = get(f"/markets/{w['market_id']}")
            m = m[0] if isinstance(m, list) else m
        except Exception as e:
            row.update(status="NOT_SENSED", detail=f"{type(e).__name__}: {e}")
            rows.append(row)
            continue
        status = market_status(m)
        row.update(status=status, question=m.get("question"), price=yes_price(m), end=m.get("endDate"))
        spec = w.get("roll")
        if status in ("CLOSED", "PAST_END"):
            if not spec:
                row["status"] = "CLOSED_NO_ROLL"
            else:
                try:
                    succ = find_successor(spec, row["market_id"])
                except Exception as e:
                    succ, row["detail"] = None, f"successor search failed: {type(e).__name__}: {e}"
                if not succ:
                    row["status"] = "CLOSED_NO_SUCCESSOR"
                else:
                    ev, leg = succ
                    row["successor"] = {"market_id": str(leg["id"]), "question": leg.get("question"),
                                        "event": ev.get("title"), "price": yes_price(leg)}
                    if a.apply:
                        if not backed_up:
                            stamp = now_utc().strftime("%Y%m%dT%H%M%SZ")
                            shutil.copy2(wl_path, wl_path.with_name(f"watchlist.json.bak-roll-{stamp}"))
                            backed_up = True
                        w.setdefault("roll_history", []).append(
                            {"at": now_utc().isoformat(timespec="seconds"), "from": row["market_id"],
                             "to": str(leg["id"]), "from_question": m.get("question")})
                        w["market_id"] = str(leg["id"])
                        w["url"] = f"https://polymarket.com/event/{ev.get('slug')}"
                        if spec.get("label_fmt"):
                            groups = re.search(spec["event_title_regex"], ev.get("title") or "").groupdict()
                            w["label"] = spec["label_fmt"].format(leg=(leg.get("groupItemTitle") or "").strip(), **groups)
                            row["label"] = w["label"]
                        snap = a.base_dir / "snapshots" / f"{w['name']}.json"
                        if snap.exists():
                            snap.unlink()     # pilot_watch re-baselines silently on first-seen
                        row.update(status="ROLLED", market_id=str(leg["id"]), rolled_at=w["roll_history"][-1]["at"], question=leg.get("question"),
                                   price=yes_price(leg), end=leg.get("endDate"))
                        rolled.append(f"{w['name']}: {m.get('question')} → {leg.get('question')}")
        rows.append(row)

    if rolled:
        wl_path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n")
    state = {"checked_at": now_utc().isoformat(timespec="seconds"), "base_dir": str(a.base_dir),
             "guardians": rows, "rolled": rolled}
    (a.base_dir / "guardian_state.json").write_text(json.dumps(state, indent=2, ensure_ascii=False) + "\n")

    for r in rows:
        p = f"{r['price']:.3f}" if isinstance(r.get("price"), float) else "  ?  "
        extra = f"  → {r['successor']['question']}" if r.get("successor") and r["status"] != "ROLLED" else ""
        print(f"  {r['status']:<20} {p}  {r['name']}: {(r.get('question') or r.get('detail') or '')[:70]}{extra}")
    bad = sum(r["status"] in ("CLOSED_NO_ROLL", "CLOSED_NO_SUCCESSOR", "CLOSED", "PAST_END") for r in rows)
    print(f"[GUARDROLL] checked={len(rows)} rolled={len(rolled)} closed_unrolled={bad}")
    return 0


# ── shared reader for cb_patterns.py / analyst_note.py ────────────────────────────────────────

LIVE = {"OPEN", "ENDING_SOON", "ROLLED"}


def live_guardian_rows(base_dir: Path = DEFAULT_BASE) -> dict[str, dict] | None:
    """{watch name: state row (label, question, status, end…)} for live guardians, or None."""
    try:
        state = json.loads((base_dir / "guardian_state.json").read_text())
        return {r["name"]: r for r in state["guardians"] if r.get("status") in LIVE}
    except Exception:
        return None


def live_guardians(base_dir: Path = DEFAULT_BASE) -> dict[str, str] | None:
    """{watch name: label} for guardians currently pointed at a live market, per the last roll
    check — or None when the state file is missing/unreadable (callers fall back to the old
    filename heuristic rather than going blind)."""
    try:
        state = json.loads((base_dir / "guardian_state.json").read_text())
        return {r["name"]: r.get("label", r["name"]) for r in state["guardians"] if r.get("status") in LIVE}
    except Exception:
        return None


if __name__ == "__main__":
    sys.exit(main())
