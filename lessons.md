# Polymarket lessons — what doesn't kill us makes us stronger

_Auto-harvested from paper losses, reversal notes, and killed lanes. 64 lessons across 7 root causes. Updated 2026-10-14._

**Total paper losses logged: $-175.56** (tuition paid).

## cost-drag / stop-too-tight  (31)
- _2026-08-18_ — Lost $-5.06 over 32 day trades (21 stops vs 9 targets; gross $-2.83 − costs $2.23)
- _2026-08-19_ — Tested day_trade (book=orb_breakout|tf=5m|stop=1.0|target=1.5|cfg=9fd73a2f21) → NO_EDGE: be=0.484 wl=0.127 drag=0.52 cost-drag blocked: stop too tight vs slippage
- _2026-08-19_ — Tested day_trade (book=vwap_reversion|tf=5m|stop=1.5|target=px|cfg=d3d0c30307) → NO_EDGE: be=0.512 wl=0.131 drag=0.42 cost-drag blocked: stop too tight vs slippage
- _2026-08-19_ — Tested day_trade (book=vwap_reversion|tf=5m|stop=1.5|target=px|cfg=f69b72609f) → NO_EDGE: be=0.512 wl=0.133 drag=0.42 cost-drag blocked: stop too tight vs slippage
- _2026-08-20_ — Lost $-3.94 over 26 day trades (10 stops vs 1 targets; gross $-2.14 − costs $1.80)
- _2026-08-21_ — Lost $-0.41 over 24 day trades (4 stops vs 9 targets; gross $+1.24 − costs $1.66)
- _2026-08-25_ — Lost $-2.64 over 20 day trades (2 stops vs 7 targets; gross $-1.26 − costs $1.38)
- _2026-08-26_ — Lost $-1.60 over 23 day trades (4 stops vs 9 targets; gross $-0.01 − costs $1.58)
- _2026-08-27_ — Lost $-3.79 over 28 day trades (6 stops vs 13 targets; gross $-1.86 − costs $1.93)
- _2026-08-28_ — Lost $-3.83 over 22 day trades (6 stops vs 7 targets; gross $-2.32 − costs $1.51)
- _2026-09-01_ — Lost $-4.16 over 28 day trades (10 stops vs 5 targets; gross $-2.26 − costs $1.91)
- _2026-09-03_ — Lost $-1.84 over 21 day trades (6 stops vs 3 targets; gross $-0.41 − costs $1.43)
- _2026-09-04_ — Lost $-0.59 over 22 day trades (2 stops vs 9 targets; gross $+0.90 − costs $1.50)
- _2026-09-08_ — Lost $-1.24 over 21 day trades (3 stops vs 10 targets; gross $+0.19 − costs $1.43)
- _2026-09-09_ — Lost $-0.03 over 16 day trades (3 stops vs 5 targets; gross $+1.05 − costs $1.08)
- _2026-09-11_ — Lost $-2.18 over 26 day trades (4 stops vs 11 targets; gross $-0.41 − costs $1.76)
- _2026-09-14_ — Lost $-4.20 over 37 day trades (7 stops vs 17 targets; gross $-1.71 − costs $2.49)
- _2026-09-15_ — Lost $-2.42 over 21 day trades (3 stops vs 8 targets; gross $-1.02 − costs $1.41)
- _2026-09-16_ — Lost $-6.24 over 52 day trades (24 stops vs 26 targets; gross $-2.78 − costs $3.47)
- _2026-09-17_ — Lost $-3.19 over 19 day trades (4 stops vs 4 targets; gross $-1.91 − costs $1.28)
- _2026-09-21_ — Lost $-3.49 over 30 day trades (9 stops vs 11 targets; gross $-1.50 − costs $1.99)
- _2026-09-22_ — Lost $-1.04 over 23 day trades (5 stops vs 8 targets; gross $+0.48 − costs $1.52)
- _2026-09-23_ — Lost $-3.73 over 20 day trades (6 stops vs 4 targets; gross $-2.41 − costs $1.32)
- _2026-09-24_ — Lost $-5.20 over 28 day trades (11 stops vs 10 targets; gross $-3.36 − costs $1.85)
- _2026-09-25_ — Lost $-3.07 over 25 day trades (9 stops vs 5 targets; gross $-1.44 − costs $1.63)
- _2026-09-28_ — Lost $-6.21 over 35 day trades (14 stops vs 9 targets; gross $-3.93 − costs $2.28)
- _2026-09-29_ — Lost $-3.49 over 26 day trades (4 stops vs 14 targets; gross $-1.79 − costs $1.70)
- _2026-09-30_ — Lost $-3.27 over 25 day trades (9 stops vs 8 targets; gross $-1.65 − costs $1.62)
- _2026-10-01_ — Lost $-5.17 over 33 day trades (11 stops vs 14 targets; gross $-3.04 − costs $2.13)
- _2026-10-06_ — Lost $-2.89 over 24 day trades (4 stops vs 6 targets; gross $-1.34 − costs $1.55)
- _2026-10-09_ — Lost $-0.57 over 15 day trades (2 stops vs 3 targets; gross $+0.39 − costs $0.96)

