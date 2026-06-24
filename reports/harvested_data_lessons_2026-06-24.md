# Harvested-Data Lessons — 2026-06-24
_Paper / read-only signal science. Question answered: from the data we collected, what should the bot STOP trusting, what should it TRUST more, and what RULES raise future win-rate?_

## 1. What data was harvested
- **Forecasts** (`brier_ledger.jsonl`): 401 logged, 266 resolved across 5 sources.
- **Copy-trade** (`smart_money_ledger.jsonl`): 783 rows, 706 settled — from **1 wallet(s)** (this is the key fact: the 'edge' is not independent).
- **Paper arb book** (`paper_state.json`): $529.85 (P&L $-70.15), 2 settled trades.
- Window: 2026-05-18 → 2026-06-22 (~5 weeks).

---

## 2. Smart-money copy-trade — stability sweep (signal that LOST money / is FAKE)

## Smart-money copy-trade — STABILITY SWEEP
_Paper / backtest. Each WALLET counts as ONE source (effective-N = #wallets, not #bets)._

Verdict: **NO_EDGE**   pooled markout -18.71%   effective-N (wallets) 2   raw win-rate 57.9%   deflated win↓ 7.8%   favorite-share 44%

### Stability across as-of windows
| as-of | qualified | settled | eff-N | markout | win% |
|---|---|---|---|---|---|
| 2026-05-18 | 1 | 61 | 1 | -17.50% | 62% |
| 2026-05-25 | 1 | 59 | 1 | -18.49% | 61% |
| 2026-06-01 | 1 | 46 | 1 | -27.43% | 54% |
| 2026-06-08 | 1 | 31 | 1 | -40.72% | 39% |
| 2026-06-15 | 1 | 30 | 1 | +10.21% | 70% |
| 2026-06-22 | 1 | 13 | 1 | -1.25% | 54% |

→ window markouts: [-17.5, -18.49, -27.43, -40.72, 10.21, -1.25]  → **SIGN-FLIPS**

### By trader name
| slice | n | eff-N | markout | win% |
|---|---|---|---|---|
| mohahaha | 197 | 1 | -23.74% | 56% |
| retordedgremlin125 | 43 | 1 | +7.07% | 65% |

### By odds bucket
| slice | n | eff-N | markout | win% |
|---|---|---|---|---|
| 00-10% | 6 | 1 | -100.00% | 0% |
| 50-60% | 9 | 2 | -80.84% | 11% |
| 80-90% | 43 | 2 | -50.38% | 42% |
| 70-80% | 21 | 2 | -35.95% | 52% |
| 40-50% | 26 | 2 | -27.88% | 35% |
| 90-100% | 105 | 2 | -7.75% | 69% |
| 60-70% | 30 | 2 | +40.26% | 93% |

### By category
| slice | n | eff-N | markout | win% |
|---|---|---|---|---|
| sports | 4 | 1 | -100.00% | 0% |
| other | 235 | 2 | -17.67% | 59% |
| crypto | 1 | 1 | +72.41% | 100% |

### By horizon band
| slice | n | eff-N | markout | win% |
|---|---|---|---|---|
| ≤1d | 193 | 2 | -22.52% | 51% |
| 7-30d | 33 | 1 | -10.26% | 82% |
| 1-7d | 10 | 1 | +9.81% | 100% |
| n/a | 4 | 1 | +15.18% | 100% |

### By liquidity band
| slice | n | eff-N | markout | win% |
|---|---|---|---|---|
| n/a | 240 | 2 | -18.71% | 58% |

### Win-quality gate
pass=False verdict=NO_EDGE
- ✗ raw markout ≤0 (-18.71%)
- ✗ unstable across as-of windows (signs=['-', '-', '-', '-', '+', '-'])
- ✗ too few INDEPENDENT samples (effective-N=2 < 3)
- ✗ deflated win-rate lower bound 7.8% ≤ 55% (not significant)

**Harvested-ledger gate** (the original 'EDGE'): verdict **FALSE_POSITIVE** — raw +4.38% markout, 95% win, but effective-N (wallets) = 1 and 84% favorite fills.

> **Lesson:** the +4.38% 'EDGE' was ONE wallet (Sharky6999) betting favorites at >0.90, on ONE as-of date. Re-run across 6 weekly windows with whoever qualifies now → pooled markout **-18.71%**, sign-flipping, and the qualifying trader reshuffles every window (survivorship in WHO we copy). Verdict: **NOT a tradeable edge.**


---

## 3. Arb lane — post-mortem of the two French-Open losses + the new rule

```
Arb post-mortem — replaying the 2026-06-06 French-Open losses vs current guards
============================================================================
  blacklist enabled: True   negRisk markets loaded: 6613

  2026-06-06-YES_ARB-0  (YES_ARB, realized $-46.30)
    Will Alexander Zverev win the 2026 Men's French Open?
    legs=1  reconstructed YES-sum=0.776
    → BLOCKED ✅  by: leg-count (1<2), exhaustiveness (YES-sum 0.776 outside [0.95,1.15]), blacklist [multi-candidate-sports ('Will Alexander Zverev win the 2026 Men's French Op')]

  2026-06-06-NO_ARB-1  (NO_ARB, realized $-23.85)
    Will Jakub Mensik win the 2026 Men's French Open?
    legs=3  reconstructed YES-sum=1.122
    → BLOCKED ✅  by: blacklist [multi-candidate-sports ('Will Jakub Mensik win the 2026 Men's French Open?')]

============================================================================
  RESULT: both losses BLOCKED ✅ (would NOT be taken today)
  Layers: existing leg-count + exhaustiveness guard (2026-06-12) AND new sports/negRisk
  blacklist (2026-06-24). The blacklist alone deterministically blocks both (sports pattern);
  the exhaustiveness guard is the price-dependent layer kept underneath.
```

### What changed (implemented this session, paper-only)
- **New file `arb_blacklist.json`** + **`optimizer.py` safety layer** (`arb_label_blocked`): a cluster is NEVER labelled an arb if (a) any leg is a multi-candidate **sports tournament** market (`win the … Open/Cup/Championship/…`) or (b) it lacks a Polymarket **negRisk group** (on-chain mutex).
- **Why the old label was unsafe:** a negRisk mutex only guarantees *at most one* YES; the arb math assumes *exactly one* YES from a *complete* field. A tennis draw traded as a 3-of-5 subset (or a 1-leg naked short) silently breaks that — the $70 loss. Even a complete-looking draw is unsafe (a favorite can withdraw/retire).
- **What it blocks:** both 2026-06-06 trades (replay above) — deterministically via the sports pattern, and the existing exhaustiveness/leg-count guard (kept) underneath.
- **How to reverse:** set `"enabled": false` in `arb_blacklist.json` (or delete it) → optimizer falls back to existing-guard-only behavior. The exhaustiveness guard is untouched either way.
- **No over-blocking:** non-sports negRisk clusters (e.g. Fed-rate mutex) still label normally.

---

## 4. Forecasting lanes — where to TRUST more (selective betting)

## Forecasting lanes — selective-betting analysis
_Paper / read-only. Brier = mean squared error (lower better). 'beats' = forecast Brier < crowd Brier._

### Per-source overall (resolved + forecasted)
| source | n | forecast Brier | crowd Brier | paired-win | deflated↓ | verdict |
|---|---|---|---|---|---|---|
| observer | 66 | 0.278 | 0.312 | 61% | 44% | 🟢 beats (not sig.) |
| ollama:qwen3:8b | 5 | 0.292 | 0.300 | 60% | 16% | 🟢 beats (not sig.) |
| weather | 50 | 0.112 | 0.074 | 20% | 9% | 🔴 behind |
| polyllm:openai/gpt-oss-120b | 26 | 0.416 | 0.227 | 31% | 13% | 🔴 behind |
| ensemble | 21 | 0.403 | 0.206 | 19% | 6% | 🔴 behind |

### By category (slices with n≥8)
| source | slice | n | forecast Brier | crowd Brier | Δ (− = beats) |
|---|---|---|---|---|---|
| ensemble | sports | 8 | 0.322 | 0.191 | +0.130 |
| ensemble | other | 13 | 0.453 | 0.215 | +0.238 |
| observer | sports | 25 | 0.166 | 0.212 | -0.046 |
| observer | other | 38 | 0.340 | 0.359 | -0.018 |
| polyllm:openai/gpt-oss-120b | other | 16 | 0.405 | 0.230 | +0.175 |
| polyllm:openai/gpt-oss-120b | sports | 9 | 0.470 | 0.219 | +0.251 |
| weather | weather | 50 | 0.112 | 0.074 | +0.038 |

### By odds bucket (slices with n≥8)
| source | slice | n | forecast Brier | crowd Brier | Δ (− = beats) |
|---|---|---|---|---|---|
| observer | 40-50% | 14 | 0.179 | 0.270 | -0.091 |
| observer | 50-60% | 8 | 0.266 | 0.265 | +0.001 |
| observer | 10-20% | 15 | 0.379 | 0.359 | +0.020 |
| polyllm:openai/gpt-oss-120b | 40-50% | 9 | 0.340 | 0.250 | +0.090 |
| weather | 00-10% | 34 | 0.038 | 0.030 | +0.008 |

### By horizon band (slices with n≥8)
| source | slice | n | forecast Brier | crowd Brier | Δ (− = beats) |
|---|---|---|---|---|---|
| ensemble | 1-7d | 16 | 0.331 | 0.216 | +0.115 |
| observer | 1-7d | 46 | 0.228 | 0.275 | -0.047 |
| observer | 7-30d | 20 | 0.392 | 0.398 | -0.006 |
| polyllm:openai/gpt-oss-120b | 1-7d | 19 | 0.439 | 0.250 | +0.190 |
| weather | ≤1d | 34 | 0.068 | 0.031 | +0.037 |
| weather | 1-7d | 16 | 0.205 | 0.166 | +0.039 |

### By liquidity band (slices with n≥8)
| source | slice | n | forecast Brier | crowd Brier | Δ (− = beats) |
|---|---|---|---|---|---|
| ensemble | n/a | 21 | 0.403 | 0.206 | +0.197 |
| observer | n/a | 66 | 0.278 | 0.312 | -0.034 |
| polyllm:openai/gpt-oss-120b | n/a | 26 | 0.416 | 0.227 | +0.190 |
| weather | n/a | 49 | 0.114 | 0.076 | +0.038 |

### Selective threshold per source (fewer, higher-confidence picks)
_Bet only when |forecast − market| ≥ threshold. edge = crowd Brier − forecast Brier on the subset (+ = good)._
| source | best threshold | subset n | forecast Brier | crowd Brier | edge |
|---|---|---|---|---|---|
| ensemble | ≥0.00 | 21 | 0.403 | 0.206 | -0.197 |
| observer | ≥0.30 | 16 | 0.137 | 0.251 | +0.114 |
| polyllm:openai/gpt-oss-120b | ≥0.00 | 26 | 0.416 | 0.227 | -0.190 |
| weather | ≥0.00 | 50 | 0.112 | 0.074 | -0.038 |

> **Lesson:** OBSERVER beats the crowd overall (Brier 0.278 vs crowd 0.312) and the gain concentrates in **sports**, **40–50% odds**, and **short (1–7d) horizons**. Optimizing for SELECTIVITY: bet OBSERVER only when |forecast−market| ≥ **0.30** → 16 picks, Brier **0.137** vs crowd **0.251** (edge **+0.114**). Bigger models are WORSE: **ensemble** at 0.403 vs crowd 0.206.


---

## 5. The win-quality gate (proposed, now advisory in the daily digest)

A candidate signal only passes when ALL agree: raw edge >0 · stable across ≥3 as-of windows · multi-source (not one wallet/model) · ≥3 INDEPENDENT samples · liquidity ≥ $5k · spread ≤ 0.05 · market structure validated (arb) · source has a proven edge in that category · deflated win-rate lower bound > 55%.
- **Module:** `harvest_quality.win_quality_gate` (cluster-robust: one wallet/model = one source, effective-N = #sources, cluster-bootstrap CI).
- **Daily digest:** `win_quality_brief.py` grades the live candidate → `🛡️ Win-quality:` line in #poly-summary, with the failing reason (one-wallet / unstable / favorite-betting / etc.).
- **Today's grade:** FALSE_POSITIVE — unstable across as-of windows (signs=['+']).

---

## Plain-English summary
- **Strongest real signal:** OBSERVER forecasts on high-divergence picks — bet only when it disagrees with the crowd by ≥0.30 → Brier 0.137 vs 0.251 (edge +0.114), strongest in sports & 40–50% odds. Still small-n; promising, not yet trials-significant.
- **Biggest fake edge:** smart-money copy-trade 'EDGE' (+4.38%, 95.3% win) — ONE wallet, 84% favorites, one as-of date. Swept across 6 windows = -18.71%, sign-flipping, trader reshuffles. **FALSE_POSITIVE.**
- **Worst losing pattern #1 — copy lane (statistical):** one-wallet dependence + favorite-betting (high win-rate, negative EV). The smart_money 'edge' is a single wallet betting deep favorites; the loss is a stats/independence failure, fixed by effective-N + favorite-share gating.
- **Worst losing pattern #2 — arb lane (structural):** non-exhaustive / multi-candidate SPORTS clusters mislabelled as arbs. The $70 French-Open losses were a 1-leg naked short and a 3-of-5 partial draw — a market-structure/labeling failure, NOT favorite-betting — fixed by the exhaustiveness guard + the sports/negRisk arb-label blacklist.
- **Best improvement rule:** treat one wallet/model as ONE source (effective-N = #sources, not #bets) and gate on cross-window stability + favorite-share. This single change kills the copy 'edge' and is now wired as the daily 🛡️ win-quality check. (Plus: sports/negRisk arb-label blacklist.)
- **Worse the bigger the model:** ensemble (0.403) loses to the crowd — don't equate model size with calibration.
- **Next experiment:** grow the OBSERVER selective set — forecast more high-divergence sports / 40–50%-odds markets, and PERSIST liquidity+spread at forecast time (gamma nulls them after resolution, so liquidity breakdowns are currently blind). Re-score in ~2 weeks; the gate passes only if the ≥0.30-divergence edge holds with trials-significance.

---
_Generated by `harvest_report.py`. All lanes paper/read-only._
