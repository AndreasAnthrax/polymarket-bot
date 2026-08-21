#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Regenerate the polymarket_* watch entries in the REFLEX PILOT WATCH
#   watchlist.json FROM config/watchlist.yaml, so the bot's config is the single source of truth
#   for what the REFLEX organ watches. Preserves all non-polymarket watches untouched.
# @jarvis-warning: Writes ~/.openclaw/workspace/pilot/watch/watchlist.json (PILOT config only — no
#   trades, no market traffic). Use --dry-run to preview the diff. Names keep the "polymarket_"
#   prefix so the REFLEX `polymarket-moves` lane (match_watches:[polymarket]) still catches them.
# @jarvis-verify: python3 ~/code/polymarket-bot/sync_reflex_watchlist.py --dry-run
"""Sync config/watchlist.yaml → REFLEX watchlist.json (polymarket_* entries only)."""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import pmconfig

REFLEX_WL = Path.home() / ".openclaw" / "workspace" / "pilot" / "watch" / "watchlist.json"
BUCKET = 0.05
MIN_INTERVAL = 1800


def _name(slug: str, market_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (slug or market_id).lower()).strip("_")
    base = re.sub(r"^will_", "", base)[:40].strip("_")
    return "polymarket_" + (base or market_id)


def build_entries() -> list[dict]:
    entries, seen = [], set()
    for m in pmconfig.all_markets():
        mid = str(m.get("market_id") or "")
        if not mid or mid in seen:
            continue
        seen.add(mid)
        slug = m.get("slug") or ""
        nm = _name(slug, mid)
        entries.append({
            "name": nm, "source": "polymarket", "market_id": mid,
            "url": f"https://polymarket.com/event/{slug}" if slug else "",
            "bucket": BUCKET, "min_interval_sec": MIN_INTERVAL, "enabled": True,
        })
    return entries


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync config watchlist → REFLEX watchlist.json")
    ap.add_argument("--dry-run", action="store_true", help="show the diff, write nothing")
    args = ap.parse_args()

    wl = json.loads(REFLEX_WL.read_text())
    watches = wl.get("watches", [])
    kept = [w for w in watches if w.get("source") != "polymarket"]
    old_pm = [w for w in watches if w.get("source") == "polymarket"]
    new_pm = build_entries()

    old_ids = {w.get("market_id") for w in old_pm}
    new_ids = {w.get("market_id") for w in new_pm}
    added = sorted(new_ids - old_ids)
    removed = sorted(old_ids - new_ids)

    print(f"config markets: {len(new_pm)} | REFLEX had: {len(old_pm)} polymarket watches")
    print(f"  + add:    {added or '(none)'}")
    print(f"  - remove: {removed or '(none)'}")

    if args.dry_run:
        print("\n[dry-run] no file written.")
        return 0

    wl["watches"] = kept + new_pm
    REFLEX_WL.write_text(json.dumps(wl, indent=2) + "\n")
    print(f"\nwrote {REFLEX_WL} ({len(new_pm)} polymarket watches, {len(kept)} others preserved)")
    print("note: new markets need a `pilot_watch.py --poll-once --name <n>` to seed a baseline.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
