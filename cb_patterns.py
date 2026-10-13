#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: CENTRAL-BANK / POWERS PATTERN ROLLUPS — daily/weekly/monthly/yearly views over
#   what the macro reflex collects. Maintains its own daily rollup ledger (cb_events_daily.jsonl,
#   one idempotent row per day: events-per-watch from artifact filename timestamps, guardian
#   prices from snapshots, docs analyzed) because reflex artifacts are pruned after 14 days —
#   long-horizon patterns only exist if we bank a daily summary. Writes cb_patterns_brief.txt:
#   DAILY always; WEEKLY on Mondays; MONTHLY on the 1st; YEARLY a labeled stub until 12 months
#   accrue. Ends with a [CBPAT] machine line for the digest + PolyDesk.
# @jarvis-why: "central banks tell a lot about economies" — but only across time. Release
#   cadence shifts, guardian price drift, and doc flow are patterns no single hourly card shows.
#   The >72h stale-guardian warning doubles as the deterministic monthly-roll reminder for
#   pw_oil_wti_mkt (its market ends each month).
# @jarvis-warning: READ-ONLY over the reflex dirs; writes only its own ledger + brief in the bot
#   dir. Descriptive — declares no edges, suggests no trades. Patterns need data: sections
#   honestly report "accruing" until the ledger has enough history.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/cb_patterns.py --force-weekly --force-monthly && head -30 ~/code/polymarket-bot/cb_patterns_brief.txt

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
REFLEX = Path.home() / ".openclaw" / "reflexes" / "macro" / "pilot"
ROLLUP = BOT / "cb_events_daily.jsonl"
DOC_LEDGER = BOT / "cb_doc_ledger.jsonl"
BRIEF = BOT / "cb_patterns_brief.txt"

POWER_MAP = [
    ("cb_fed", "US/Fed"), ("cb_boe", "UK"), ("cb_boj", "Japan"), ("macro_ecb", "Eurozone"),
    ("pw_iran", "Iran"), ("pw_russia", "Russia"), ("pw_mexico", "Mexico"),
    ("pw_china", "China"), ("pw_uae", "UAE"), ("pw_opec", "OPEC/oil"),
    ("macro_", "US data"),
]

GUARDIAN_LABELS = {
    # cb_fed_july_nochange retired 2026-08-16 (market 1654958 closed 2026-07-29, resolved
    # YES, price pinned 1.00 for 24d). No Oct/Nov/Dec per-meeting Fed market is listed yet,
    # so the slot rolled to the 2026 rate-hike question instead of a later meeting.
    "cb_fed_july_nochange": "Fed Jul no-chg (retired)",
    # 2026-10-13: cb_fed_hike_2026_mkt / cb_fed_sept_nochange retired (settled, pinned 26d); labels
    # now live on the watch itself ("label") and guardian_roll.py keeps them current on roll.
    "cb_fed_hike_2026_mkt": "Fed hike 2026 (retired)", "cb_fed_sept_nochange": "Fed Sep (retired)",
    "pw_iran_invade_mkt": "US-Iran invade", "pw_russia_peace_mkt": "Rus-Ukr peace",
    "pw_china_taiwan_mkt": "Taiwan clash", "pw_oil_wti_mkt": "WTI $90",
}


def power_of(watch: str) -> str:
    for prefix, power in POWER_MAP:
        if watch.startswith(prefix):
            return power
    return "other"


def is_guardian(name: str) -> bool:
    return "nochange" in name or name.endswith("_mkt")


def label_of(name: str) -> str:
    return (LIVE or {}).get(name) or GUARDIAN_LABELS.get(name, name)


# 2026-10-13: guardian_roll.py (hourly, inside run_reflex.sh) records which guardians point at a
# LIVE market. Only those are read: a removed watch leaves its snapshot file behind, and a settled
# market sits pinned at 0/1 — both were being reported (and fed to the analyst) as live odds.
# None = state file missing → fall back to the filename heuristic rather than going blind.
sys.path.insert(0, str(BOT))
try:
    from guardian_roll import live_guardian_rows, live_guardians
    LIVE, LIVE_ROWS = live_guardians(REFLEX), live_guardian_rows(REFLEX)
except Exception:
    LIVE = LIVE_ROWS = None


def read_jsonl(p: Path) -> list[dict]:
    if not p.exists():
        return []
    return [json.loads(l) for l in p.read_text().splitlines() if l.strip()]


# ------------------------------------------------------------------ collection

def events_by_watch(day: dt.date) -> dict[str, int]:
    """Artifact filenames = the event log (…_{YYYYMMDD}_{HHMMSS}.md), 14-day retention."""
    counts: dict[str, int] = {}
    art_dir = REFLEX / "artifacts"
    stamp = day.strftime("%Y%m%d")
    for p in art_dir.glob(f"*_{stamp}_*.md") if art_dir.exists() else []:
        watch = re.sub(r"_\d{8}_\d{6}\.md$", "", p.name)
        counts[watch] = counts.get(watch, 0) + 1
    return counts


