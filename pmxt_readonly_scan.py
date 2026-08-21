#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: PMXT-style read-only prediction-market sensor. It normalizes public Polymarket
#   market rows into theme buckets so the decision layer can see which politics/macro/geopolitical
#   markets are liquid, moving, or stale without needing hosted PMXT trading or private keys.
# @jarvis-warning: READ-ONLY. Public Gamma API only. No hosted API, no wallet, no private key, no orders.
# @jarvis-verify: python3 ~/code/polymarket-bot/pmxt_readonly_scan.py && cat ~/code/polymarket-bot/pmxt_readonly_brief.txt
from __future__ import annotations

import datetime as dt
import json
import re
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from market_data import ipv4_only

BOT = Path.home() / "code" / "polymarket-bot"
OUT = BOT / "pmxt_readonly_brief.txt"
OUT_JSON = BOT / "pmxt_readonly_snapshot.json"
LEDGER = BOT / "pmxt_readonly_ledger.jsonl"
GAMMA = "https://gamma-api.polymarket.com/markets"
UA = {"User-Agent": "polymarket-observer/1.0 (pmxt-readonly)", "Accept": "application/json"}

THEMES = {
    "trump_politics": ["trump", "vance", "newsom", "aoc", "election", "president", "fed chair"],
    "iran_war": ["iran", "hormuz", "strike", "invasion", "ceasefire"],
    "russia_ukraine": ["russia", "ukraine", "putin", "zelensky", "peace"],
    "china_taiwan": ["china", "taiwan", "xi jinping"],
    "oil_energy": ["oil", "wti", "opec", "gas", "energy", "crude"],
    "central_banks": ["fed", "fomc", "interest rate", "rate cut", "rate hike", "cpi", "inflation"],
    "world_economies": ["gdp", "recession", "tariff", "unemployment", "jobs", "treasury", "economy"],
    "gold_metals": ["gold", "silver"],
}


def get_json(url: str, params: dict[str, Any] | None = None, timeout: int = 20) -> Any:
    if params:
        url += "?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, headers=UA)
    # 2026-08-18: pinned to IPv4 — this host's IPv6 route to the upstream blackholes and
    # urllib has no happy-eyeballs fallback, so every call stalled ~60s and hung the
    # 14:15 digest (poly_digest.sh calls these with no timeout wrapper). See market_data.ipv4_only.
    with ipv4_only(), urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def parse_json(v: Any) -> Any:
    if isinstance(v, str):
        try:
            return json.loads(v)
        except Exception:
            return None
    return v


def fetch_active(pages: int = 4, per: int = 500) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for off in range(0, pages * per, per):
        try:
            rows = get_json(GAMMA, {"active": "true", "closed": "false", "limit": per, "offset": off})
        except Exception:
            break
        if not rows:
            break
        out.extend(rows)
    return out


def fnum(v: Any, default: float = 0.0) -> float:
    try:
        return float(v)
    except Exception:
        return default


def yes_price(m: dict[str, Any]) -> float | None:
    prices = parse_json(m.get("outcomePrices")) or []
    try:
        return float(prices[0]) if prices else None
    except Exception:
        return None


def normalize(m: dict[str, Any], theme: str) -> dict[str, Any]:
    p = yes_price(m)
    return {
        "theme": theme,
        "id": str(m.get("id") or ""),
        "slug": m.get("slug") or "",
        "question": m.get("question") or "",
        "yes": p,
        "one_day_change": fnum(m.get("oneDayPriceChange"), 0.0),
        "one_week_change": fnum(m.get("oneWeekPriceChange"), 0.0),
        "liquidity": fnum(m.get("liquidityNum") or m.get("liquidity"), 0.0),
        "volume_24h": fnum(m.get("volume24hr"), 0.0),
        "volume": fnum(m.get("volumeNum") or m.get("volume"), 0.0),
        "end_date": m.get("endDate") or "",
        "link": "https://polymarket.com/event/" + (m.get("slug") or ""),
    }


def theme_for(m: dict[str, Any]) -> list[str]:
    text = " ".join(str(m.get(k) or "") for k in ("question", "description", "slug")).lower()
    hits = []
    for theme, words in THEMES.items():
        if any(re.search(r"\b" + re.escape(w.lower()) + r"\b", text) for w in words):
            hits.append(theme)
    return hits


def movement_read(rows: list[dict[str, Any]]) -> list[str]:
    tags = []
    movers = [r for r in rows if abs(r["one_day_change"]) >= 0.03 and r["liquidity"] >= 10_000]
    if movers:
        top = sorted(movers, key=lambda r: abs(r["one_day_change"]), reverse=True)[0]
        tags.append(f"liquid theme mover: {top['question'][:70]} ({top['one_day_change']:+.2f}, {top['theme']})")
    deep = [r for r in rows if r["liquidity"] >= 100_000]
    if deep:
        tags.append(f"{len(deep)} watched theme market(s) have >=$100k liquidity")
    tail = [r for r in rows if r["yes"] is not None and 0.05 <= r["yes"] <= 0.25 and r["liquidity"] >= 10_000]
    if tail:
        tags.append(f"{len(tail)} liquid tail-risk market(s) in 5-25c band")
    return tags


def main() -> int:
    today = dt.date.today().isoformat()
    active = fetch_active()
    themed: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for m in active:
        for theme in theme_for(m):
            key = (str(m.get("id") or ""), theme)
            if key in seen:
                continue
            seen.add(key)
            themed.append(normalize(m, theme))

    themed.sort(key=lambda r: (abs(r["one_day_change"]), r["liquidity"]), reverse=True)
    by_theme: dict[str, list[dict[str, Any]]] = {}
    for r in themed:
        by_theme.setdefault(r["theme"], []).append(r)

    tags = movement_read(themed)
    payload = {
        "date": today,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "mode": "pmxt_style_read_only_public_gamma",
        "source_note": "PMXT-style normalized public Polymarket rows. No PMXT hosted trading, wallet, or private key.",
        "markets_scanned": len(active),
        "themes": {k: v[:15] for k, v in by_theme.items()},
        "context_tags": tags,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    with LEDGER.open("a") as f:
        f.write(json.dumps(payload, sort_keys=True) + "\n")

    lines = [
        f"PMXT READONLY SCAN - {today}",
        "READ ONLY - PMXT-style normalized prediction-market context. No hosted trading or private keys.",
        "",
        f"Markets scanned: {len(active)}",
        f"Watched theme rows: {len(themed)}",
    ]
    if tags:
        lines += ["", "Context tags:"]
        for t in tags:
            lines.append(f"  - {t}")
    lines += ["", "Themes:"]
    for theme in THEMES:
        rows = by_theme.get(theme) or []
        if not rows:
            continue
        top = sorted(rows, key=lambda r: (r["liquidity"], r["volume_24h"]), reverse=True)[0]
        px = "n/a" if top["yes"] is None else f"{top['yes']*100:.0f}%"
        lines.append(f"  - {theme}: {len(rows)} row(s); top liq {px} YES, ${top['liquidity']:,.0f} liq - {top['question'][:76]}")
    lines.append("")
    lines.append(f"[PMXT_READONLY] scanned={len(active)} themed={len(themed)} tags={len(tags)}")
    OUT.write_text("\n".join(lines) + "\n")
    print(OUT.read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