## other  (15)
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
- _2026-10-13_ — `crontab` hung indefinitely from a non-interactive agent session (macOS privacy prompt on the Mac's screen, nobody to click it). Schedule from agents with launchd plists (StartCalendarInterval), which need no TCC prompt, and wrap anything that may prompt in `timeout`.

## silent-stall  (10)
- _2026-10-12_ — OBSERVER cron reported "ok" every day 09-03→10-12 while observer_scribe found 0 clean candidates (fetch_active only saw 500 markets) — zero forecasts for 40 days. A green cron status is not evidence of output: measure throughput (homeostasis observer_forecasts sensor), and let gamma filter server-side instead of filtering a truncated slice client-side.
- _2026-10-12_ — paper_lab's 'NO-carry watch' book was INVERTED for months: pmxt_no_carry picked YES ≥ 0.85 and bought NO, i.e. 3–14¢ longshots. Its +$327 / +65% was one ticket (Pelino NO @ 0.085); the other five went to −100%. A book's headline P&L proves nothing until you check it trades the band it claims — homeostasis now senses every NO-carry book's positions against its own band.
- _2026-10-12_ — no_carry_scan.fetch_active read 500 of ~16,900 markets: gamma caps pages at 100 rows but the loop stepped offset by 500, and gamma 422s past offset ~2,100 anyway. The 08-21 pagination fix covered five lanes and missed this one. Assert row counts against the known universe size, and page by keyset (liquidity_num_max), not offset.
- _2026-10-12_ — PolyLLM :8765 had two supervisors: at boot on 10-04 vc-watchdog's nohup copy won the port, the launchd job crash-looped on 'address in use' for 8 days, and the survivor ran without POLYLLM_STREAM_PASSTHROUGH_MODELS. Health checks stayed green because *something* answered. One owner per port — check that the port's PID equals the launchd PID, not just that /healthz responds.
- _2026-10-12_ — brier_loop score checked open rows in ledger order under a 25-check cap; the oldest rows (voided tennis 0.5/0.5, slugs gamma dropped) can never resolve and ate all 25 checks daily, so 816 past-end forecasts went unscored from early August and every forecast verdict froze at July's n. Capped work queues need terminal states and least-recently-checked ordering, and a backlog sensor.
- _2026-10-13_ — Three macro guardians watched SETTLED markets for 26–42 days (Fed-hike-2026 pinned 1.00, Fed-Sep no-change 0.00, WTI-$90-August 0.00). cb_patterns printed "⚠️ RESOLVED? roll market_id" daily and the digest echoed it, but nobody rolled them, and the PolyLLM analyst read the pinned 1.00 as "Fed hike seen as certain" while real October hike odds were 18.5%. A warning that needs a human every month is a stall waiting to happen: guardian_roll.py now rolls by event TITLE (the Oct Fed market existed since 06-17 under a timestamp-suffixed slug, which is why the 08-16 note thought it didn't), readers ignore anything not confirmed live, and homeostasis FAILs on a settled guardian with no roll rule.
- _2026-10-13_ — lessons.md was hand-edited on 10-13 instead of writing to lessons_ledger.jsonl; the next lessons.py run regenerated the file and silently deleted the guardian lesson. A rendered view is not a store: write lessons to the ledger (the source), never to the output file, and diff generated files before committing.
- _2026-10-13_ — The Telegram Claude Code bot's token was revoked; launchd KeepAlive+ThrottleInterval 10 restarted it ~8,640×/day for days, every crash printing the rejected token into an unrotated bot.log (1.9 GB). A supervisor turns one hard failure into a disk-filling, secret-leaking loop: throttle long (300s), rotate logs, scrub secrets at the pipe, and alert on restart count, not just 'is it running'.
- _2026-10-14_ — The PolyLLM analyst said 'watch the upcoming CPI report' hours after CPI printed: it was fed only market prices, never releases, so a printed number was invisible to it. And when given 'mkt had 48%' it read that as an expected value of 0.48%. An LLM fed numbers without meaning will invent the meaning: release_tape.py now hands it what printed, the probability the market gave that exact outcome, a plain verdict ('favourite WRONG on 3 of 4'), the reaction with its reversal spelled out, and a dated calendar it must use for Watch lines.
- _2026-10-14_ — smart_money_sim's NO_TRADERS path returned before writing its brief, so from 09-28 the digest reported a lane that ran every Monday as 'stale', and a real staleness warning would have looked identical. Every exit path of a lane, including 'nothing qualified', must write its output; an empty result is a result.

## signal / directional  (4)
- _2026-08-19_ — Lost $-4.48 over 15 day trades (6 stops vs 2 targets; gross $-3.44 − costs $1.04)
- _2026-08-31_ — Lost $-4.60 over 23 day trades (4 stops vs 14 targets; gross $-3.03 − costs $1.58)
- _2026-09-10_ — Lost $-5.28 over 25 day trades (4 stops vs 10 targets; gross $-3.59 − costs $1.70)
- _2026-09-18_ — Lost $-5.56 over 24 day trades (6 stops vs 9 targets; gross $-3.97 − costs $1.60)

## non-exhaustive-cluster  (2)
- _2026-06-06_ — Lost $-46.30 on YES_ARB — Will Alexander Zverev win the 2026 Men's French Open?
- _2026-06-06_ — Lost $-23.85 on NO_ARB — Will Jakub Mensik win the 2026 Men's French Open?

## phantom-profit  (1)
- _2026-05-31_ — phantom arb reversed 2026-06-03 (stale-constraint artifact; +$89.54 was not real)

## dead-leg / non-fillable  (1)
- _2026-06-04_ — instant-booked NO-arb reversed 2026-06-05: new dead_leg guard rejects it (2 legs at NO=$1.00, non-fillable). P&L is now booked at resolution, not at open.
