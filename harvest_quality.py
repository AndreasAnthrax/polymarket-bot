#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Shared analytics core + the WIN-QUALITY GATE for the harvested-data lessons system.
#   Turns weeks of harvested copy-trade / forecast / arb data into honest verdicts (EDGE / WEAK_EDGE /
#   FALSE_POSITIVE / NO_EDGE) by (a) enriching markets with gamma metadata (category, liquidity, spread,
#   horizon) in ONE batched+cached call, (b) cluster-robust stats that treat ONE wallet/model as ONE
#   behavioral source (not N independent bets), and (c) a multi-condition gate that only passes a signal
#   when raw-edge + cross-window stability + multi-source + enough INDEPENDENT samples + liquidity +
#   spread + market-structure + source-category-history ALL agree.
# @jarvis-why: The smart_money lane flashed "+4.38% markout, 95.3% win, n=706 → EDGE" — but all 783 rows
#   are ONE wallet (Sharky6999) and 84% were favorites priced >0.90. Treating 706 correlated bets as
#   independent inflated Wilson confidence ~26x. This module encodes "one wallet = one source" so that
#   false edge dies, and reuses trials.py's deflated Wilson for multiplicity.
# @jarvis-warning: PAPER / READ-ONLY analytics. Network: read-only gamma /markets (batched, cached to
#   gamma_meta_cache.json — closed-market metadata is immutable so the cache is permanently valid).
#   Never trades, never mutates any ledger or live state. The gate is ADVISORY.
# @jarvis-verify: python3 ~/code/polymarket-bot/harvest_quality.py --selftest

from __future__ import annotations

import argparse
import datetime as dt
import json
import random
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

try:
    import trials  # deflated Wilson + multiplicity (optional; falls back to raw Wilson)
except Exception:
    trials = None

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
GAMMA = "https://gamma-api.polymarket.com/markets"
BOT_DIR = Path.home() / "code" / "polymarket-bot"
GAMMA_META_CACHE = BOT_DIR / "gamma_meta_cache.json"

# ── Gate thresholds (advisory; tune here) ─────────────────────────────────────
MIN_EFF_N = 3          # need ≥3 INDEPENDENT sources (distinct wallets/models), not 3 bets
MIN_WINDOWS = 3        # need ≥3 as-of windows agreeing in sign for "stable"
MIN_LIQUIDITY = 5_000  # USD; thinner books aren't realistically copyable at the quoted price
MAX_SPREAD = 0.05      # wider spread ⇒ the quoted edge evaporates into slippage
FAVORITE_HI = 0.90     # a fill at/above this is a "favorite" bet
FAVORITE_MAX_SHARE = 0.60  # >60% favorite fills = favorite-betting trap (high win%, negative EV)
BOOTSTRAP_ITERS = 2000
_RNG_SEED = 8675309    # fixed → reproducible bootstrap


# ── gamma metadata enrichment (batched + cached) ──────────────────────────────

def _get(url, params=None, t=30):
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def _load_cache(path: Path) -> dict:
    try:
        return json.loads(path.read_text())
    except Exception:
        return {}


def _winner_idx(outcome_prices):
    if isinstance(outcome_prices, str):
        try:
            outcome_prices = json.loads(outcome_prices)
        except Exception:
            return None
    if not outcome_prices:
        return None
    try:
        vals = [float(x) for x in outcome_prices]
    except Exception:
        return None
    return vals.index(max(vals)) if max(vals) > 0.99 else None


def _fnum(m, *keys):
    for k in keys:
        v = m.get(k)
        if v in (None, ""):
            continue
        try:
            return float(v)
        except Exception:
            continue
    return None


def _meta_from_market(m: dict) -> dict:
    return {
        "slug": m.get("slug"),
        "conditionId": m.get("conditionId"),
        "category": m.get("category"),
        "liquidity": _fnum(m, "liquidityNum", "liquidity"),
        "volume": _fnum(m, "volumeNum", "volume"),
        "spread": _fnum(m, "spread"),
        "end_date": m.get("endDate"),
        "closed": bool(m.get("closed")),
        "winner_idx": _winner_idx(m.get("outcomePrices")),
    }


def _store(cache_d, m) -> None:
    meta = _meta_from_market(m)
    if meta["conditionId"]:
        cache_d[f"cid:{meta['conditionId']}"] = meta
    if meta["slug"]:
        cache_d[f"slug:{meta['slug']}"] = meta


