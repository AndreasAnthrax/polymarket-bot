#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Forward visibility on the desk's SAMPLE SUPPLY. Every lane here dies of small n —
#   NO-carry needs ~82 more resolved events, calibration has ~300 open rows, the weekly backfill's
#   reach collapsed in June. Nothing on the desk could answer "when does new evidence actually
#   arrive?" This queries gamma for upcoming resolutions (liquidity-floored, sports-classified,
#   theme-tagged) and writes a calendar of what resolves in the next 7/14/30 days.
# @jarvis-why: The Evidence screen (PolyDesk, 2026-08-17) shows how fast each hypothesis family is
#   accruing. This is the other half — where the next observations come from. Accrual rate plus
#   forward supply is what turns "82 more events" into a date instead of a vibe.
# @jarvis-warning: READ-ONLY. Public gamma endpoint, GET only, same UA discipline as
#   pmxt_readonly_scan.py. No wallet, no orders, no market traffic beyond metadata reads.
#   Sports markets are COUNTED but flagged: the desk blacklists sports/negRisk for arb, and
#   same-day sports micro-markets would otherwise swamp every bucket.
# @jarvis-verify: python3 ~/code/polymarket-bot/resolution_calendar.py && cat ~/code/polymarket-bot/resolution_calendar.txt
"""Upcoming-resolution calendar — the desk's n pipeline."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BOT = Path.home() / "code" / "polymarket-bot"
OUT_JSON = BOT / "resolution_calendar.json"
OUT_TEXT = BOT / "resolution_calendar.txt"
GAMMA = "https://gamma-api.polymarket.com/markets"
UA = {"User-Agent": "polymarket-observer/1.0 (resolution-calendar)", "Accept": "application/json"}

# Reuses pmxt_readonly_scan.py's vocabulary so themes mean the same thing across the desk.
THEMES = {
    "trump_politics": ["trump", "vance", "newsom", "aoc", "election", "president", "fed chair"],
    "iran_war": ["iran", "hormuz", "strike", "invasion", "ceasefire"],
    "russia_ukraine": ["russia", "ukraine", "putin", "zelensky", "peace"],
    "china_taiwan": ["china", "taiwan", "xi jinping"],
    "oil_energy": ["oil", "wti", "opec", "gas", "energy", "crude"],
    "central_banks": ["fed", "fomc", "interest rate", "rate cut", "rate hike", "cpi", "inflation"],
    "world_economies": ["gdp", "recession", "tariff", "unemployment", "jobs", "treasury", "economy"],
    "gold_metals": ["gold", "silver"],
    "crypto": ["bitcoin", "btc", "ethereum", "eth", "solana", "crypto"],
}

# Same-day sports micro-markets dominate any endDate-ordered query. They are not evidence for the
# lanes that are starved (NO-carry wants >= 21d lifetimes), so they are flagged, not silently kept.
SPORTS_MARKERS = [
    "vs.", "o/u", "exact score", "spread:", "moneyline", "both teams to score",
    "leading at halftime", "1st half", "2nd half", "to win the", ": draw",
]
SPORTS_LEAGUES = ["nba", "nfl", "mlb", "nhl", "kbo", "epl", "uefa", "fifa", "ncaa", "atp", "wta"]


def fetch(params: dict[str, Any], timeout: int = 25) -> list[dict]:
    url = GAMMA + "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8", "replace"))
    return data if isinstance(data, list) else []


def parse_dt(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        return dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None


def is_sports(question: str) -> bool:
    q = question.lower()
    if any(marker in q for marker in SPORTS_MARKERS):
        return True
    return any(f" {league} " in f" {q} " or q.startswith(f"{league}:") for league in SPORTS_LEAGUES)


def theme_of(question: str) -> str:
    q = question.lower()
    for theme, words in THEMES.items():
        if any(word in q for word in words):
            return theme
    return "other"


WINDOWS = ((0, 7), (8, 14), (15, 30))


def collect_window(lo: int, hi: int, min_liquidity: float, max_pages: int, page_size: int,
                   now: dt.datetime, seen: set[str]) -> list[dict]:
    """Fetch one [lo, hi]-day window via gamma's end_date_min/max bounds.

    Windows are fetched SEPARATELY rather than by paging one endDate-ascending list. Same-day
    sports micro-markets are enormous in volume — a first pass returned 751 rows that were all
    inside 7 days, so days 8-30 never got sampled at all and read as "nothing resolving". Bounding
    each window gives every bucket its own page budget.
    """
    start_at = now + dt.timedelta(days=lo)
    end_at = now + dt.timedelta(days=hi, hours=23, minutes=59)
    out: list[dict] = []
    for page in range(max_pages):
        try:
            rows = fetch({
                "closed": "false",
                "limit": str(page_size),
                "offset": str(page * page_size),
                "order": "endDate",
                "ascending": "true",
                "liquidity_num_min": str(int(min_liquidity)),
                "end_date_min": start_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
                "end_date_max": end_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
            })
        except Exception as exc:                      # network/API wobble: keep what we have
            print(f"  {lo}-{hi}d page {page}: fetch failed ({type(exc).__name__}: {exc})")
            break
        if not rows:
            break
        for m in rows:
            end = parse_dt(m.get("endDate"))
            mid = str(m.get("id") or "")
            if not end or not mid or mid in seen:
                continue
            seen.add(mid)
            question = (m.get("question") or "").strip()
            start = parse_dt(m.get("startDate")) or parse_dt(m.get("createdAt"))
            out.append({
                "id": mid,
                "slug": m.get("slug") or "",
                "question": question,
                "liquidity": round(float(m.get("liquidityNum") or 0), 2),
                "volume": round(float(m.get("volumeNum") or 0), 2),
                "end_date": m.get("endDate"),
                "days_to_resolution": max(0, (end - now).days),
                # NO-carry's regime is markets that lived >= 21d; lifetime is how we spot them.
                "lifetime_days": (end - start).days if start else None,
                "sports": is_sports(question),
                "theme": theme_of(question),
            })
        if len(rows) < page_size:
            break
        time.sleep(0.4)                               # be polite to a public endpoint
    return out


def collect(days: int, min_liquidity: float, max_pages: int, page_size: int,
            now: dt.datetime) -> list[dict]:
    out: list[dict] = []
    seen: set[str] = set()
    for lo, hi in WINDOWS:
        if lo > days:
            break
        got = collect_window(lo, min(hi, days), min_liquidity, max_pages, page_size, now, seen)
        print(f"  window {lo}-{min(hi, days)}d: {len(got)} market(s)")
        out.extend(got)
    out.sort(key=lambda r: (r["days_to_resolution"], -r["liquidity"]))
    return out


def bucket(rows: list[dict], lo: int, hi: int) -> list[dict]:
    return [r for r in rows if lo <= r["days_to_resolution"] <= hi]


def summarize(rows: list[dict], now: dt.datetime, params: dict[str, Any]) -> dict[str, Any]:
    usable = [r for r in rows if not r["sports"]]
    long_lived = [r for r in usable if (r["lifetime_days"] or 0) >= 21]

    buckets = {}
    for label, (lo, hi) in {"d0_7": (0, 7), "d8_14": (8, 14), "d15_30": (15, 30)}.items():
        b_all, b_use, b_long = bucket(rows, lo, hi), bucket(usable, lo, hi), bucket(long_lived, lo, hi)
        buckets[label] = {
            "total": len(b_all),
            "non_sports": len(b_use),
            "long_lived_21d": len(b_long),
            "liquidity": round(sum(r["liquidity"] for r in b_use), 2),
        }

    themes: dict[str, int] = {}
    for r in usable:
        themes[r["theme"]] = themes.get(r["theme"], 0) + 1

    return {
        "generated_at": now.replace(microsecond=0).isoformat(),
        "date": str(now.date()),
        "mode": "read_only_resolution_calendar",
        "params": params,
        "counts": {
            "scanned": len(rows),
            "non_sports": len(usable),
            "long_lived_21d": len(long_lived),
            "sports_excluded": len(rows) - len(usable),
        },
        "buckets": buckets,
        "themes": dict(sorted(themes.items(), key=lambda kv: -kv[1])),
        # The n pipeline the starved lanes actually draw from.
        "supply": [
            {k: r[k] for k in ("id", "slug", "question", "liquidity", "end_date",
                               "days_to_resolution", "lifetime_days", "theme")}
            for r in long_lived[:40]
        ],
    }


def render(summary: dict[str, Any]) -> str:
    counts, buckets = summary["counts"], summary["buckets"]
    lines = [
        f"RESOLUTION CALENDAR — {summary['date']}",
        "READ-ONLY. Forward supply of resolved samples — the input every starved lane waits on.",
        "",
        f"Scanned {counts['scanned']} upcoming market(s) above the liquidity floor "
        f"({counts['sports_excluded']} sports excluded → {counts['non_sports']} usable, "
        f"{counts['long_lived_21d']} long-lived >=21d).",
        "",
        f"{'window':<10}{'total':>8}{'non-sport':>11}{'>=21d life':>12}{'liquidity':>14}",
    ]
    for label, title in (("d0_7", "0-7d"), ("d8_14", "8-14d"), ("d15_30", "15-30d")):
        b = buckets[label]
        lines.append(f"{title:<10}{b['total']:>8}{b['non_sports']:>11}{b['long_lived_21d']:>12}"
                     f"{b['liquidity']:>14,.0f}")
    if summary["themes"]:
        top = ", ".join(f"{k}:{v}" for k, v in list(summary["themes"].items())[:8])
        lines += ["", f"Themes (non-sports): {top}"]
    if summary["supply"]:
        lines += ["", "Nearest long-lived resolutions (the NO-carry / calibration regime):"]
        for r in summary["supply"][:8]:
            lines.append(f"  T-{r['days_to_resolution']:<4} ${r['liquidity']:>10,.0f}  "
                         f"[{r['theme']}] {r['question'][:54]}")
    else:
        lines += ["", "No long-lived (>=21d) markets resolving in the window — sample supply is thin."]
    lines += ["", "Paper/observation only. Nothing here is a trade recommendation."]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Upcoming-resolution calendar (read-only).")
    ap.add_argument("--days", type=int, default=30, help="horizon in days (default 30)")
    ap.add_argument("--min-liquidity", type=float, default=20000.0)
    ap.add_argument("--max-pages", type=int, default=12)
    ap.add_argument("--page-size", type=int, default=100)
    ap.add_argument("--dry-run", action="store_true", help="print only; write nothing")
    args = ap.parse_args()

    now = dt.datetime.now(dt.timezone.utc)
    print(f"Resolution calendar — horizon {args.days}d, liquidity >= ${args.min_liquidity:,.0f}")
    rows = collect(args.days, args.min_liquidity, args.max_pages, args.page_size, now)
    summary = summarize(rows, now, {
        "days": args.days, "min_liquidity": args.min_liquidity,
        "max_pages": args.max_pages, "page_size": args.page_size,
    })
    text = render(summary)
    print()
    print(text)
    if not args.dry_run:
        OUT_JSON.write_text(json.dumps(summary, indent=2, sort_keys=True) + "\n")
        OUT_TEXT.write_text(text + "\n")
        print(f"\nwrote {OUT_JSON.name} + {OUT_TEXT.name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
