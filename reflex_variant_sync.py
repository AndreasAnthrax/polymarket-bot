#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Regenerate the watchlists for the `resolution` and `lpband` REFLEX variants from
#   live desk state, so both stay current without hand-editing. `resolution` watches live YES prices
#   on the highest-liquidity long-lived markets approaching settlement (from resolution_calendar.json);
#   `lpband` watches the LP gate + recommendation lines for set instability.
# @jarvis-why: 2026-08-17 — the LP lane recommended two "paper-test" candidates on 08-16 and zero on
#   08-17. That flip was invisible because nothing watched the recommendation SET, only its latest
#   value. And nothing watched the markets that actually feed NO-carry's sample as they resolve.
#   Both are pure collection lanes: they emit no verdicts, so they cost nothing in trials.py's
#   multiplicity budget (N counts distinct hypothesis families, not observations).
# @jarvis-warning: Writes ONLY ~/.openclaw/reflexes/{resolution,lpband}/pilot/watchlist.json.
#   Read-only w.r.t. markets — the polymarket adapter is a gamma metadata GET. No wallet, no orders.
#   Use --dry-run to preview. After a FIRST sync, baseline with `pilot_watch --poll-once` before the
#   launchd job runs, so the initial poll records snapshots instead of alerting on everything.
# @jarvis-verify: python3 ~/code/polymarket-bot/reflex_variant_sync.py --dry-run
"""Sync the resolution + lpband REFLEX variant watchlists from live desk state."""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

BOT = Path.home() / "code" / "polymarket-bot"
REFLEXES = Path.home() / ".openclaw" / "reflexes"
CALENDAR = BOT / "resolution_calendar.json"
LP_BRIEF = BOT / "lp_brief.txt"

# Price bucket for the polymarket adapter. 0.05 means only a real 5c move across a bucket boundary
# writes an artifact — exact-equality would fire on every poll as the price drifts a thousandth.
BUCKET = 0.05
MIN_INTERVAL = 1800          # 30 min per watch; the launchd job fires more often than that


def _name(prefix: str, slug: str, market_id: str) -> str:
    base = re.sub(r"[^a-z0-9]+", "_", (slug or market_id).lower()).strip("_")
    base = re.sub(r"^will_", "", base)[:40].strip("_")
    return f"{prefix}_{base or market_id}"


def build_resolution(top: int, min_days: int, max_days: int) -> dict[str, Any]:
    """Live price watches on long-lived markets nearing settlement.

    These are the markets whose resolutions become NO-carry / calibration samples. Watching the
    price path INTO settlement is the observation the desk never captured — it only ever saw the
    outcome afterwards.
    """
    if not CALENDAR.exists():
        raise SystemExit(f"missing {CALENDAR.name} — run resolution_calendar.py first")
    calendar = json.loads(CALENDAR.read_text())
    supply = calendar.get("supply") or []

    picked = [
        m for m in supply
        if min_days <= int(m.get("days_to_resolution", 0)) <= max_days
    ]
    picked.sort(key=lambda m: -float(m.get("liquidity") or 0))
    picked = picked[:top]

    watches = [{
        "name": _name("res", m.get("slug", ""), str(m.get("id"))),
        "source": "polymarket",
        "market_id": str(m.get("id")),
        "bucket": BUCKET,
        "min_interval_sec": MIN_INTERVAL,
        "url": f"https://polymarket.com/event/{m.get('slug')}" if m.get("slug") else "",
        "_meta": {
            "question": (m.get("question") or "")[:90],
            "days_to_resolution": m.get("days_to_resolution"),
            "lifetime_days": m.get("lifetime_days"),
            "theme": m.get("theme"),
            "liquidity": m.get("liquidity"),
        },
    } for m in picked]

    return {
        "_comment": (
            "resolution reflex variant (2026-08-17): live YES-price watches on the highest-liquidity "
            "LONG-LIVED (>=21d) markets approaching settlement, sourced from resolution_calendar.json. "
            "These resolutions are the sample supply every starved lane draws on; this captures the "
            "price path INTO settlement, which the desk previously only ever saw after the fact. "
            f"bucket={BUCKET} so only a real move writes an artifact. Regenerate with "
            "reflex_variant_sync.py. Observe-only — gamma metadata GET, no orders."
        ),
        "_config": {"rate_limit_sec": 2.0, "min_interval_sec": MIN_INTERVAL},
        "watches": watches,
    }