def _fetch_chunk(cache_d, param, part, chunk) -> None:
    """Fetch one chunk by `param` (condition_ids|slug). gamma purges RESOLVED markets from its default
    endpoint, so we try the bare query first, then retry the still-missing ids with closed=true."""
    base = {param: part, "limit": str(chunk * 2)}
    for extra in ({}, {"closed": "true"}):
        try:
            ms = _get(GAMMA, {**base, **extra})
        except Exception:
            ms = None
        for m in ms or []:
            _store(cache_d, m)
        time.sleep(0.02)


def fetch_market_meta(condition_ids=None, slugs=None, cache=GAMMA_META_CACHE, chunk=50) -> dict:
    """Return {key -> meta} where key is 'cid:<conditionId>' and/or 'slug:<slug>'. Batched gamma
    fetch; cached to disk. Closed-market metadata is immutable → cache permanently valid, so a
    multi-as-of sweep re-fetches nothing on the 2nd..Kth date."""
    cache_d = _load_cache(cache)
    cids = [c for c in (condition_ids or []) if c and f"cid:{c}" not in cache_d]
    slugset = [s for s in (slugs or []) if s and f"slug:{s}" not in cache_d]
    before = len(cache_d)

    for i in range(0, len(cids), chunk):
        _fetch_chunk(cache_d, "condition_ids", cids[i:i + chunk], chunk)
    for i in range(0, len(slugset), chunk):
        _fetch_chunk(cache_d, "slug", slugset[i:i + chunk], chunk)

    if len(cache_d) != before:
        try:
            cache.write_text(json.dumps(cache_d))
        except Exception:
            pass
    return cache_d


# ── lightweight feature helpers ───────────────────────────────────────────────

def odds_bucket(p) -> str:
    try:
        p = float(p)
    except Exception:
        return "n/a"
    lo = int(min(max(p, 0.0), 0.999) * 10) * 10
    return f"{lo:02d}-{lo + 10}%"


def horizon_days(ts, end_date) -> float | None:
    """ts = unix seconds (fill/forecast time); end_date = ISO string. Returns days to resolution."""
    if not end_date:
        return None
    try:
        ed = dt.datetime.fromisoformat(end_date.replace("Z", "+00:00"))
        if isinstance(ts, str):
            t0 = dt.datetime.fromisoformat(ts.replace("Z", "+00:00"))
        else:
            t0 = dt.datetime.fromtimestamp(float(ts), dt.timezone.utc)
        return round((ed - t0).total_seconds() / 86400.0, 2)
    except Exception:
        return None


def horizon_band(days) -> str:
    if days is None:
        return "n/a"
    if days <= 1:
        return "≤1d"
    if days <= 7:
        return "1-7d"
    if days <= 30:
        return "7-30d"
    return ">30d"


def liquidity_band(liq) -> str:
    if liq is None:
        return "n/a"
    if liq < 5_000:
        return "<5k"
    if liq < 25_000:
        return "5-25k"
    if liq < 100_000:
        return "25-100k"
    return ">100k"


_CATEGORY_KEYWORDS = {
    "sports": ["nba", "nfl", "mlb", "nhl", "ufc", "soccer", "fifa", "world cup", "champions league",
               "premier league", "tennis", "wimbledon", "roland garros", "french open", "us open",
               "australian open", "golf", "masters", "pga", " f1", "grand prix", "super bowl",
               "playoff", "finals", "championship", "match", "wins the", "win the title"],
    "crypto": ["bitcoin", "btc", "ethereum", "eth", "solana", "crypto", "$btc", "$eth", "altcoin"],
    "politics": ["election", "president", "senate", "congress", "nominee", "governor", "prime minister",
                 "parliament", "vote", "democrat", "republican", "poll"],
    "econ": ["fed", "interest rate", "inflation", "cpi", "gdp", "recession", "rate cut", "rate hike",
             "jobs report", "unemployment"],
    "weather": ["temperature", "temp ", "°c", "°f", "rain", "snow", "hurricane", "weather"],
    "pop": ["movie", "box office", "award", "oscar", "grammy", "album", "tweet", "spotify", "netflix"],
}


def category_of(question, gamma_cat=None) -> str:
    """Prefer gamma's category; else keyword-heuristic on the question text."""
    if gamma_cat:
        return str(gamma_cat).strip().lower()
    q = (question or "").lower()
    for cat, kws in _CATEGORY_KEYWORDS.items():
        if any(k in q for k in kws):
            return cat
    return "other"


# ── cluster-robust stats: "one wallet/model = one source" ─────────────────────

def _pnl(p):
    return float(p.get("pnl") or 0.0)


def _deployed(p):
    return float(p.get("copy_value") or p.get("deployed") or 0.0)


def _fill(p):
    v = p.get("entry")
    if v is None:
        v = p.get("fill_price")
    try:
        return float(v)
    except Exception:
        return None


