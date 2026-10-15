#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: RELEASE TAPE — what macro data actually PRINTED, how the Fed markets REACTED, and
#   what is scheduled NEXT. Three parts:
#   - calendar: release dates come from the macro guardians' own Polymarket end dates (FOMC / CPI /
#     jobs), so nothing is hand-typed and the calendar rolls itself when guardian_roll.py rolls.
#   - ticks: guardian prices to guardian_ticks.jsonl, every 5 min inside an event window and hourly
#     otherwise; this replaces one-off plists like cpi_day's hard-coded 08:20/08:45/10:30 snaps.
#   - brief: release_tape.txt and release_tape.json, which analyst_note.py and poly_digest.py read.
# @jarvis-why: 2026-10-14 — the CPI print moved Fed-Oct-hold 79.5% → 56.5% in 15 min and back to 76.5%
#   by night, and nothing recorded it except a one-off plist. The same evening the PolyLLM analyst
#   told us to "watch the upcoming CPI report" hours after CPI printed, because it only sees prices,
#   never releases. Event-day overreaction is the one forward pattern worth measuring; record every
#   one automatically.
# @jarvis-warning: READ-ONLY on markets. Writes only guardian_ticks.jsonl, release_calendar.json,
#   release_tape.txt and release_tape.json. Never trades or posts.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/release_tape.py run --force && cat ~/code/polymarket-bot/release_tape.txt

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

BOT = Path(__file__).resolve().parent
sys.path.insert(0, str(BOT))
from market_data import ipv4_only  # noqa: E402

GAMMA = "https://gamma-api.polymarket.com"
UA = "Mozilla/5.0 (polymarket-bot release_tape)"
ET = ZoneInfo("America/New_York")
PILOT = Path.home() / ".openclaw" / "reflexes" / "macro" / "pilot"
TICKS = BOT / "guardian_ticks.jsonl"
CAL = BOT / "release_calendar.json"
OUT_TXT, OUT_JSON = BOT / "release_tape.txt", BOT / "release_tape.json"

# guardian → the scheduled release its market settles on (time is the standard ET release time)
EVENTS = {"cb_fed_next_hold_mkt": ("FOMC", "14:00"),
          "macro_cpi_mom_mkt": ("CPI", "08:30"),
          "macro_unemp_mkt": ("Jobs", "08:30")}
# the markets whose reaction we measure around every release
REACTORS = {"cb_fed_next_hold_mkt": "Fed next-meeting hold", "cb_fed_next_hike_mkt": "Fed Dec +25",
            "cb_fed_cut_mar27_mkt": "Fed cut by Mar27"}
WINDOW_BEFORE_MIN, WINDOW_AFTER_MIN = 30, 150
RECENT_DAYS, UPCOMING_DAYS = 3, 30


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


def yes(m: dict) -> float | None:
    op = m.get("outcomePrices")
    try:
        return float((json.loads(op) if isinstance(op, str) else op)[0])
    except Exception:
        return None


def markets(ids: list[str], closed: bool = False) -> dict[str, dict]:
    if not ids:
        return {}
    q = urllib.parse.urlencode([("id", i) for i in ids] + ([("closed", "true")] if closed else []))
    return {str(m["id"]): m for m in get(f"/markets?{q}")}


def release_at(end_iso: str, hhmm: str) -> dt.datetime | None:
    """Polymarket ends these markets at 23:59 ET on release day (jobs: exactly 08:30 ET), so the
    release date is the ET date of end − 1 min; the time is the kind's standard release time."""
    end = parse_ts(end_iso)
    if not end:
        return None
    d = (end - dt.timedelta(minutes=1)).astimezone(ET).date()
    h, m = map(int, hhmm.split(":"))
    return dt.datetime(d.year, d.month, d.day, h, m, tzinfo=ET)


def load_json(p: Path, default):
    try:
        return json.loads(p.read_text())
    except Exception:
        return default


# ── calendar ────────────────────────────────────────────────────────────────────────────────────

