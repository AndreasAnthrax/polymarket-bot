# Polymarket lessons — what doesn't kill us makes us stronger

_Auto-harvested from paper losses, reversal notes, and killed lanes. 16 lessons across 4 root causes. Updated 2026-07-16._

**Total paper losses logged: $-70.15** (tuition paid).

## other  (12)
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

## non-exhaustive-cluster  (2)
- _2026-06-06_ — Lost $-46.30 on YES_ARB — Will Alexander Zverev win the 2026 Men's French Open?
- _2026-06-06_ — Lost $-23.85 on NO_ARB — Will Jakub Mensik win the 2026 Men's French Open?

## phantom-profit  (1)
- _2026-05-31_ — phantom arb reversed 2026-06-03 (stale-constraint artifact; +$89.54 was not real)

## dead-leg / non-fillable  (1)
- _2026-06-04_ — instant-booked NO-arb reversed 2026-06-05: new dead_leg guard rejects it (2 legs at NO=$1.00, non-fillable). P&L is now booked at resolution, not at open.
