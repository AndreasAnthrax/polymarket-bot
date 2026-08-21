#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Tiny loader for the Polymarket observer config (config/{watchlist,sources,
#   discord_routes}.yaml). Single source of truth so the bot's briefs and the REFLEX organ read
#   one categorized market list. Read-only.
# @jarvis-warning: Config only — no network, no trades. Mirrors the market-observer skill pattern.
# @jarvis-verify: python3 ~/code/polymarket-bot/pmconfig.py --list
"""Polymarket observer config loader.

  from pmconfig import load_watchlist, markets_in, all_markets, categories, route

  load_watchlist() -> dict (the parsed watchlist.yaml)
  categories()     -> list[str]
  markets_in(cat)  -> list[{market_id, slug, name}]
  all_markets()    -> list[{market_id, slug, name, category}]
  load_sources()   -> dict ; load_routes() -> dict
  route(kind)      -> {"channels": [ids], "dry_run": bool}
"""
from __future__ import annotations

import os
from pathlib import Path

import yaml  # pyyaml 6.x present on the bot python

CONFIG_DIR = Path(os.environ.get("POLYMARKET_BOT_DIR", Path.home() / "code" / "polymarket-bot")) / "config"


def _load(name: str) -> dict:
    p = CONFIG_DIR / name
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text()) or {}


def load_watchlist() -> dict:
    return _load("watchlist.yaml")


def load_sources() -> dict:
    return _load("sources.yaml")


def load_routes() -> dict:
    return _load("discord_routes.yaml")


def categories() -> list[str]:
    return list((load_watchlist().get("categories") or {}).keys())


def markets_in(category: str) -> list[dict]:
    cats = load_watchlist().get("categories") or {}
    return list((cats.get(category) or {}).get("markets") or [])


def all_markets() -> list[dict]:
    out = []
    cats = load_watchlist().get("categories") or {}
    for cat, body in cats.items():
        for m in (body or {}).get("markets") or []:
            out.append({**m, "category": cat})
    return out


def route(kind: str) -> dict:
    r = load_routes()
    defaults = r.get("defaults") or {}
    channels_map = r.get("channels") or {}
    names = (r.get("routes") or {}).get(kind) or []
    ids = [channels_map.get(n, n) for n in names]
    return {"channels": ids, "dry_run": bool(defaults.get("dry_run", True))}


def _main(argv: list[str]) -> int:
    import argparse
    ap = argparse.ArgumentParser(description="Polymarket observer config")
    ap.add_argument("--list", action="store_true", help="list categories + market counts")
    ap.add_argument("--markets", metavar="CATEGORY", help="list markets in a category")
    args = ap.parse_args(argv)
    wl = load_watchlist()
    cats = wl.get("categories") or {}
    if args.markets:
        for m in markets_in(args.markets):
            print(f"  {m.get('market_id'):>8}  {m.get('name')}")
        return 0
    # default + --list: a quick overview
    total = 0
    print("Polymarket watchlist categories:")
    for cat, body in cats.items():
        n = len((body or {}).get("markets") or [])
        total += n
        dyn = "  (dynamic — discovered at run time)" if (body or {}).get("dynamic") else ""
        print(f"  {cat:18} {n:>3} markets  — {(body or {}).get('desc','')}{dyn}")
    print(f"\n  total static markets: {total}")
    routes = load_routes().get("routes") or {}
    print(f"  routes configured: {', '.join(routes)}")
    print(f"  dry_run default: {route('digest')['dry_run']}")
    return 0


if __name__ == "__main__":
    import sys
    raise SystemExit(_main(sys.argv[1:]))