def update_calendar() -> dict:
    """Merge release events from live guardians (and their roll history, for events that just
    settled) into release_calendar.json. Keyed kind|date; past entries are kept forever."""
    cal = load_json(CAL, {})
    state = load_json(PILOT / "guardian_state.json", {"guardians": []})
    wl = load_json(PILOT / "watchlist.json", {"watches": []})
    watches = {w["name"]: w for w in (wl["watches"] if isinstance(wl, dict) else wl)}
    found: list[tuple[str, str, str]] = []   # (guardian, market_id, end)
    for r in state["guardians"]:
        if r["name"] in EVENTS and r.get("end"):
            found.append((r["name"], r["market_id"], r["end"]))
    recent_from = []
    for name in EVENTS:
        for h in (watches.get(name, {}).get("roll_history") or []):
            if h.get("from") and (parse_ts(h.get("at")) or now_utc()) > now_utc() - dt.timedelta(days=RECENT_DAYS + 2):
                recent_from.append((name, str(h["from"])))
    if recent_from:
        got = markets([m for _, m in recent_from], closed=True)
        found += [(n, m, got[m]["endDate"]) for n, m in recent_from if m in got and got[m].get("endDate")]
    for name, mid, end in found:
        kind, hhmm = EVENTS[name]
        at = release_at(end, hhmm)
        if not at:
            continue
        key = f"{kind}|{at.date().isoformat()}"
        e = cal.setdefault(key, {"kind": kind, "at": at.isoformat(), "guardian": name, "market_id": mid})
        e["market_id"] = mid
    CAL.write_text(json.dumps(dict(sorted(cal.items())), indent=1, ensure_ascii=False) + "\n")
    return cal


def in_window(cal: dict, t: dt.datetime) -> dict | None:
    for e in cal.values():
        at = parse_ts(e["at"])
        if at and at - dt.timedelta(minutes=WINDOW_BEFORE_MIN) <= t <= at + dt.timedelta(minutes=WINDOW_AFTER_MIN):
            return e
    return None


# ── ticks ───────────────────────────────────────────────────────────────────────────────────────

def tick() -> dict:
    state = load_json(PILOT / "guardian_state.json", {"guardians": []})
    rows = {r["name"]: r["market_id"] for r in state["guardians"] if r.get("status") in ("OPEN", "ENDING_SOON", "ROLLED")}
    got = markets(list(rows.values()))
    row = {"at": now_utc().isoformat(timespec="seconds"),
           "p": {n: yes(got[m]) for n, m in rows.items() if m in got and yes(got[m]) is not None},
           "mid": rows}
    with TICKS.open("a") as f:
        f.write(json.dumps(row) + "\n")
    return row


def load_ticks(since: dt.datetime) -> list[dict]:
    out = []
    if TICKS.exists():
        for line in TICKS.read_text().splitlines():
            try:
                r = json.loads(line)
            except Exception:
                continue
            if (parse_ts(r["at"]) or since) >= since:
                out.append(r)
    return out


# ── printed values + reactions ──────────────────────────────────────────────────────────────────

def printed(e: dict) -> str | None:
    """Winning leg of the guardian's event once it has settled (cached in the calendar entry)."""
    if e.get("printed"):
        return e["printed"]
    m = markets([e["market_id"]], closed=True).get(e["market_id"])
    if not m or not m.get("events"):
        return None
    ev = get(f"/events?slug={urllib.parse.quote(m['events'][0]['slug'])}")
    ev = ev[0] if isinstance(ev, list) and ev else ev
    legs = ev.get("markets", []) if isinstance(ev, dict) else []
    if not legs or not all(l.get("closed") for l in legs):
        return None
    win = [l.get("groupItemTitle") for l in legs if (yes(l) or 0) > 0.5]
    e["printed"] = f"{ev.get('title')}: {', '.join(win) or '?'}"
    return e["printed"]


