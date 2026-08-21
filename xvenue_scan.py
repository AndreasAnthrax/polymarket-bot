#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Cross-venue (Polymarket ↔ Kalshi) divergence scan. For each enabled pair in
#   config/xvenue_map.yaml, fetch the live YES price on both venues, compute the spread net of both
#   venues' fees, and flag a real divergence. This is the one genuinely-untested edge: same event,
#   two venues, divergent prices (unlike the intra-PM mutex "arb" that's DEAD). Observe-only.
# @jarvis-warning: READ-ONLY. Reads gamma + Kalshi public market data. Writes only xvenue_brief.txt
#   + xvenue_ledger.jsonl. No trades. A flagged spread is a HYPOTHESIS — it may be a definition/
#   timing mismatch, not free money. QUIET when no pairs are enabled or none diverge.
# @jarvis-verify: python3 ~/code/polymarket-bot/xvenue_scan.py && cat ~/code/polymarket-bot/xvenue_brief.txt
from __future__ import annotations

import datetime as dt
import json
import os
import urllib.request
from pathlib import Path

import yaml

import kalshi_feed as K

BOT = Path(os.environ.get("POLYMARKET_BOT_DIR", Path.home() / "code" / "polymarket-bot"))
MAP = BOT / "config" / "xvenue_map.yaml"
BRIEF = BOT / "xvenue_brief.txt"
LEDGER = BOT / "xvenue_ledger.jsonl"
GAMMA = "https://gamma-api.polymarket.com/markets"
UA = {"User-Agent": "polymarket-observer/1.0 (x-venue)", "Accept": "application/json"}


def pm_yes(market_id: str):
    if not market_id:
        return None
    try:
        req = urllib.request.Request(f"{GAMMA}/{market_id}", headers=UA)
        with urllib.request.urlopen(req, timeout=12) as r:
            m = json.loads(r.read().decode("utf-8", "replace"))
        m = m[0] if isinstance(m, list) and m else m
        if not m or m.get("closed"):
            return None
        op = m.get("outcomePrices")
        if isinstance(op, str):
            op = json.loads(op)
        return float(op[0]) if op else None
    except Exception:
        return None


def main() -> int:
    cfg = yaml.safe_load(MAP.read_text()) if MAP.exists() else {}
    d = cfg.get("defaults", {}) if cfg else {}
    fee = float(d.get("fee_pm", 0.02)) + float(d.get("fee_kalshi", 0.01))
    min_net = float(d.get("min_net_spread", 0.04))
    pairs = [p for p in (cfg.get("pairs") or []) if p.get("enabled")]
    today = dt.date.today().isoformat()

    if not pairs:
        msg = (f"🔀 **Cross-venue (PM↔Kalshi) — {today}**\n"
               "_QUIET: no enabled pairs in config/xvenue_map.yaml. Add verified equivalent markets "
               "(same YES definition, both with live quotes) to activate._")
        BRIEF.write_text(msg + "\n")
        print(msg)
        return 0

    flagged, checked = [], []
    for p in pairs:
        pv = pm_yes(str(p.get("pm_market_id") or ""))
        kv = K.yes_prob(K.get_market(p.get("kalshi_ticker") or ""))
        row = {"date": today, "name": p.get("name"), "pm_yes": pv, "kalshi_yes": kv,
               "kalshi_ticker": p.get("kalshi_ticker"), "pm_market_id": p.get("pm_market_id")}
        if pv is None or kv is None:
            row["status"] = "no_quote"
            checked.append(row)
            continue
        gross = abs(pv - kv)
        net = round(gross - fee, 4)
        row.update({"gross_spread": round(gross, 4), "net_spread": net,
                    "status": "flag" if net >= min_net else "tight",
                    "cheaper": "kalshi" if kv < pv else "polymarket"})
        checked.append(row)
        if net >= min_net:
            flagged.append(row)

    # log every check (so convergence can be graded later)
    with LEDGER.open("a") as f:
        for r in checked:
            f.write(json.dumps(r) + "\n")

    if not flagged:
        live = [r for r in checked if r["status"] != "no_quote"]
        noq = [r for r in checked if r["status"] == "no_quote"]
        out = [f"🔀 **Cross-venue (PM↔Kalshi) — {today}**",
               f"_QUIET: {len(live)} pair(s) priced, none diverge ≥{int(min_net*100)}pt net of fees._"]
        if noq:
            out.append("_(no live quote on one side: " + ", ".join(r["name"] for r in noq) + ")_")
        BRIEF.write_text("\n".join(out) + "\n")
        print("\n".join(out))
        return 0

    out = [f"🔀 **Cross-venue (PM↔Kalshi) — {today}**  ({len(flagged)} divergence(s))",
           "_Watch signal, NOT a trade — verify identical resolution before believing it._", ""]
    for r in sorted(flagged, key=lambda x: -x["net_spread"]):
        out.append(f"**{r['name']}** — net Δ{r['net_spread']*100:.0f}pt  "
                   f"(PM {r['pm_yes']*100:.0f}% vs Kalshi {r['kalshi_yes']*100:.0f}%, cheaper: {r['cheaper']})")
    BRIEF.write_text("\n".join(out) + "\n")
    print("\n".join(out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
