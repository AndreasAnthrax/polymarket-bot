#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily ADVISORY win-quality grade for the live candidate signal(s). Reads the local
#   smart_money_ledger.jsonl (the lane that flashes EDGE) and grades it through harvest_quality.win_quality_gate,
#   writing win_quality_brief.txt for poly_digest's 🛡️ line. Tells us every day whether a signal is a real
#   win-quality improvement or just good-looking statistics (one wallet / favorite-betting / unstable).
# @jarvis-why: scoreboard shows smart_money "EDGE" 🟡 but it's one wallet, 84% favorites. The digest should
#   say so plainly each day, with the REASON, so a false edge never gets quietly trusted.
# @jarvis-warning: PAPER / READ-ONLY / LOCAL (no network) — grades only the harvested ledger so the daily
#   cron stays fast. The deep multi-as-of/gamma sweep (smart_money_sweep.py) is the manual confirmation.
# @jarvis-verify: python3 ~/code/polymarket-bot/win_quality_brief.py && cat ~/code/polymarket-bot/win_quality_brief.txt

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

import harvest_quality as HQ

BOT = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT / "smart_money_ledger.jsonl"
OUT = BOT / "win_quality_brief.txt"
TODAY = dt.date.today().isoformat()


def grade_smart_money() -> dict:
    rows = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()] if LEDGER.exists() else []
    settled = [r for r in rows if r.get("status") == "settled"]
    if not settled:
        return {"candidate": "smart_money copy-trade", "verdict": "NO_DATA", "pass": False,
                "reasons": ["no settled copied positions in ledger"], "stats": {}}
    eff_n = HQ.effective_n(settled, "wallet")
    mk = HQ.pooled_markout(settled)
    fav = HQ.favorite_share(settled)
    wr = sum(1 for r in settled if r.get("win")) / len(settled)
    dlo = HQ.deflated_lower(wr, eff_n, "win_quality_brief", "smart_money")
    g = HQ.win_quality_gate({
        "pooled_markout": mk, "window_signs": [mk > 0], "eff_n": eff_n, "fav_share": fav,
        "deflated_lo": dlo, "source": "leaderboard-copy", "category": "mixed",
    })
    return {"candidate": "smart_money copy-trade", "verdict": g["verdict"], "pass": g["pass"],
            "reasons": g["reasons"],
            "stats": {"n": len(settled), "eff_n": eff_n, "markout": mk, "winrate": wr,
                      "fav_share": fav, "deflated_lo": dlo}}


def main() -> int:
    g = grade_smart_money()
    s = g["stats"]
    L = [f"WIN-QUALITY GATE — {TODAY}",
         "  *** PAPER / ADVISORY. Grades whether a signal is a real edge or good-looking statistics. ***",
         f"  Candidate: {g['candidate']}"]
    if s:
        L.append(f"  raw markout {s['markout']*100:+.2f}% | win {s['winrate']*100:.1f}% | "
                 f"effective-N (wallets) {s['eff_n']} | favorite-share {s['fav_share']*100:.0f}% | "
                 f"deflated win↓ {s['deflated_lo']*100:.1f}%")
    L.append(f"  Verdict: {g['verdict']}   pass={g['pass']}")
    if g["reasons"]:
        L.append("  Why not trusted:")
        for r in g["reasons"]:
            L.append(f"    - {r}")
    # locally we grade a single window, so prefer the structural reasons (one-wallet / favorite-betting)
    # over the "unstable across windows" note — cross-window stability is what smart_money_sweep.py tests.
    reasons = [r for r in g["reasons"] if "across as-of windows" not in r] or g["reasons"]
    why = reasons[0] if reasons else "all checks pass"
    L.append(f"\n[GRADE] {g['verdict']}")
    L.append(f"[WHY] {why}")
    OUT.write_text("\n".join(L) + "\n")
    print("\n".join(L))
    return 0


if __name__ == "__main__":
    sys.exit(main())
