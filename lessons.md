# Polymarket lessons — what doesn't kill us makes us stronger

_Auto-harvested from paper losses, reversal notes, and killed lanes. 25 lessons across 6 root causes. Updated 2026-08-24._

**Total paper losses logged: $-84.04** (tuition paid).

## other  (14)
- _2026-06-05_ — Tested brier (observer_vs_crowd) → NO_EDGE
- _2026-06-05_ — Tested no_carry (band=0.85-0.97|lookback=14.0|window=3.0|cross=1.0|minlife=14.0) → NO_EDGE
- _2026-06-05_ — Tested smart_money (period=month|top=20|wr=0.6|pf=1.5|cons=0.7|pnl=500.0|whale=0.3|scale=0.1|slip=1.0) → NO_EDGE
- _2026-06-07_ — Tested no_carry (band=0.85-0.97|lookback=14.0|window=3.0|cross=1.0|minlife=21.0) → NO_EDGE
- _2026-06-12_ — Tested brier (observer_vs_crowd|src=observer) → NO_EDGE
- _2026-06-12_ — Tested brier (observer_vs_crowd|src=ollama:qwen3:8b) → NO_EDGE
- _2026-06-12_ — Tested brier (observer_vs_crowd|src=polyllm:openai/gpt-oss-120b) → NO_EDGE
- _2026-06-12_ — Tested smart_money (period=month|top=40|wr=0.6|pf=1.5|cons=0.7|pnl=500.0|whale=0.3|scale=0.1|slip=1.0) → NO_EDGE
- _2026-06-13_ — Tested brier (observer_vs_crowd|src=ensemble) → NO_EDGE
- _2026-06-14_ — Tested brier (observer_vs_crowd|src=weather) → NO_EDGE
- _2026-06-24_ — Tested smart_money_sweep (top=40|wr=0.6|pf=1.5|pnl=500.0|windows=4) → NO_EDGE: windows=4 eff_n=2 fav=0.42
- _2026-06-24_ — Tested smart_money_sweep (top=40|wr=0.6|pf=1.5|pnl=500.0|windows=6) → NO_EDGE: windows=6 eff_n=2 fav=0.44
- _2026-08-18_ — Tested day_trade (book=orb_breakout|tf=5m|stop=1.0|target=1.5|cfg=a673ff0417) → NO_EDGE: be=0.629 wl=0.106
- _2026-08-21_ — Tested day_trade (book=gap_fade|tf=5m|stop=1.5|target=px|cfg=4b216e2d71) → NO_EDGE: be=0.517 wl=0.098 drag=0.10

## cost-drag / stop-too-tight  (6)
- _2026-08-18_ — Lost $-5.06 over 32 day trades (21 stops vs 9 targets; gross $-2.83 − costs $2.23)
- _2026-08-19_ — Tested day_trade (book=orb_breakout|tf=5m|stop=1.0|target=1.5|cfg=9fd73a2f21) → NO_EDGE: be=0.484 wl=0.127 drag=0.52 cost-drag blocked: stop too tight vs slippage
- _2026-08-19_ — Tested day_trade (book=vwap_reversion|tf=5m|stop=1.5|target=px|cfg=d3d0c30307) → NO_EDGE: be=0.512 wl=0.131 drag=0.42 cost-drag blocked: stop too tight vs slippage
- _2026-08-19_ — Tested day_trade (book=vwap_reversion|tf=5m|stop=1.5|target=px|cfg=f69b72609f) → NO_EDGE: be=0.512 wl=0.133 drag=0.42 cost-drag blocked: stop too tight vs slippage
- _2026-08-20_ — Lost $-3.94 over 26 day trades (10 stops vs 1 targets; gross $-2.14 − costs $1.80)
- _2026-08-21_ — Lost $-0.41 over 24 day trades (4 stops vs 9 targets; gross $+1.24 − costs $1.66)

## non-exhaustive-cluster  (2)
- _2026-06-06_ — Lost $-46.30 on YES_ARB — Will Alexander Zverev win the 2026 Men's French Open?
- _2026-06-06_ — Lost $-23.85 on NO_ARB — Will Jakub Mensik win the 2026 Men's French Open?

## phantom-profit  (1)
- _2026-05-31_ — phantom arb reversed 2026-06-03 (stale-constraint artifact; +$89.54 was not real)

## dead-leg / non-fillable  (1)
- _2026-06-04_ — instant-booked NO-arb reversed 2026-06-05: new dead_leg guard rejects it (2 legs at NO=$1.00, non-fillable). P&L is now booked at resolution, not at open.

## signal / directional  (1)
- _2026-08-19_ — Lost $-4.48 over 15 day trades (6 stops vs 2 targets; gross $-3.44 − costs $1.04)
