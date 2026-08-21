#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: QUIET daily tripwire for the 15-min BTC up/down taker lane. Runs crypto_taker_sim over a long real-BTC window across several momentum thresholds and stays SILENT unless it detects a PERSISTENT, noise-clearing edge (net-positive EV AND edge > 1/sqrt(n) sampling band AND n>=30, on 2+ thresholds). Writes a one-line status to crypto_taker_tripwire.txt every run (machine-readable QUIET/ALERT prefix so the delivery layer can suppress quiet days) and appends a full history line to crypto_taker_tripwire.log.
# @jarvis-why: We proved (2026-05-29, 35 real trades) the taker momentum signal has NO edge: −3.8pt edge vs market, −$7/day, the 75% win rate is favorite-betting. This is the tripwire that watches the lane in case that regime ever flips (PM mispricing or a real momentum regime). Built quiet on purpose: a daily "still no edge" post is channel noise, and a naive daily run WOULD occasionally print a noise-driven false positive — the exact optimism trap the desk's gates exist to kill.
# @jarvis-warning: PAPER / MODEL. No orders, no wallet. Runs on Binance-derived MODEL fair value because no live PM 15-min BTC market currently exists to quote against — it checks for one each run and labels the output accordingly. A trip is a PROMPT TO INVESTIGATE (re-run on more data, check real PM books), NOT a signal to deploy capital. Delivery to Discord is owned by the OpenClaw cron layer (mirrors scan.sh) — this script never posts.
# @jarvis-verify: python3 ~/code/polymarket-bot/crypto_taker_tripwire.py && cat ~/code/polymarket-bot/crypto_taker_tripwire.txt

from __future__ import annotations

import datetime as dt
import sys
from pathlib import Path

import crypto_taker_sim as T
import reward_scan as rs   # reuse fetch_sampling_markets for the live-PM-market probe

BOT_DIR = Path.home() / "code" / "polymarket-bot"
OUT = BOT_DIR / "crypto_taker_tripwire.txt"
LOG = BOT_DIR / "crypto_taker_tripwire.log"

HOURS = 72.0                       # long window so samples clear the noise band
THRESHOLDS = [12.0, 16.0, 20.0]    # bps; sweep so a real edge must show across thresholds
CROSS_C = 2.0                      # realistic PM 15-min book half-spread
MIN_TRIP_THRESHOLDS = 2            # require >= this many thresholds to flag a real edge


def live_pm_btc_15min():
    """Return a live short-term (<=~2h to resolution) PM BTC up/down market, or None."""
    try:
        now = dt.datetime.now(dt.timezone.utc)
        for m in rs.fetch_sampling_markets(max_pages=15):
            q = (m.get("question") or "").lower()
            if ("btc" in q or "bitcoin" in q) and m.get("accepting_orders") and not m.get("closed") \
               and any(t in q for t in ("up or down", "up/down", "et?", "am et", "pm et")):
                end = m.get("end_date_iso") or ""
                try:
                    e = dt.datetime.fromisoformat(end.replace("Z", "+00:00"))
                    if 0 < (e - now).total_seconds() <= 2 * 3600:
                        return m.get("market_slug") or m.get("question")
                except Exception:
                    return m.get("market_slug") or m.get("question")
        return None
    except Exception:
        return None


def main() -> int:
    stamp = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    live = live_pm_btc_15min()
    price_src = f"REAL PM book ({live})" if live else "MODEL fair value (no live PM 15-min BTC market)"

    results = []
    for sp in THRESHOLDS:
        try:
            r = T.run(hours=HOURS, spike_bps=sp, cross_c=CROSS_C)
        except Exception as e:
            r = {"n": 0, "error": str(e), "spike_bps": sp}
        results.append(r)

    trips = [r for r in results if r.get("edge_real") and r.get("ev_per_trade", 0) > 0]
    tripped = len(trips) >= MIN_TRIP_THRESHOLDS

    # Best (most-positive EV) config for the summary line
    scored = [r for r in results if r.get("n", 0) > 0]
    best = max(scored, key=lambda r: r.get("ev_per_trade", -9), default=None)

    if tripped:
        lines = [f"⚠️ CRYPTO-TAKER TRIPWIRE — ALERT — {stamp}", "",
                 f"PERSISTENT edge detected on {len(trips)}/{len(THRESHOLDS)} thresholds. INVESTIGATE — do NOT deploy on this alone.",
                 f"price source: {price_src}", ""]
        for r in trips:
            lines.append(f"  spike {r['spike_bps']:.0f}bps: win-rate {r['win_rate']*100:.1f}% "
                         f"(Wilson-95 lower {r['wilson_lower']*100:.1f}% > entry {r['breakeven']*100:.1f}%), "
                         f"EV ${r['ev_per_trade']:+.4f}/trade (~${r['daily']:+.2f}/day), n={r['n']}")
        lines += ["", "Next: re-run crypto_taker_sim.py on a longer window and, if a live PM 15-min BTC "
                  "market exists, confirm against the REAL book before any paper capital."]
        prefix = "ALERT"
    else:
        if best:
            summary = (f"best of {len(THRESHOLDS)} thresholds: edge {best['realized_edge']*100:+.1f}pt, "
                       f"EV ${best['ev_per_trade']:+.4f}/trade (~${best['daily']:+.2f}/day), n={best['n']} "
                       f"— {best['verdict'].split(':')[0]}")
        else:
            summary = "no signals fired in the window"
        lines = [f"QUIET — crypto-taker tripwire — {stamp}: no persistent edge ({summary}). "
                 f"[{price_src}]"]
        prefix = "QUIET"

    text = "\n".join(lines).rstrip() + "\n"
    OUT.write_text(text)

    # one-line history, machine-readable
    bev = f"{best['ev_per_trade']:+.4f}" if best else "n/a"
    bn = best.get("n", 0) if best else 0
    with LOG.open("a") as f:
        f.write(f"{stamp}\t{prefix}\tlive_pm={'yes' if live else 'no'}\tbest_ev={bev}\tn={bn}\n")

    print(text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