def guardian_prices() -> dict[str, tuple[float, str]]:
    """name -> (price, updated_iso) from live snapshots."""
    out: dict[str, tuple[float, str]] = {}
    snap_dir = REFLEX / "snapshots"
    for p in snap_dir.glob("*.json") if snap_dir.exists() else []:
        try:
            snap = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        name = snap.get("name", p.stem)
        if not is_guardian(name) or (LIVE is not None and name not in LIVE):
            continue
        try:
            out[name] = (float(snap.get("value")), snap.get("updated", ""))
        except (TypeError, ValueError):
            continue
    return out


def docs_on(day: dt.date) -> int:
    return sum(1 for row in read_jsonl(DOC_LEDGER) if (row.get("ts") or "").startswith(day.isoformat()))


def bank_today(day: dt.date) -> dict:
    guardians = {k: v[0] for k, v in guardian_prices().items()}
    return {"date": day.isoformat(), "events": events_by_watch(day),
            "guardians": guardians, "docs": docs_on(day)}


def upsert_rollup(row: dict) -> list[dict]:
    rows = [r for r in read_jsonl(ROLLUP) if r.get("date") != row["date"]]
    rows.append(row)
    rows.sort(key=lambda r: r.get("date", ""))
    ROLLUP.write_text("".join(json.dumps(r) + "\n" for r in rows))
    return rows


# ------------------------------------------------------------------ sections

def fmt_events(events: dict[str, int]) -> list[str]:
    by_power: dict[str, int] = {}
    for watch, n in events.items():
        by_power[power_of(watch)] = by_power.get(power_of(watch), 0) + n
    return [f"    {power:>10}: {n}" for power, n in
            sorted(by_power.items(), key=lambda kv: -kv[1])]


def daily_section(rows: list[dict], today_row: dict, now: dt.datetime) -> tuple[list[str], dict]:
    out = ["── DAILY ──"]
    events = today_row["events"]
    total = sum(events.values())
    out.append(f"  events today: {total}" + (" (quiet)" if total == 0 else ""))
    out += fmt_events(events)

    prev = next((r for r in reversed(rows[:-1]) if r["date"] < today_row["date"]), None)
    out.append("  guardians (price, Δ1d):")
    top_move, top_delta = "none", 0.0
    stale = 0
    live = guardian_prices()
    for name, (price, updated) in sorted(live.items()):
        prev_price = (prev or {}).get("guardians", {}).get(name)
        # a roll swaps the underlying market — yesterday's price is a different question, not a move
        rolled_at = ((LIVE_ROWS or {}).get(name) or {}).get("rolled_at") or ""
        rolled = bool(prev and rolled_at[:10] > prev["date"])
        delta = price - prev_price if prev_price is not None and not rolled else None
        delta_str = f"{delta:+.2f}" if delta is not None else (" roll" if rolled else "  new")
        if delta is not None and abs(delta) > abs(top_delta):
            top_move, top_delta = name, delta
        age_h = None
        try:
            age_h = (now - dt.datetime.fromisoformat(updated)).total_seconds() / 3600
        except ValueError:
            pass
        # 2026-08-16: the old rule was `age_h > 72 -> STALE`. Snapshots are only rewritten
        # when the price moves a full 0.02 bucket, so ANY market holding a price for 3 days
        # tripped it. On 2026-08-15 that flagged pw_russia_peace_mkt (live, end 2026-12-31,
        # drifting 0.64->0.56 across the window) while giving pw_oil_wti_mkt — genuinely
        # closed since 2026-07-23 — exactly the same warning. Same signal for both states is
        # no signal. Resolved markets are distinguishable: they sit pinned at 0.00/1.00 and
        # they stay pinned. Split the two so a roll reminder means something.
        flag = ""
        pinned = price <= 0.005 or price >= 0.995
        if age_h is not None and age_h > 72 and pinned:
            stale += 1
            flag = f"  ⚠️ RESOLVED? pinned {price:.2f} for {age_h / 24:.0f}d — roll market_id"
        elif age_h is not None and age_h > 240:
            stale += 1
            flag = f"  ⚠️ no move in {age_h / 24:.0f}d — check market is still open"
        out.append(f"    {label_of(name):>17}: {price:.2f}  {delta_str}{flag}")
    out.append(f"  docs analyzed today: {today_row['docs']}")
    meta = {"top": top_move, "top_delta": top_delta, "stale": stale, "events": total}
    return out, meta


