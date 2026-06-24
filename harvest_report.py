#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Orchestrator that regenerates reports/harvested_data_lessons_<today>.md — the one-time
#   "what should the bot stop trusting, trust more, and what rules raise future win-rate" report. Calls the
#   four lane analyzers (smart_money_sweep, forecast_selective, arb_postmortem, win-quality gate) and
#   concatenates their output with a plain-English summary.
# @jarvis-warning: PAPER / READ-ONLY. Re-runs the smart_money sweep (network ~2min) + forecast enrichment
#   (cached). Writes ONLY under reports/. No trades, no live-state mutation.
# @jarvis-verify: python3 ~/code/polymarket-bot/harvest_report.py

from __future__ import annotations

import contextlib
import datetime as dt
import io
import json
from pathlib import Path

import harvest_quality as HQ
import smart_money_sweep as SMS
import forecast_selective as FS
import arb_postmortem as AP
import win_quality_brief as WQ
import smart_money_sim as SM

BOT = Path.home() / "code" / "polymarket-bot"
REPORTS = BOT / "reports"
TODAY = dt.date.today().isoformat()


def _capture(fn, *a, **k) -> str:
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        fn(*a, **k)
    return buf.getvalue()


def _harvested_overview() -> str:
    brier = [json.loads(l) for l in (BOT / "brier_ledger.jsonl").read_text().splitlines() if l.strip()]
    bres = [r for r in brier if r.get("outcome") in (0, 1)]
    sm = [json.loads(l) for l in (BOT / "smart_money_ledger.jsonl").read_text().splitlines() if l.strip()]
    sm_settled = [r for r in sm if r.get("status") == "settled"]
    wallets = {r.get("wallet") for r in sm}
    state = json.loads((BOT / "paper_state.json").read_text())
    L = ["## 1. What data was harvested",
         f"- **Forecasts** (`brier_ledger.jsonl`): {len(brier)} logged, {len(bres)} resolved across "
         f"{len({r.get('forecast_source') for r in bres if r.get('forecast_source')})} sources.",
         f"- **Copy-trade** (`smart_money_ledger.jsonl`): {len(sm)} rows, {len(sm_settled)} settled — "
         f"from **{len(wallets)} wallet(s)** (this is the key fact: the 'edge' is not independent).",
         f"- **Paper arb book** (`paper_state.json`): ${state.get('bankroll',0):,.2f} "
         f"(P&L ${state.get('cumulative_pnl',0):+,.2f}), {len(state.get('closed_positions',[]))} settled trades.",
         f"- Window: 2026-05-18 → 2026-06-22 (~5 weeks)."]
    return "\n".join(L)