def effective_n(positions, key="wallet") -> int:
    return len({p.get(key) for p in positions if p.get(key) is not None})


def cluster_aggregate(positions, key="wallet") -> list[dict]:
    """Collapse each source (wallet/model) to ONE record. This is the unit of independence."""
    by = defaultdict(list)
    for p in positions:
        by[p.get(key)].append(p)
    out = []
    for k, ps in by.items():
        dep = sum(_deployed(x) for x in ps)
        pnl = sum(_pnl(x) for x in ps)
        wins = sum(1 for x in ps if _pnl(x) > 0)
        out.append({
            key: k, "n": len(ps), "wins": wins, "deployed": dep, "pnl": pnl,
            "markout": (pnl / dep) if dep > 1e-9 else 0.0,
            "winrate": (wins / len(ps)) if ps else 0.0,
        })
    return out


def pooled_markout(positions) -> float:
    dep = sum(_deployed(p) for p in positions)
    return (sum(_pnl(p) for p in positions) / dep) if dep > 1e-9 else 0.0


def favorite_share(positions, hi=FAVORITE_HI) -> float:
    fills = [f for f in (_fill(p) for p in positions) if f is not None]
    if not fills:
        return 0.0
    return sum(1 for f in fills if f >= hi) / len(fills)


def cluster_bootstrap_markout(positions, key="wallet", iters=BOOTSTRAP_ITERS) -> tuple[float, float]:
    """Resample SOURCES (wallets) with replacement — NOT positions — and recompute pooled markout.
    Returns (point_estimate, 5th_percentile). With one wallet the distribution is degenerate (lo==point),
    which is itself the FALSE_POSITIVE signal."""
    groups = defaultdict(list)
    for p in positions:
        groups[p.get(key)].append(p)
    keys = list(groups)
    point = pooled_markout(positions)
    if len(keys) <= 1:
        return point, point  # degenerate — cannot estimate cross-source variance
    rng = random.Random(_RNG_SEED)
    samples = []
    for _ in range(iters):
        pick = [rng.choice(keys) for _ in keys]
        pool = []
        for k in pick:
            pool.extend(groups[k])
        samples.append(pooled_markout(pool))
    samples.sort()
    lo = samples[max(0, int(0.05 * len(samples)) - 1)]
    return point, lo


def deflated_lower(winrate, eff_n, lane, test_id) -> float:
    """Wilson lower bound on win-rate at effective-N (#sources), deflated for multiplicity via trials.py."""
    if trials is None:
        # plain one-sided Wilson at z=1.645
        import math
        n = max(1, eff_n)
        z = 1.645
        denom = 1 + z * z / n
        center = (winrate + z * z / (2 * n)) / denom
        margin = (z / denom) * math.sqrt(winrate * (1 - winrate) / n + z * z / (4 * n * n))
        return max(0.0, center - margin)
    try:
        N = trials.family_N(lane, test_id)
        return trials.wilson_lower_deflated(winrate, max(1, eff_n), N)
    except Exception:
        return trials.wilson_lower(winrate, max(1, eff_n))


# ── the edge rubric ───────────────────────────────────────────────────────────

def classify_edge(pooled_mk, window_signs, eff_n, single_source, fav_share, deflated_lo) -> str:
    """window_signs = list[bool] (markout>0 per as-of window). single_source = (eff_n<=1)."""
    if pooled_mk <= 0:
        return "NO_EDGE"
    n_windows = len(window_signs)
    stable = n_windows >= MIN_WINDOWS and all(window_signs)  # sign-consistent across windows
    sign_flips = n_windows >= 2 and not (all(window_signs) or not any(window_signs))
    if single_source or fav_share >= FAVORITE_MAX_SHARE or sign_flips:
        return "FALSE_POSITIVE"
    if eff_n < MIN_EFF_N or deflated_lo <= 0.55 or not stable:
        return "WEAK_EDGE"
    if deflated_lo > 0.55 and stable and eff_n >= MIN_EFF_N:
        return "EDGE"
    return "WEAK_EDGE"


# ── THE GATE (deliverable #4; advisory, NOT wired into any executor) ───────────