def weekly_section(rows: list[dict], today: dt.date) -> list[str]:
    out = ["", "── WEEKLY (Mondays) ──"]
    week_ago, two_weeks = today - dt.timedelta(days=7), today - dt.timedelta(days=14)
    this_week = [r for r in rows if week_ago.isoformat() <= r["date"] <= today.isoformat()]
    prior_week = [r for r in rows if two_weeks.isoformat() <= r["date"] < week_ago.isoformat()]
    if not this_week:
        return out + ["  accruing — no rollup rows this week yet"]

    def power_totals(rs: list[dict]) -> dict[str, int]:
        totals: dict[str, int] = {}
        for r in rs:
            for w, n in r.get("events", {}).items():
                totals[power_of(w)] = totals.get(power_of(w), 0) + n
        return totals

    tw, pw_ = power_totals(this_week), power_totals(prior_week)
    for power in sorted(set(tw) | set(pw_), key=lambda p: -(tw.get(p, 0))):
        out.append(f"    {power:>10}: {tw.get(power, 0):>3} this wk vs {pw_.get(power, 0):>3} prior")
    # biggest 7d guardian move
    firsts, lasts = (this_week[0].get("guardians", {}) or {}), (this_week[-1].get("guardians", {}) or {})
    moves = [(name, lasts[name] - firsts[name]) for name in lasts if name in firsts]
    if moves:
        name, move = max(moves, key=lambda kv: abs(kv[1]))
        out.append(f"  biggest 7d guardian move: {label_of(name)} {move:+.2f}")
    return out


def monthly_section(rows: list[dict], today: dt.date) -> list[str]:
    out = ["", "── MONTHLY (1st) ──"]
    first_this = today.replace(day=1)
    prev_month_end = first_this - dt.timedelta(days=1)
    prev_month_start = prev_month_end.replace(day=1)
    month_rows = [r for r in rows
                  if prev_month_start.isoformat() <= r["date"] <= prev_month_end.isoformat()]
    if not month_rows:
        return out + [f"  accruing — no rollup rows for {prev_month_start.strftime('%Y-%m')} yet"]
    days = len(month_rows)
    out.append(f"  {prev_month_start.strftime('%Y-%m')} — cadence (events/day over {days} logged day(s)):")
    totals: dict[str, int] = {}
    for r in month_rows:
        for w, n in r.get("events", {}).items():
            totals[power_of(w)] = totals.get(power_of(w), 0) + n
    for power, n in sorted(totals.items(), key=lambda kv: -kv[1]):
        out.append(f"    {power:>10}: {n / days:.1f}/day")
    firsts, lasts = month_rows[0].get("guardians", {}), month_rows[-1].get("guardians", {})
    for name in sorted(set(firsts) & set(lasts)):
        out.append(f"    drift {label_of(name)}: "
                   f"{firsts[name]:.2f} → {lasts[name]:.2f}")
    out.append(f"  docs analyzed: {sum(r.get('docs', 0) for r in month_rows)}")
    return out


# ------------------------------------------------------------------ main

def main() -> int:
    ap = argparse.ArgumentParser(description="CB/powers pattern rollups")
    ap.add_argument("--force-weekly", action="store_true")
    ap.add_argument("--force-monthly", action="store_true")
    a = ap.parse_args()

    now = dt.datetime.now()
    today = now.date()
    rows = upsert_rollup(bank_today(today))

    out = [f"🏛️ CB/POWERS PATTERNS — {today}",
           "  (descriptive rollups; edges are declared by trials.py, never here)", ""]
    daily, meta = daily_section(rows, rows[-1], now)
    out += daily
    sections = ["daily"]
    if today.weekday() == 0 or a.force_weekly:
        out += weekly_section(rows, today)
        sections.append("weekly")
    if today.day == 1 or a.force_monthly:
        out += monthly_section(rows, today)
        sections.append("monthly")
    first = rows[0]["date"] if rows else today.isoformat()
    months = (today.year - int(first[:4])) * 12 + today.month - int(first[5:7])
    out += ["", f"── YEARLY ── {'accruing: ' + str(months) + '/12 months of rollups banked' if months < 12 else 'eligible'}"
            + f" (ledger since {first})"]

    powers = len({power_of(w) for w in rows[-1]["events"]})
    top_watch = max(rows[-1]["events"].items(), key=lambda kv: kv[1])[0] if rows[-1]["events"] else "none"
    gmove = f"{meta['top']}:{meta['top_delta']:+.2f}" if meta["top"] != "none" else "none"
    out += ["", f"[CBPAT] date={today} events={meta['events']} powers={powers} "
            f"top={top_watch} gmove={gmove} docs={rows[-1]['docs']} "
            f"stale={meta['stale']} sections={','.join(sections)}"]

    text = "\n".join(out)
    print(text)
    BRIEF.write_text(text + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