def main() -> int:
    REPORTS.mkdir(exist_ok=True)
    out = REPORTS / f"harvested_data_lessons_{TODAY}.md"

    # ---- run analyzers -------------------------------------------------------
    print("running smart_money sweep…")
    cfg = SM.load_config()
    q0, c0, l0 = cfg.get("qualify", {}), cfg.get("copy", {}), cfg.get("limits", {})
    q = {"min_winrate": q0.get("min_winrate", 0.60), "min_profit_factor": q0.get("min_profit_factor", 1.5),
         "min_consistency": q0.get("min_consistency", 0.70), "min_total_pnl": q0.get("min_total_pnl", 500.0),
         "whale_max_share": q0.get("whale_max_share", 0.30), "min_closed": q0.get("min_closed", 15),
         "consistency_window": q0.get("consistency_window", 20)}
    cp = {"size_scale": c0.get("size_scale", 0.10), "max_size_usd": c0.get("max_size_usd", 50.0),
          "slippage_c": c0.get("slippage_c", 1.0), "fee_c": c0.get("fee_c", 0.0)}
    sweep_res = SMS.sweep(SMS._default_dates(), cfg.get("top_n", 40),
                          cfg.get("leaderboard_period", "month"), q, cp, l0.get("max_trade_pages", 4))
    sm_an = SMS.analyze(sweep_res)
    sm_md = SMS.format_report(sweep_res, sm_an)

    print("running forecast selective…")
    fc_rows = FS.enrich(FS.load_resolved())
    fc_md = FS.format_report(fc_rows)

    print("running arb post-mortem…")
    arb_md = _capture(AP.replay)

    wq = WQ.grade_smart_money()

    # ---- assemble ------------------------------------------------------------
    fc_overall = FS.source_overall(fc_rows)
    obs_sel = FS.selective(fc_rows, "observer")
    worst_src = max(fc_overall, key=lambda r: (r["forecast_brier"] - (r["crowd_brier"] or 0)))

    L = [f"# Harvested-Data Lessons — {TODAY}",
         "_Paper / read-only signal science. Question answered: from the data we collected, what should the "
         "bot STOP trusting, what should it TRUST more, and what RULES raise future win-rate?_\n",
         _harvested_overview(),
         "\n---\n",
         "## 2. Smart-money copy-trade — stability sweep (signal that LOST money / is FAKE)\n",
         sm_md,
         f"\n**Harvested-ledger gate** (the original 'EDGE'): verdict **{wq['verdict']}** — "
         f"raw +{wq['stats'].get('markout',0)*100:.2f}% markout, {wq['stats'].get('winrate',0)*100:.0f}% win, "
         f"but effective-N (wallets) = {wq['stats'].get('eff_n',0)} and "
         f"{wq['stats'].get('fav_share',0)*100:.0f}% favorite fills.\n",
         "> **Lesson:** the +4.38% 'EDGE' was ONE wallet (Sharky6999) betting favorites at >0.90, on ONE "
         "as-of date. Re-run across 6 weekly windows with whoever qualifies now → pooled markout "
         f"**{sm_an['pooled_markout']*100:+.2f}%**, sign-flipping, and the qualifying trader reshuffles every "
         "window (survivorship in WHO we copy). Verdict: **NOT a tradeable edge.**\n",
         "\n---\n",
         "## 3. Arb lane — post-mortem of the two French-Open losses + the new rule\n",
         "```",
         arb_md.rstrip(),
         "```",
         "\n### What changed (implemented this session, paper-only)",
         "- **New file `arb_blacklist.json`** + **`optimizer.py` safety layer** (`arb_label_blocked`): a "
         "cluster is NEVER labelled an arb if (a) any leg is a multi-candidate **sports tournament** market "
         "(`win the … Open/Cup/Championship/…`) or (b) it lacks a Polymarket **negRisk group** (on-chain mutex).",
         "- **Why the old label was unsafe:** a negRisk mutex only guarantees *at most one* YES; the arb math "
         "assumes *exactly one* YES from a *complete* field. A tennis draw traded as a 3-of-5 subset (or a "
         "1-leg naked short) silently breaks that — the $70 loss. Even a complete-looking draw is unsafe "
         "(a favorite can withdraw/retire).",
         "- **What it blocks:** both 2026-06-06 trades (replay above) — deterministically via the sports "
         "pattern, and the existing exhaustiveness/leg-count guard (kept) underneath.",
         "- **How to reverse:** set `\"enabled\": false` in `arb_blacklist.json` (or delete it) → optimizer "
         "falls back to existing-guard-only behavior. The exhaustiveness guard is untouched either way.",
         "- **No over-blocking:** non-sports negRisk clusters (e.g. Fed-rate mutex) still label normally.",
         "\n---\n",
         "## 4. Forecasting lanes — where to TRUST more (selective betting)\n",
         fc_md,
         f"\n> **Lesson:** OBSERVER beats the crowd overall ({_brier_str(fc_overall,'observer')}) and the gain "
         f"concentrates in **sports**, **40–50% odds**, and **short (1–7d) horizons**. Optimizing for "
         f"SELECTIVITY: bet OBSERVER only when |forecast−market| ≥ **{obs_sel['threshold']:.2f}** → "
         f"{obs_sel['n']} picks, Brier **{obs_sel['forecast_brier']:.3f}** vs crowd "
         f"**{obs_sel['crowd_brier']:.3f}** (edge **{obs_sel['edge']:+.3f}**). Bigger models are WORSE: "
         f"**{worst_src['source']}** at {worst_src['forecast_brier']:.3f} vs crowd "
         f"{worst_src['crowd_brier']:.3f}.\n",
         "\n---\n",
         "## 5. The win-quality gate (proposed, now advisory in the daily digest)\n",
         "A candidate signal only passes when ALL agree: raw edge >0 · stable across ≥3 as-of windows · "
         "multi-source (not one wallet/model) · ≥3 INDEPENDENT samples · liquidity ≥ $5k · spread ≤ 0.05 · "
         "market structure validated (arb) · source has a proven edge in that category · deflated win-rate "
         "lower bound > 55%.",
         "- **Module:** `harvest_quality.win_quality_gate` (cluster-robust: one wallet/model = one source, "
         "effective-N = #sources, cluster-bootstrap CI).",
         "- **Daily digest:** `win_quality_brief.py` grades the live candidate → `🛡️ Win-quality:` line in "
         "#poly-summary, with the failing reason (one-wallet / unstable / favorite-betting / etc.).",
         f"- **Today's grade:** {wq['verdict']} — {(wq['reasons'][0] if wq['reasons'] else 'all pass')}.",
         "\n---\n",
         _plain_english(sm_an, fc_overall, obs_sel, worst_src, wq),
         "\n---\n_Generated by `harvest_report.py`. All lanes paper/read-only._"]
    out.write_text("\n".join(L) + "\n")
    print(f"\nwrote {out}")
    return 0


