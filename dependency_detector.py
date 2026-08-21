#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Regenerate constraints.json from Polymarket's live negRisk mutex groups. Replaces the stale Month-3 embedding+LLM detector with an exact, free, local signal.
# @jarvis-why: constraints.json was built ~April via embeddings + Claude Haiku and went stale (86/146 markets resolved). Polymarket tags mutually-exclusive market sets directly via negRisk / negRiskMarketID — exactly one outcome resolves YES — so we read mutual exclusivity instead of guessing it. No API key, no spend, deterministic.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/dependency_detector.py --dry-run && echo OK
"""
Polymarket dependency detector — negRisk edition (rebuild of Month 3).

WHAT IT DOES
  1. Pages through all active, non-closed markets on Gamma.
  2. Keeps tradeable markets (have clobTokenIds).
  3. Groups them by negRiskMarketID where negRisk is true. Each such group is a
     mutually-exclusive set: exactly one member resolves YES.
  4. For every group of >= 2 members, emits YES/YES "impossible" pairs in a
     STAR topology (member[0] paired with each other member). Union-find in
     optimizer.py reconstructs the full cluster from the star — identical result
     to all-pairs, ~8x smaller file.
  5. Writes constraints.json (schema-compatible with optimizer.load_clusters),
     backing up any existing file to .bak/<date>/constraints.json.

WHY negRisk INSTEAD OF EMBEDDINGS + LLM
  The old detector embedded questions, took cosine-similar pairs, and asked
  Claude whether they were mutually exclusive. That guessed at a fact Polymarket
  already publishes: negRisk groups ARE the mutex sets. This is exact (no false
  pairs), free (no API), and deterministic. Event grouping alone is NOT enough
  (e.g. "X before GTA VI?" markets share an event but aren't mutually exclusive)
  — only the negRisk flag means "exactly one YES".

HOW TO RUN
  python3.11 ~/code/polymarket-bot/dependency_detector.py            # write constraints.json
  python3.11 ~/code/polymarket-bot/dependency_detector.py --dry-run  # summarize, write nothing
  python3.11 ~/code/polymarket-bot/dependency_detector.py --min-volume 5000
                                                                     # only groups with a
                                                                     # member above $5k 24h vol

RE-RUN CADENCE
  Markets resolve and close over time, so constraints decay. Re-run monthly (or
  whenever optimizer coverage looks thin) to refresh against current markets.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import requests

BOT_DIR          = Path.home() / "code" / "polymarket-bot"
CONSTRAINTS_PATH = BOT_DIR / "constraints.json"
WATCHLIST_PATH   = BOT_DIR / "collector_watchlist.json"
GAMMA_URL        = "https://gamma-api.polymarket.com/markets"
PAGE_LIMIT       = 100      # Gamma's real max page size
MAX_PAGES        = 120      # safety cap (12k markets)
WATCHLIST_CAP    = 1000     # top market_ids the collector should prioritize (group-ordered by liquidity)
HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                   "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"),
    "Accept": "application/json",
}


def fetch_all_markets(session: requests.Session) -> list:
    """Page through every active, non-closed market."""
    out, offset = [], 0
    for _ in range(MAX_PAGES):
        resp = session.get(GAMMA_URL, params={
            "active": "true", "closed": "false",
            "limit": str(PAGE_LIMIT), "offset": str(offset),
        }, timeout=40)
        # Gamma returns 422 once offset passes its hard ceiling (~10k). Treat
        # that as "no more pages" rather than a fatal error.
        if resp.status_code == 422 and offset > 0:
            break
        resp.raise_for_status()
        batch = resp.json()
        if not batch:
            break
        out.extend(batch)
        offset += len(batch)
        if len(batch) < PAGE_LIMIT:
            break
    return out


def has_tokens(m: dict) -> bool:
    raw = m.get("clobTokenIds")
    if isinstance(raw, str):
        try: raw = json.loads(raw)
        except Exception: raw = []
    return isinstance(raw, list) and len(raw) >= 2 and bool(raw[0]) and bool(raw[1])


def vol24(m: dict) -> float:
    try: return float(m.get("volume24hr") or 0.0)
    except (TypeError, ValueError): return 0.0


def build_constraints(markets: list, min_volume: float) -> tuple[list, list, dict]:
    """Return (constraint_pairs, watchlist, stats).

    watchlist is a liquidity-ranked, group-contiguous list of the constraint
    markets the collector should prioritize: groups ordered by their busiest
    member, members within a group ordered by volume, flattened, capped at
    WATCHLIST_CAP. Group-contiguous so the collector's top slice covers WHOLE
    clusters rather than scattered legs.
    """
    tradeable = [m for m in markets if has_tokens(m)]
    groups: dict[str, list] = defaultdict(list)
    for m in tradeable:
        if m.get("negRisk") and m.get("negRiskMarketID"):
            groups[str(m["negRiskMarketID"])].append(m)

    # Keep groups of >=2 (optionally above the volume floor), sorted by their
    # busiest member so the most tradeable clusters come first.
    kept: list[tuple[str, list]] = []
    for gid, members in groups.items():
        if len(members) < 2:
            continue
        if min_volume > 0 and max(vol24(m) for m in members) < min_volume:
            continue
        members = sorted(members, key=vol24, reverse=True)  # hub = busiest leg
        kept.append((gid, members))
    kept.sort(key=lambda gm: vol24(gm[1][0]), reverse=True)

    pairs = []
    watchlist = []
    for gid, members in kept:
        hub = members[0]
        for other in members[1:]:
            pairs.append({
                "market_id_a": str(hub.get("id")),
                "market_id_b": str(other.get("id")),
                "question_a":  str(hub.get("question", "")),
                "question_b":  str(other.get("question", "")),
                "similarity":  1.0,
                "impossible":  [["YES", "YES"]],
                "reasons":     [f"Polymarket negRisk mutex group {gid} — exactly one outcome resolves YES"],
                "neg_risk_group": gid,
            })
        for m in members:
            if len(watchlist) >= WATCHLIST_CAP:
                break
            watchlist.append({
                "market_id": str(m.get("id")),
                "question":  str(m.get("question", "")),
                "volume24hr": round(vol24(m), 2),
                "neg_risk_group": gid,
            })

    stats = {
        "fetched": len(markets),
        "tradeable": len(tradeable),
        "negrisk_groups_total": sum(1 for v in groups.values() if len(v) >= 2),
        "groups_kept": len(kept),
        "markets_in_kept_groups": sum(len(m) for _, m in kept),
        "pairs_emitted": len(pairs),
        "watchlist_size": len(watchlist),
    }
    return pairs, watchlist, stats


def backup_existing() -> Path | None:
    if not CONSTRAINTS_PATH.exists():
        return None
    stamp = datetime.now().strftime("%Y-%m-%d")
    bak_dir = BOT_DIR / ".bak" / stamp
    bak_dir.mkdir(parents=True, exist_ok=True)
    dest = bak_dir / "constraints.json"
    dest.write_bytes(CONSTRAINTS_PATH.read_bytes())
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(description="Regenerate constraints.json from negRisk mutex groups")
    ap.add_argument("--dry-run", action="store_true", help="Summarize only; write nothing.")
    ap.add_argument("--min-volume", type=float, default=0.0,
                    help="Drop groups whose busiest member is below this 24h USD volume (default 0 = keep all).")
    args = ap.parse_args()

    session = requests.Session()
    session.headers.update(HEADERS)

    print("Fetching active markets from Gamma...", file=sys.stderr)
    markets = fetch_all_markets(session)
    pairs, watchlist, stats = build_constraints(markets, args.min_volume)

    print("── dependency_detector summary ──", file=sys.stderr)
    for k, v in stats.items():
        print(f"  {k}: {v}", file=sys.stderr)

    if args.dry_run:
        print("  [DRY-RUN] constraints.json / collector_watchlist.json not written.", file=sys.stderr)
        return 0

    if not pairs:
        print("  Refusing to write an EMPTY constraints.json (fetch may have failed).", file=sys.stderr)
        return 1

    bak = backup_existing()
    if bak:
        print(f"  backed up old constraints.json → {bak}", file=sys.stderr)
    CONSTRAINTS_PATH.write_text(json.dumps(pairs, indent=2))
    print(f"  wrote {len(pairs)} pairs → {CONSTRAINTS_PATH}", file=sys.stderr)
    WATCHLIST_PATH.write_text(json.dumps(watchlist, indent=2))
    print(f"  wrote {len(watchlist)} watchlist markets → {WATCHLIST_PATH}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
