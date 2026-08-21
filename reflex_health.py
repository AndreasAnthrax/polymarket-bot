#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Health report for the REFLEX variant fleet. Aggregates every variant's
#   pilot runlog into degraded-poll counts and per-watch error attribution, and reports
#   which watches have gone quiet — the 319 degraded polls nothing currently surfaces.
# @jarvis-warning: READ-ONLY. Reads ~/.openclaw/reflexes/*/pilot/{logs,snapshots} only.
#   A quiet watch is reported as "quiet — verify source", NEVER as "broken": checked
#   2026-08-18, cb_fed_speeches looked dead at 1 artifact since 08-05 and the Fed RSS feed
#   was in fact healthy — the Fed simply had not published since Aug 5 (recess). Calling a
#   quiet source broken is how you end up "fixing" something that works.
# @jarvis-verify: python3 ~/code/polymarket-bot/reflex_health.py && cat ~/code/polymarket-bot/reflex_health_brief.txt

from __future__ import annotations

import datetime as dt
import json
import os
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from paper_lab import atomic_write

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
REFLEXES = Path.home() / ".openclaw" / "reflexes"
OUT_TXT = BOT / "reflex_health_brief.txt"
OUT_JSON = BOT / "reflex_health.json"

QUIET_DAYS = 7          # no change in this long → worth eyeballing the source
ARTIFACT_RE = re.compile(r"^(?P<watch>.+)_(?P<stamp>\d{8}_\d{6})\.md$")


def variants() -> list[Path]:
    if not REFLEXES.exists():
        return []
    return sorted(p for p in REFLEXES.iterdir() if (p / "pilot").is_dir())


def scan_variant(v: Path) -> dict[str, Any]:
    """Per-cycle totals plus per-watch error attribution.

    The pilot runlog is a per-CYCLE aggregate (checked/changed/degraded/errors[]) with no
    per-watch outcome, so a degraded poll can only be attributed to a watch when the
    errors[] entry names it. That gap is itself worth reporting.
    """
    totals = Counter()
    errors_by_watch: dict[str, Counter] = defaultdict(Counter)
    unattributed = 0
    for log in sorted((v / "pilot" / "logs").glob("watch-*.log")):
        for line in log.read_text().splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
            except Exception:
                continue
            totals["cycles"] += 1
            for k in ("checked", "changed", "degraded", "first_seen", "unchanged"):
                totals[k] += int(d.get(k) or 0)
            for e in d.get("errors") or []:
                e = str(e)
                name, _, detail = e.partition(":")
                if name and " " not in name.strip():
                    errors_by_watch[name.strip()][detail.strip()[:60]] += 1
                else:
                    unattributed += 1

    # last artifact per watch, from the filename stamp (artifacts prune at 14d)
    last_seen: dict[str, str] = {}
    for f in (v / "pilot" / "artifacts").glob("*.md"):
        m = ARTIFACT_RE.match(f.name)
        if not m:
            continue
        w, stamp = m.group("watch"), m.group("stamp")
        if stamp > last_seen.get(w, ""):
            last_seen[w] = stamp

    # configured watches, so a watch with zero artifacts is still visible
    configured: list[str] = []
    wl = v / "pilot" / "watchlist.json"
    if wl.exists():
        try:
            configured = [w.get("name") for w in (json.loads(wl.read_text()).get("watches") or [])
                          if w.get("name")]
        except Exception:
            pass

    today = dt.date.today()
    quiet = []
    for w in sorted(set(configured) | set(last_seen)):
        stamp = last_seen.get(w)
        if stamp:
            age = (today - dt.datetime.strptime(stamp[:8], "%Y%m%d").date()).days
        else:
            age = None
        if age is None or age >= QUIET_DAYS:
            quiet.append({"watch": w, "last_change": stamp[:8] if stamp else None,
                          "days": age})
    return {
        "variant": v.name,
        "totals": dict(totals),
        "errors_by_watch": {k: dict(c) for k, c in errors_by_watch.items()},
        "unattributed_errors": unattributed,
        "watches": len(configured),
        "quiet": quiet,
    }


def main() -> int:
    report = [scan_variant(v) for v in variants()]
    deg = sum(r["totals"].get("degraded", 0) for r in report)
    checked = sum(r["totals"].get("checked", 0) for r in report)
    quiet_total = sum(len(r["quiet"]) for r in report)

    snapshot = {
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "mode": "reflex_health_read_only",
        "quiet_days_threshold": QUIET_DAYS,
        "variants": report,
    }
    atomic_write(OUT_JSON, json.dumps(snapshot, indent=2, sort_keys=True) + "\n")

    L = ["🩺 REFLEX FLEET HEALTH", ""]
    L.append(f"{'variant':<12} {'cycles':>7} {'checked':>8} {'changed':>8} {'DEGRADED':>9} {'quiet':>6}")
    for r in report:
        t = r["totals"]
        L.append(f"{r['variant']:<12} {t.get('cycles',0):>7} {t.get('checked',0):>8} "
                 f"{t.get('changed',0):>8} {t.get('degraded',0):>9} {len(r['quiet']):>6}")
    L.append("")

    hot = [(r["variant"], w, sum(c.values()), max(c, key=c.get))
           for r in report for w, c in r["errors_by_watch"].items()]
    if hot:
        L.append("── FAILING WATCHES (attributed from errors[]) ──")
        for v, w, n, why in sorted(hot, key=lambda x: -x[2])[:10]:
            L.append(f"   {v:<10} {w:<28} {n:>4}×  {why}")
        L.append("")

    if quiet_total:
        L.append(f"── QUIET ≥{QUIET_DAYS}d — verify the source, do NOT assume broken ──")
        for r in report:
            for q in r["quiet"][:6]:
                age = f"{q['days']}d" if q["days"] is not None else "never"
                L.append(f"   {r['variant']:<10} {q['watch']:<28} last change {age}")
        L.append("   (a silent official feed is usually a silent SOURCE — checked 2026-08-18,")
        L.append("    cb_fed_speeches looked dead and the Fed RSS was healthy, just on recess)")
        L.append("")

    rate = (deg / checked * 100) if checked else 0.0
    L.append(f"[REFLEXHEALTH] variants={len(report)} checked={checked} degraded={deg} "
             f"rate={rate:.2f}% quiet={quiet_total} "
             f"unattributed={sum(r['unattributed_errors'] for r in report)}")
    text = "\n".join(L)
    atomic_write(OUT_TXT, text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
