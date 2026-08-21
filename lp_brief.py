#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily LP-opportunity RECOMMENDATION brief (paper/exercise — recommends, does NOT trade). Scans qualifying reward markets, runs the rolling-window robustness engine on each, and writes a deterministic summary of any market that passes the robustness bar (net-positive across most windows, bounded downside). Posted to Discord by a cron. NO wallet, NO orders — recommendations only until Andy wires execution.
# @jarvis-why: reward_scan finds big pools; lp_robust proved most are coin-flips. This surfaces only the ones that actually hold up across windows, sized at the minimum qualifying stake, as exercise candidates.
# @jarvis-warning: PAPER. Reads public data only. Recommends position ideas to PAPER-test; never places orders. Robustness magnitudes lean optimistic on wins (it slices CALM historical windows) — so every robustness-passing candidate is re-checked against its LIVE forward path via lp_paper.evaluate(), and only ones net-positive on the real path are RECOMMENDED. The brief leads with %-windows-positive, worst-case, and the real-path median.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_brief.py && cat ~/code/polymarket-bot/lp_brief.txt
"""Daily liquidity-reward recommendation brief. Writes lp_brief.txt."""

from __future__ import annotations

import datetime as dt
import multiprocessing as mp
import os
import queue
import sys
from pathlib import Path

import lp_paper as P    # real-path replay engine (the inventory-risk gate)
import lp_robust as R   # reuse get/drate/churny-ish filters + compute_robustness

BOT_DIR = Path.home() / "code" / "polymarket-bot"
OUT = BOT_DIR / "lp_brief.txt"

MIN_POOL = 100.0        # ignore pools below $/day
SCAN_TOP = 8            # how many top-pool non-churny markets to robustness-test
PASS_POS = 0.70         # require >= this fraction of windows net-positive to recommend
SCAN_BUDGET_SECONDS = float(os.environ.get("LP_BRIEF_BUDGET_SECONDS", "75"))
NICE = lambda x: f"${x:,.0f}"


def churny(q):
    q = (q or "").lower()
    return any(t in q for t in ("up or down", "up/down", "on may", "on jun", "closes above",
                                "closes below", "o/u", "spread:", "opens up"))


