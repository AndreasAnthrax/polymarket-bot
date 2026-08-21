#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: The GENERATOR half of the directional lane — the one lane not proven dead. Picks OPEN Polymarket binary markets in the crowd's documented weak spot (uncertain 20-80% band), produces an INDEPENDENT probability forecast for each (default: local Ollama qwen3:8b, free), and logs it to brier_ledger.jsonl in brier_loop's schema. brier_loop.py `score` then grades forecast-Brier vs crowd-Brier with the multiplicity-deflated gate (trials.py). Forecast source is pluggable so the harness outlives any one model.
# @jarvis-why: pnl_decompose showed the real edge is DIRECTIONAL (being right), and the crowd is least-calibrated on uncertain markets — a knowledge race, the one race retail can win. brier_loop could only SCORE injected forecasts; nothing GENERATED them at scale. This closes that loop honestly: the forecaster NEVER sees the market price (independent estimate), so a win is real signal, not anchoring.
# @jarvis-warning: PAPER. No trades. v1 forecaster = pure world-knowledge LLM with a training cutoff → expected to be WEAK on breaking-news markets; that's fine, it's the honest baseline and the harness is reusable for retrieval-augmented sources later. Forecasts are logged, not acted on. Expect NO_EDGE until proven otherwise — the deflated gate in brier_loop is what keeps us honest.
# @jarvis-verify: python3 ~/code/polymarket-bot/forecaster.py forecast --limit 3 --dry-run   (selection only, no LLM/writes)

from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import sys
import urllib.request

import brier_loop as B          # reuse get(), GAMMA, is_binary, parse_json_field, LEDGER, winner_index

OLLAMA = "http://127.0.0.1:11434/api/generate"
POLYLLM = "http://127.0.0.1:8765/chat"     # local PolyLLM HTTP shim (pools Groq/Cerebras/NVIDIA/Gemini/... free tiers, no local RAM)

# Ensemble: average N independent model forecasts (the "multi-model blend" — diversification of
# model error). Logged as forecast_source="ensemble" so brier_loop grades it head-to-head vs the
# crowd AND vs each single model. Members are forecast like any other source; missing ones are
# skipped (degrades gracefully if a shim is down).
ENSEMBLE_MEMBERS = ["polyllm:reasoning", "polyllm:fast", "ollama:qwen3:8b"]

PROMPT = """You are a calibrated superforecaster estimating a prediction-market question.

Question: {q}
This resolves YES if the "{yes}" outcome occurs (vs "{no}").
Resolution deadline: {end}

Think about base rates and the specifics, then give your INDEPENDENT estimate.
You do NOT know the current market price — do not try to guess it.
Be well-calibrated: avoid defaulting to 0.5; use extremes only when truly warranted.

Reply with ONLY this final line and nothing after it:
PROBABILITY: <a number strictly between 0.01 and 0.99>"""