def build_lpband() -> dict[str, Any]:
    """Watch the LP recommendation SET, not just its latest value.

    lp_brief.txt is rewritten daily with a fresh timestamp, so a whole-file hash fires every day
    and says nothing. Regex-extracting the gate + recommendation lines means an artifact appears
    only when the actual recommendation changes — which is the 2->0 flip that went unrecorded.
    """
    return {
        "_comment": (
            "lpband reflex variant (2026-08-17): LP recommendation-set stability. Regex watches on "
            "lp_brief.txt's Gate + RECOMMENDATION lines (NOT a whole-file hash — the brief carries a "
            "daily timestamp, so hashing would fire every morning and mean nothing). Motivated by "
            "2026-08-16 -> 08-17, when the LP gate went from 2 confirmed candidates to 0 overnight "
            "and nothing recorded it. Observe-only, local file reads."
        ),
        "_config": {"rate_limit_sec": 2.0, "min_interval_sec": MIN_INTERVAL},
        "watches": [
            {
                "name": "lpband_gate_counts",
                "source": "local_file",
                "path": "~/code/polymarket-bot/lp_brief.txt",
                "mode": "regex",
                # "Gate: 8 qualifying → 2 passed robustness → 2 confirmed on real path, 0 killed…"
                "extract": r"(Gate:.*)$",
                "min_interval_sec": MIN_INTERVAL,
            },
            {
                "name": "lpband_recommendation",
                "source": "local_file",
                "path": "~/code/polymarket-bot/lp_brief.txt",
                "mode": "regex",
                "extract": r"(RECOMMENDATION:.*)$",
                "min_interval_sec": MIN_INTERVAL,
            },
            {
                "name": "lpband_decision_layer_flips",
                "source": "local_file",
                "path": "~/code/polymarket-bot/daily_decision_layer.txt",
                "mode": "regex",
                # Any candidate line reading paper-test — the promotion boundary worth watching.
                "extract": r"(paper-test.*)$",
                "min_interval_sec": MIN_INTERVAL,
            },
        ],
    }


def write(variant: str, payload: dict[str, Any], dry_run: bool) -> None:
    target = REFLEXES / variant / "pilot" / "watchlist.json"
    body = json.dumps(payload, indent=2) + "\n"
    count = len(payload.get("watches", []))
    if dry_run:
        print(f"[dry-run] {variant}: {count} watch(es) -> {target}")
        for w in payload["watches"][:6]:
            extra = w.get("_meta", {})
            detail = f" T-{extra.get('days_to_resolution')} ${extra.get('liquidity', 0):,.0f}" if extra else ""
            print(f"    {w['name']}{detail}")
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(body)
    print(f"{variant}: wrote {count} watch(es) -> {target}")


def main() -> int:
    ap = argparse.ArgumentParser(description="Sync resolution + lpband REFLEX watchlists.")
    ap.add_argument("--variant", choices=["resolution", "lpband", "all"], default="all")
    ap.add_argument("--top", type=int, default=25, help="max markets for the resolution variant")
    ap.add_argument("--min-days", type=int, default=1, help="skip same-day noise")
    ap.add_argument("--max-days", type=int, default=30)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    if args.variant in ("resolution", "all"):
        write("resolution", build_resolution(args.top, args.min_days, args.max_days), args.dry_run)
    if args.variant in ("lpband", "all"):
        write("lpband", build_lpband(), args.dry_run)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