def build_brief_text() -> str:
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"Polymarket LP-reward scan — {stamp}", "",
             "PAPER / RECOMMENDATION ONLY — no wallet, no orders. Candidates to paper-test.", ""]
    try:
        allm, cur = [], ""
        for _ in range(5):
            r = R.get(f"{R.CLOB}/sampling-markets", {"next_cursor": cur} if cur else None)
            allm += r.get("data", []); cur = r.get("next_cursor")
            if not cur or cur == "LTE=":
                break
        elig = [m for m in allm if m.get("active") and not m.get("closed") and m.get("accepting_orders")
                and R.drate(m) >= MIN_POOL and not churny(m.get("question"))]
        elig.sort(key=R.drate, reverse=True)
        lines.append(f"Scanned {len(elig)} non-churny reward markets (pool >= {NICE(MIN_POOL)}/day); "
                     f"robustness-testing top {min(SCAN_TOP, len(elig))}.")

        recs = []
        for m in elig[:SCAN_TOP]:
            rw = m.get("rewards") or {}
            min_size = float(rw.get("min_size") or 0)
            capital = max(min_size * 2, 100.0)   # smallest qualifying position
            try:
                res = R.compute_robustness(m, capital, paths_per_window=40)
            except Exception:
                res = None
            if res and res["qualifies"]:
                res["capital"] = capital
                recs.append(res)

        passed = [r for r in recs if r["pos_frac"] >= PASS_POS and r["worst"] > -r["capital"]]
        passed.sort(key=lambda r: (r["pos_frac"], r["median"]), reverse=True)

        # Real-path confirmation gate. compute_robustness slices CALM historical windows and
        # leans optimistic; replay each survivor against its LIVE forward path (where adverse
        # selection is real) and only recommend ones that stay net-positive there. This is the
        # gate that killed Cepeda on 2026-05-29 (robustness +$37 median vs real-path −$54).
        confirmed, rejected = [], []
        for r in passed:
            try:
                rp = P.evaluate(slug=r["slug"], capital=r["capital"], paths=800)
            except Exception:
                rp = None
            r["realpath"] = rp
            if rp and rp["qualifies"] and rp["net_median"] > 0:
                confirmed.append(r)
            else:
                rejected.append(r)

        # Always-on funnel so you can see the gate working each day (even when nothing's killed).
        lines.append("")
        lines.append(f"Gate: {len(recs)} qualifying → {len(passed)} passed robustness → "
                     f"{len(confirmed)} confirmed on real path, {len(rejected)} killed by real-path replay.")

        lines.append("")
        if not confirmed:
            lines.append("RECOMMENDATION: none cleared BOTH the robustness bar AND the real-path replay today.")
            lines.append(f"(bar: >= {PASS_POS*100:.0f}% rolling windows net-positive, no full-stake-loss window, "
                         f"AND real-path net median > 0)")
            if rejected:
                b = rejected[0]; rp = b.get("realpath")
                rpm = (f"real-path median ${rp['net_median']:+.0f}, {rp['prof_frac']*100:.0f}% paths +"
                       if rp else "real-path data unavailable")
                lines.append(f"closest (robustness-passed, real-path FAILED): {b['question'][:46]!r} — "
                             f"windows {b['pos_frac']*100:.0f}%+ median ${b['median']:+.0f}, but {rpm}")
            elif recs:
                recs.sort(key=lambda r: r["pos_frac"], reverse=True)
                b = recs[0]
                lines.append(f"closest: {b['question'][:50]!r} — {b['pos_frac']*100:.0f}% windows +, "
                             f"median ${b['median']:+.0f}, worst ${b['worst']:+.0f}")
        else:
            lines.append(f"RECOMMENDED PAPER LP CANDIDATES ({len(confirmed)}) — passed robustness + real-path replay:")
            for r in confirmed:
                rp = r["realpath"]
                lines.append(f"  • {r['question'][:52]!r}")
                lines.append(f"      stake {NICE(r['capital'])} (min-qualifying) | pool {NICE(r['pool'])}/d | "
                             f"{r['pos_frac']*100:.0f}% windows + | median ${r['median']:+.0f} | worst ${r['worst']:+.0f}")
                lines.append(f"      real-path: net median ${rp['net_median']:+.0f} | {rp['prof_frac']*100:.0f}% paths + | "
                             f"window move {rp['realized_move']*100:+.1f}c")
        if rejected:
            lines.append("")
            lines.append(f"Screened positive but FAILED real-path replay ({len(rejected)}) — NOT recommended:")
            for r in rejected:
                rp = r.get("realpath")
                why = (f"real-path median ${rp['net_median']:+.0f}, {rp['prof_frac']*100:.0f}% paths +"
                       if rp else "real-path data unavailable")
                lines.append(f"  • {r['question'][:50]!r} — robustness {r['pos_frac']*100:.0f}%+ but {why}")
        lines.append("")
        lines.append("Next: paper-trade a candidate (lp_paper.py --slug <slug> --capital <stake>) before any live capital.")
    except Exception as e:
        lines += ["", f"Status: ERROR — {e}"]

    text = "\n".join(lines).rstrip() + "\n"
    return text


def timeout_brief() -> str:
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    return "\n".join([
        f"Polymarket LP-reward scan — {stamp}",
        "",
        "PAPER / RECOMMENDATION ONLY — no wallet, no orders. Candidates to paper-test.",
        "",
        f"Status: TIMEOUT — upstream CLOB/Gamma scan exceeded {SCAN_BUDGET_SECONDS:.0f}s.",
        "",
        "Gate: 0 qualifying → 0 passed robustness → 0 confirmed on real path, 0 killed by real-path replay.",
        "",
        "RECOMMENDATION: none. LP lane did not get fresh market data; do not paper-test new LP candidates from this run.",
        "",
        "Next: retry on the next scheduled market refresh.",
    ]) + "\n"


def _worker(outq: mp.Queue) -> None:
    outq.put(build_brief_text())


def main() -> int:
    outq: mp.Queue = mp.Queue(maxsize=1)
    proc = mp.Process(target=_worker, args=(outq,))
    proc.start()
    proc.join(SCAN_BUDGET_SECONDS)
    if proc.is_alive():
        proc.terminate()
        proc.join(5)
        text = timeout_brief()
    else:
        try:
            text = outq.get_nowait()
        except queue.Empty:
            text = "\n".join([
                f"Polymarket LP-reward scan — {dt.datetime.now().strftime('%Y-%m-%d %H:%M')}",
                "",
                "Status: ERROR — scan worker exited without producing a brief.",
            ]) + "\n"
    OUT.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