def ollama_forecast(model, q, yes, no, end, timeout=120):
    """Independent P(YES) from a local Ollama model. Returns float in [0.01,0.99] or None."""
    body = json.dumps({"model": model, "stream": False,
                       "options": {"temperature": 0.2},
                       "prompt": PROMPT.format(q=q, yes=yes, no=no, end=end or "unspecified")}).encode()
    try:
        req = urllib.request.Request(OLLAMA, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            txt = json.loads(r.read()).get("response", "")
    except Exception as e:
        print(f"    ollama error: {e}", file=sys.stderr)
        return None
    txt = re.sub(r"<think>.*?</think>", "", txt, flags=re.S)      # strip qwen3 reasoning
    m = re.findall(r"PROBABILITY:\s*([01]?\.\d+|\d?\.?\d+)", txt) or re.findall(r"\b0?\.\d+\b", txt)
    if not m:
        return None
    try:
        p = float(m[-1])
    except Exception:
        return None
    return min(max(p, 0.01), 0.99)


def _parse_prob(txt):
    txt = re.sub(r"<think>.*?</think>", "", txt or "", flags=re.S)
    m = re.findall(r"PROBABILITY:\s*([01]?\.\d+|\d?\.?\d+)", txt) or re.findall(r"\b0?\.\d+\b", txt)
    if not m:
        return None
    try:
        return min(max(float(m[-1]), 0.01), 0.99)
    except Exception:
        return None


def polyllm_forecast(tier, q, yes, no, end, timeout=90):
    """Independent P(YES) via the local PolyLLM shim (cloud-routed, free, no local RAM).
    Returns (prob, model_used) — model_used lets per-source brier scoring judge each real model."""
    body = json.dumps({"tier": tier or "reasoning", "temperature": 0.2, "max_tokens": 500,
                       "caller": "polymarket-forecaster",
                       "messages": [{"role": "user",
                                     "content": PROMPT.format(q=q, yes=yes, no=no, end=end or "unspecified")}]}).encode()
    try:
        req = urllib.request.Request(POLYLLM, data=body, headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            d = json.loads(r.read())
    except Exception as e:
        print(f"    polyllm error: {e}", file=sys.stderr)
        return None, None
    return _parse_prob(d.get("content", "")), d.get("model_used")


def ensemble_forecast(members, q, yes, no, end, market_prob):
    """Average independent member forecasts → one consensus P(YES). Returns (mean, member_probs).
    Skips members that fail; returns (None, []) if none produced a forecast."""
    probs = []
    for mem in members:
        p, _ = make_forecast(mem, q, yes, no, end, market_prob)
        if p is not None:
            probs.append(p)
    if not probs:
        return None, []
    mean = sum(probs) / len(probs)
    return min(max(mean, 0.01), 0.99), probs


def make_forecast(source, q, yes, no, end, market_prob, members=None):
    """Dispatch to the chosen forecast source. Returns (prob, source_label).
    For polyllm the label carries the ACTUAL routed model so per-source brier scoring judges each model.
    Baselines are controls that let brier_loop grade the LLM honestly."""
    if source == "ensemble" or source.startswith("ensemble:"):
        mems = members or ENSEMBLE_MEMBERS
        mean, _ = ensemble_forecast(mems, q, yes, no, end, market_prob)
        return mean, "ensemble"   # stable label so brier_loop accumulates one ensemble series
    if source.startswith("polyllm"):
        tier = source.split(":", 1)[1] if ":" in source else "reasoning"
        p, model = polyllm_forecast(tier, q, yes, no, end)
        return p, (f"polyllm:{model}" if model else "polyllm:?")
    if source.startswith("ollama:"):
        return ollama_forecast(source.split(":", 1)[1], q, yes, no, end), source
    if source == "baseline:market":     # control: echo the crowd → should ~tie its Brier
        return market_prob, source
    if source == "baseline:half":       # control: always 0.5 (uninformative)
        return 0.5, source
    raise SystemExit(f"unknown --source {source}")


def source_family(label):
    """Collapse a forecast_source label to a dedup family. polyllm's routed model varies run-to-run,
    so all polyllm:* share one family; ensemble is its own; ollama:<m>/baseline:<x> are stable."""
    if label.startswith("ensemble"):
        return "ensemble"
    if label.startswith("polyllm"):
        return "polyllm"
    return label


def forecasted_families_by_slug():
    """slug -> set of source FAMILIES already logged with a forecast. Lets multiple sources each
    forecast the same market once (clean head-to-head) while never double-logging one source."""
    out = {}
    try:
        for line in open(B.LEDGER, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            s, slug = r.get("forecast_source"), r.get("slug")
            if s and slug and r.get("forecast_prob") is not None:
                out.setdefault(slug, set()).add(source_family(s))
    except FileNotFoundError:
        pass
    return out


def cmd_forecast(a):
    # one or more sources, all forecasting the SAME selected market set (clean head-to-head)
    sources = [s.strip() for s in a.sources.split(",")] if getattr(a, "sources", "") else [a.source]
    req_families = {source_family(s) for s in sources}
    ens_members = [s.strip() for s in a.members.split(",")] if getattr(a, "members", "") else None

    # 2026-08-21: was limit=200 in one call; gamma caps a page at 100, so the candidate pool
    # this picks uncertain binaries from was half what it looked like. See brier_loop.get_paged.
    ms = B.get_paged(B.GAMMA, {"active": "true", "closed": "false", "order": "volume24hr",
                               "ascending": "false"}, want=200)
    now = dt.datetime.now(dt.timezone.utc)
    done_fam = forecasted_families_by_slug()
    picked, done = [], 0
    for m in ms:
        if done >= a.limit:
            break
        if not B.is_binary(m):
            continue
        slug = m.get("slug")
        # skip a market only when EVERY requested source has already forecasted it
        if slug and req_families.issubset(done_fam.get(slug, set())):
            continue
        try:
            end = dt.datetime.fromisoformat((m.get("endDate") or "").replace("Z", "+00:00"))
        except Exception:
            continue
        days_left = (end - now).total_seconds() / 86400
        if not (a.min_days <= days_left <= a.max_days):
            continue
        op = B.parse_json_field(m.get("outcomePrices")) or []
        outs = B.parse_json_field(m.get("outcomes")) or ["Yes", "No"]
        try:
            mp = float(op[0]) if op else None
        except Exception:
            mp = None
        if mp is None or not (a.min_prob <= mp <= a.max_prob):     # target the crowd's weak spot
            continue
        try:
            vol = float(m.get("volume24hr") or m.get("volume") or 0)
        except Exception:
            vol = 0
        if vol < a.min_vol:
            continue
        picked.append((m, mp, outs, end))
        done += 1

    print(f"selected {len(picked)} open markets (band {a.min_prob}-{a.max_prob}, "
          f"{a.min_days}-{a.max_days}d, vol>={a.min_vol:.0f}); sources={sources}", file=sys.stderr)
    if a.dry_run:
        for m, mp, outs, end in picked:
            need = [s for s in sources if source_family(s) not in done_fam.get(m.get("slug"), set())]
            print(f"  [{mp*100:4.0f}% crowd] {(m.get('question') or '')[:62]}  → {','.join(need)}")
        return 0

    rows, written = [], 0
    for m, mp, outs, end in picked:
        q = m.get("question") or ""
        yes, no = (outs + ["Yes", "No"])[:2]
        already = done_fam.get(m.get("slug"), set())
        for src in sources:
            if source_family(src) in already:   # this source already forecasted this market — don't dup
                continue
            fp, src_label = make_forecast(src, q, yes, no, m.get("endDate"), mp, members=ens_members)
            if fp is None:
                print(f"    (no forecast: {src}) {q[:54]}", file=sys.stderr)
                continue
            ts = now.isoformat()
            rec = {"captured_at": ts, "forecasted_at": ts, "slug": m.get("slug"), "question": q,
                   "market_prob": round(mp, 4), "forecast_prob": round(fp, 4),
                   "forecast_source": src_label, "end_date": m.get("endDate"), "outcome": None}
            rows.append(rec)
            div = fp - mp
            flag = "  <-- big div" if abs(div) >= 0.15 else ""
            print(f"  [{src_label[:20]:20}] crowd {mp*100:4.0f}% | forecast {fp*100:4.0f}% "
                  f"(Δ{div*100:+5.0f}pt){flag}  {q[:48]}")
            written += 1

    if rows:
        with open(B.LEDGER, "a", encoding="utf-8") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
    print(f"\nlogged {written} forecasts across {len(sources)} source(s) on {len(picked)} markets → {B.LEDGER}")
    print("  → grade later with: python3 brier_loop.py score   (deflated-gated vs the crowd)")
    return 0


def cmd_calib(a):
    """Reliability report on already-SCORED forecasts (bonus): are our probabilities calibrated?"""
    rows = [json.loads(l) for l in open(B.LEDGER, encoding="utf-8") if l.strip()] if __import__("os").path.exists(B.LEDGER) else []
    scored = [r for r in rows if r.get("forecast_prob") is not None and r.get("outcome") is not None]
    if not scored:
        print("no scored forecasts yet (need resolutions — run brier_loop.py score after markets resolve)")
        return 0
    print(f"calibration on {len(scored)} resolved forecasts:")
    print(f"  {'forecast band':>14} {'n':>4} {'predicted':>10} {'realized':>9}")
    for lo, hi in [(0.0, 0.2), (0.2, 0.4), (0.4, 0.6), (0.6, 0.8), (0.8, 1.01)]:
        b = [r for r in scored if lo <= r["forecast_prob"] < hi]
        if not b:
            continue
        pred = sum(r["forecast_prob"] for r in b) / len(b)
        real = sum(r["outcome"] for r in b) / len(b)
        print(f"  {lo:.2f}-{hi:.2f}    {len(b):>4} {pred*100:>9.1f}% {real*100:>8.1f}%")
    return 0


def main():
    ap = argparse.ArgumentParser(description="Directional-lane forecaster: generate independent forecasts for brier_loop to grade")
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("forecast")
    f.add_argument("--source", default="polyllm:reasoning",
                   help="single source: polyllm:<tier> (default) | ollama:<model> | ensemble | baseline:market | baseline:half")
    f.add_argument("--sources", default="",
                   help="comma-separated sources that ALL forecast the SAME selected set (clean head-to-head), "
                        "e.g. 'polyllm:reasoning,ensemble'. Overrides --source when set.")
    f.add_argument("--members", default="",
                   help="comma-separated member sources for the ensemble (default: polyllm:reasoning,polyllm:fast,ollama:qwen3:8b)")
    f.add_argument("--limit", type=int, default=15)
    f.add_argument("--min-prob", type=float, default=0.20, help="crowd's uncertain weak-spot band low")
    f.add_argument("--max-prob", type=float, default=0.80, help="band high")
    f.add_argument("--min-days", type=float, default=2)
    f.add_argument("--max-days", type=float, default=45)
    f.add_argument("--min-vol", type=float, default=10000, help="min 24h volume (skip illiquid)")
    f.add_argument("--dry-run", action="store_true", help="show selection only — no LLM calls, no writes")
    sub.add_parser("calib")
    a = ap.parse_args()
    return {"forecast": cmd_forecast, "calib": cmd_calib}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