def drill_detail(at: dt.datetime) -> tuple[list[str], list[tuple[str, float]]]:
    """cpi_day.py's graded slate for that date (all four ladders + its pre/post Fed snaps)."""
    p = BOT / "drill" / "cpi" / f"{at.date().isoformat()}.json"
    plan = load_json(p, None)
    if not plan:
        return [], []
    names = {"cpi_mom": "headline m/m", "cpi_yoy": "headline y/y", "core_mom": "core m/m", "core_yoy": "core y/y"}
    lad = [f"{names.get(k, k)} printed {','.join(v['winner'])} (the market had given that exact outcome a "
           f"{v['pre_prob_of_winner']:.0%} chance)"
           for k, v in ((plan.get("graded") or {}).get("ladders") or {}).items() if v.get("pre_prob_of_winner") is not None]
    graded = (plan.get("graded") or {}).get("ladders") or {}
    missed = [k for k, v in graded.items()
              if v.get("winner") and max(plan["ladders"].get(k, []), key=lambda r: r.get("yes") or 0,
                                         default={}).get("bucket") not in v["winner"]]
    if graded:
        lad.append(f"VERDICT: the market's favourite outcome was WRONG on {len(missed)} of {len(graded)} ladders"
                   + (" — a surprise versus the market, NOT 'as expected'" if missed else " — in line with the market"))
    snaps = [(s["at"], s["fed_oct_hold"]) for s in plan.get("snaps", []) if "fed_oct_hold" in s]
    return lad, snaps


def retrace(p0: float, peak: float, now: float) -> str:
    move = peak - p0
    if abs(move) < 0.02:
        return "no real reaction"
    kept = (now - p0) / move
    return ("the move fully reversed" if kept <= 0.15 else "most of the move reversed" if kept <= 0.5
            else "the move mostly held")


def reaction(e: dict, ticks: list[dict]) -> list[str]:
    at = parse_ts(e["at"])
    lines = []
    pre_t, post_t = at - dt.timedelta(minutes=WINDOW_BEFORE_MIN + 90), at + dt.timedelta(hours=6)
    for name, label in REACTORS.items():
        series = [(parse_ts(r["at"]), r["p"][name], r["mid"].get(name)) for r in ticks if name in r.get("p", {})]
        pre = [s for s in series if pre_t <= s[0] <= at]
        post = [s for s in series if at < s[0] <= post_t and (not pre or s[2] == pre[-1][2])]
        if not pre or not post:
            continue
        p0 = pre[-1][1]
        peak = max(post, key=lambda s: abs(s[1] - p0))
        last = series[-1] if series[-1][2] == pre[-1][2] else post[-1]
        lines.append(f"{label}: {p0:.1%} just before; biggest move {(peak[1] - p0) * 100:+.1f}pt to {peak[1]:.1%} "
                     f"at {peak[0].astimezone(ET):%H:%M} ET; now {last[1]:.1%} ({retrace(p0, peak[1], last[1])})")
    return lines