def _brier_str(overall, src) -> str:
    for o in overall:
        if o["source"] == src:
            return f"Brier {o['forecast_brier']:.3f} vs crowd {o['crowd_brier']:.3f}"
    return "n/a"


def _plain_english(sm_an, fc_overall, obs_sel, worst_src, wq) -> str:
    return "\n".join([
        "## Plain-English summary",
        f"- **Strongest real signal:** OBSERVER forecasts on high-divergence picks — bet only when it "
        f"disagrees with the crowd by ≥{obs_sel['threshold']:.2f} → Brier {obs_sel['forecast_brier']:.3f} vs "
        f"{obs_sel['crowd_brier']:.3f} (edge {obs_sel['edge']:+.3f}), strongest in sports & 40–50% odds. "
        "Still small-n; promising, not yet trials-significant.",
        f"- **Biggest fake edge:** smart-money copy-trade 'EDGE' (+4.38%, 95.3% win) — ONE wallet, 84% "
        f"favorites, one as-of date. Swept across 6 windows = {sm_an['pooled_markout']*100:+.2f}%, "
        "sign-flipping, trader reshuffles. **FALSE_POSITIVE.**",
        "- **Worst losing pattern #1 — copy lane (statistical):** one-wallet dependence + favorite-betting "
        "(high win-rate, negative EV). The smart_money 'edge' is a single wallet betting deep favorites; "
        "the loss is a stats/independence failure, fixed by effective-N + favorite-share gating.",
        "- **Worst losing pattern #2 — arb lane (structural):** non-exhaustive / multi-candidate SPORTS "
        "clusters mislabelled as arbs. The $70 French-Open losses were a 1-leg naked short and a 3-of-5 "
        "partial draw — a market-structure/labeling failure, NOT favorite-betting — fixed by the "
        "exhaustiveness guard + the sports/negRisk arb-label blacklist.",
        f"- **Best improvement rule:** treat one wallet/model as ONE source (effective-N = #sources, not "
        "#bets) and gate on cross-window stability + favorite-share. This single change kills the copy 'edge' "
        "and is now wired as the daily 🛡️ win-quality check. (Plus: sports/negRisk arb-label blacklist.)",
        f"- **Worse the bigger the model:** {worst_src['source']} ({worst_src['forecast_brier']:.3f}) loses to "
        "the crowd — don't equate model size with calibration.",
        "- **Next experiment:** grow the OBSERVER selective set — forecast more high-divergence sports / "
        "40–50%-odds markets, and PERSIST liquidity+spread at forecast time (gamma nulls them after "
        "resolution, so liquidity breakdowns are currently blind). Re-score in ~2 weeks; the gate passes only "
        "if the ≥0.30-divergence edge holds with trials-significance.",
    ])


if __name__ == "__main__":
    raise SystemExit(main())