def win_quality_gate(candidate: dict) -> dict:
    """Grade one candidate signal. Returns {pass, verdict, reasons[], checks{}}.
    candidate keys (all optional, missing ⇒ that check is skipped as 'unknown'):
      pooled_markout, window_signs[list[bool]], eff_n, fav_share, median_liquidity,
      median_spread, category, source, source_category_history(bool),
      market_structure_ok(bool|None, arb-only), deflated_lo.
    """
    c = candidate
    eff_n = int(c.get("eff_n", 0))
    single = eff_n <= 1
    mk = float(c.get("pooled_markout", 0.0))
    signs = c.get("window_signs", [])
    fav = float(c.get("fav_share", 0.0))
    liq = c.get("median_liquidity")
    spr = c.get("median_spread")
    dlo = float(c.get("deflated_lo", 0.0))

    verdict = classify_edge(mk, signs, eff_n, single, fav, dlo)

    checks, reasons = {}, []

    def add(name, ok, why):
        checks[name] = ok
        if not ok:
            reasons.append(why)

    add("raw_edge_positive", mk > 0, f"raw markout ≤0 ({mk*100:+.2f}%)")
    add("stable_across_windows", len(signs) >= MIN_WINDOWS and all(signs),
        f"unstable across as-of windows (signs={['+' if s else '-' for s in signs]})")
    add("multi_source", not single,
        f"single-source dependence (effective-N={eff_n} — correlated bets from one wallet/model)")
    add("enough_independent_samples", eff_n >= MIN_EFF_N,
        f"too few INDEPENDENT samples (effective-N={eff_n} < {MIN_EFF_N})")
    add("not_favorite_heavy", fav < FAVORITE_MAX_SHARE,
        f"favorite-betting pattern ({fav*100:.0f}% of fills ≥{FAVORITE_HI} — high win%, negative EV)")
    if liq is not None:
        add("liquidity_ok", liq >= MIN_LIQUIDITY, f"thin liquidity (${liq:,.0f} < ${MIN_LIQUIDITY:,})")
    if spr is not None:
        add("spread_ok", spr <= MAX_SPREAD, f"wide spread ({spr:.3f} > {MAX_SPREAD}) — edge lost to slippage")
    if c.get("market_structure_ok") is not None:
        add("market_structure_validated", bool(c["market_structure_ok"]),
            "non-exhaustive / unproven market structure (mutex≠exhaustive)")
    if c.get("source_category_history") is not None:
        add("source_has_category_edge", bool(c["source_category_history"]),
            f"source '{c.get('source')}' has no proven advantage in category '{c.get('category')}'")
    add("significance", dlo > 0.55, f"deflated win-rate lower bound {dlo*100:.1f}% ≤ 55% (not significant)")

    passed = verdict == "EDGE" and all(checks.values())
    return {"pass": passed, "verdict": verdict, "reasons": reasons, "checks": checks,
            "eff_n": eff_n, "pooled_markout": mk, "fav_share": fav}


# ── selftest ──────────────────────────────────────────────────────────────────

def _selftest() -> int:
    print("harvest_quality selftest")
    print("=" * 60)
    led = BOT_DIR / "smart_money_ledger.jsonl"
    if not led.exists():
        print("  no smart_money_ledger.jsonl — skipping real-data check"); return 1
    rows = [json.loads(l) for l in led.read_text().splitlines() if l.strip()]
    settled = [r for r in rows if r.get("status") == "settled"]
    eff_n = effective_n(settled, "wallet")
    agg = cluster_aggregate(settled, "wallet")
    mk = pooled_markout(settled)
    fav = favorite_share(settled)
    point, lo = cluster_bootstrap_markout(settled, "wallet")
    wr = sum(1 for r in settled if r.get("win")) / max(1, len(settled))
    dlo = deflated_lower(wr, eff_n, "smart_money_selftest", "all")
    print(f"  settled positions: {len(settled)}   effective-N (wallets): {eff_n}")
    print(f"  traders: {[a['wallet'] for a in agg]}")
    print(f"  pooled markout: {mk*100:+.2f}%   bootstrap5%: {lo*100:+.2f}% (degenerate if 1 wallet)")
    print(f"  favorite share (fills≥{FAVORITE_HI}): {fav*100:.0f}%   raw win-rate: {wr*100:.1f}%")
    print(f"  deflated win-rate lower bound @ eff-N={eff_n}: {dlo*100:.1f}%")
    cand = {"pooled_markout": mk, "window_signs": [True], "eff_n": eff_n, "fav_share": fav,
            "deflated_lo": dlo, "source": "Sharky6999", "category": "mixed"}
    g = win_quality_gate(cand)
    print(f"\n  GATE verdict: {g['verdict']}   pass={g['pass']}")
    for r in g["reasons"]:
        print(f"    ✗ {r}")
    ok = g["verdict"] == "FALSE_POSITIVE" and not g["pass"]
    print(f"\n  selftest {'PASS ✅ (single-wallet edge correctly killed)' if ok else 'FAIL ❌'}")
    return 0 if ok else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Win-quality shared core + gate (paper/read-only)")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return _selftest()
    ap.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