def brief(cal: dict) -> str:
    t = now_utc()
    ticks = load_ticks(t - dt.timedelta(days=RECENT_DAYS + 1))
    latest = ticks[-1]["p"] if ticks else {}
    labels = {r["name"]: r.get("label", r["name"])
              for r in load_json(PILOT / "guardian_state.json", {"guardians": []})["guardians"]}
    recent, upcoming = [], []
    for key, e in sorted(cal.items(), key=lambda kv: kv[1]["at"]):
        at = parse_ts(e["at"])
        if at <= t and at > t - dt.timedelta(days=RECENT_DAYS):
            item = {"kind": e["kind"], "at": e["at"]}
            try:
                item["printed"] = printed(e)
            except Exception as ex:
                item["printed"] = None
                item["printed_err"] = type(ex).__name__
            lad, snaps = drill_detail(at.astimezone(ET)) if e["kind"] == "CPI" else ([], [])
            item["ladders"] = lad
            rx = reaction(e, ticks)
            if not rx and snaps:      # pre-tape events: fall back to cpi_day's own snaps
                pre = [s for s in snaps if parse_ts(s[0]) <= at]
                post = [s for s in snaps if parse_ts(s[0]) > at]
                if pre and post:
                    p0 = pre[0][1] if len(pre) == 1 else pre[-1][1]
                    pk = max(post, key=lambda s: abs(s[1] - p0))
                    now_p = latest.get("cb_fed_next_hold_mkt")
                    rx = [f"Fed next-meeting hold: {p0:.1%} just before; biggest move {(pk[1] - p0) * 100:+.1f}pt to "
                          f"{pk[1]:.1%} at {parse_ts(pk[0]).astimezone(ET):%H:%M} ET"
                          + (f"; now {now_p:.1%} ({retrace(p0, pk[1], now_p)})" if now_p is not None else "")]
            item["reaction"] = rx
            recent.append(item)
        elif t < at <= t + dt.timedelta(days=UPCOMING_DAYS):
            g = e["guardian"]
            item = {"kind": e["kind"], "at": e["at"]}
            if g in latest:
                item["odds"] = f"{labels.get(g, g)} {latest[g]:.0%}"
            upcoming.append(item)
    CAL.write_text(json.dumps(dict(sorted(cal.items())), indent=1, ensure_ascii=False) + "\n")
    data = {"at": t.isoformat(timespec="seconds"), "recent": recent, "upcoming": upcoming,
            "ticks_24h": sum(1 for r in ticks if parse_ts(r["at"]) > t - dt.timedelta(days=1))}
    OUT_JSON.write_text(json.dumps(data, indent=1, ensure_ascii=False) + "\n")

    L = [f"RELEASE TAPE — {t.astimezone(ET):%Y-%m-%d %H:%M} ET  (dates from Polymarket market end dates)"]
    L.append(f"ALREADY RELEASED (last {RECENT_DAYS}d):")
    for r in recent:
        ref = (r.get("printed") or "").split(" ")[0] if r.get("printed") else ""
        L.append(f"  {r['kind']}{f' for {ref}' if ref and ref[0].isupper() else ''} — released "
                 f"{parse_ts(r['at']).astimezone(ET):%a %b %d %H:%M} ET")
        if r["ladders"]:
            L.append("    printed: " + " · ".join(x for x in r["ladders"] if not x.startswith("VERDICT")))
            L += [f"    {x}" for x in r["ladders"] if x.startswith("VERDICT")]
        elif r.get("printed"):
            L.append(f"    printed: {r['printed']}")
        else:
            L.append("    printed: market not settled yet")
        L += [f"    reaction: {x}" for x in r["reaction"]] or ["    reaction: no ticks around the release"]
    if not recent:
        L.append("  (none)")
    L.append(f"SCHEDULED NEXT ({UPCOMING_DAYS}d):")
    for u in upcoming:
        L.append(f"  {parse_ts(u['at']).astimezone(ET):%a %b %d %H:%M} ET  {u['kind']}" + (f"  — {u['odds']}" if u.get("odds") else ""))
    if not upcoming:
        L.append("  (none in window)")
    txt = "\n".join(L) + "\n"
    OUT_TXT.write_text(txt)
    return txt


def main() -> int:
    ap = argparse.ArgumentParser(description="macro release calendar + reaction tape")
    ap.add_argument("cmd", choices=["run", "brief"], help="run = tick if due + brief; brief = brief only")
    ap.add_argument("--force", action="store_true", help="tick even outside a window / off the hour")
    a = ap.parse_args()
    cal = update_calendar()
    t = now_utc()
    if a.cmd == "run":
        ev = in_window(cal, t)
        if a.force or ev or t.minute < 5:
            r = tick()
            print(f"{t:%FT%TZ} [TAPE] tick {len(r['p'])} prices" + (f" (window: {ev['kind']})" if ev else ""))
        elif not ev:
            return 0      # off-window, off-hour: nothing to do (cheap 5-min wakeups)
    txt = brief(cal)
    if a.cmd == "brief" or a.force:
        print(txt, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
