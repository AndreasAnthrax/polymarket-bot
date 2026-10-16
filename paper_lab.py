#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Multi-book paper lab for market-type experiments. Keeps the old arb paper sim
#   frozen as evidence while running fresh isolated paper books from existing scan outputs.
# @jarvis-warning: PAPER ONLY. Public reads, local JSON state, no wallet, no orders, no private key.
# @jarvis-verify: python3 ~/code/polymarket-bot/paper_lab.py --dry-run && cat ~/code/polymarket-bot/paper_lab_summary.txt
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import random
import re
import tempfile
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
CONFIG = BOT / "paper_lab_config.json"
BUDGET = BOT / "paper_lab_budget.json"
BOOK_DIR = BOT / "paper_books"
SUMMARY_JSON = BOT / "paper_lab_summary.json"
SUMMARY_TXT = BOT / "paper_lab_summary.txt"
LEDGER = BOT / "paper_lab_ledger.jsonl"
SCAN_SUMMARY = BOT / "scan_summary.txt"
PMXT = BOT / "pmxt_readonly_snapshot.json"
STRATEGY = BOT / "strategy_v2_decisions.jsonl"
TRADES = BOT / "trades.json"
WORLD_INTEL = BOT / "world_intel_snapshot.json"
DECISION_LAYER = BOT / "daily_decision_layer.json"
GAMMA = "https://gamma-api.polymarket.com/markets"

FORCE_DEFS = [
    {
        "id": "macro_rates",
        "label": "Macro / rates force",
        "books": {"macro_guarded"},
        "themes": {"central_banks", "world_economies", "oil_energy", "iran_war", "russia_ukraine", "china_taiwan"},
    },
    {
        "id": "liquidity_arb",
        "label": "Liquidity / arb force",
        "books": {"arb_live"},
        "themes": {"arb"},
    },
    {
        "id": "crowd_whale",
        "label": "Crowd / whale force",
        "books": {"crypto_micro_whale", "observer_divergence"},
        "themes": {"crypto_microstructure", "observer", "crowd"},
    },
    {
        "id": "vol_tail",
        "label": "Volatility / tail-risk force",
        "books": {"tail_risk_5_25"},
        "themes": {"tail_risk", "iran_war", "russia_ukraine"},
    },
    {
        "id": "risk_veto",
        "label": "Risk veto / stale-data force",
        "books": {"no_carry_watch"},
        "themes": {"stale", "risk_veto"},
    },
]


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc).replace(microsecond=0)


def today() -> str:
    return dt.date.today().isoformat()


def iso_date_prefix(value: Any) -> str:
    return str(value or "")[:10]


def atomic_write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + ".", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def read_json(path: Path, default: Any) -> Any:
    try:
        return json.loads(path.read_text())
    except Exception:
        return default


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    rows = []
    for line in path.read_text(errors="replace").splitlines():
        if not line.strip():
            continue
        try:
            obj = json.loads(line)
        except Exception:
            continue
        if isinstance(obj, dict):
            rows.append(obj)
    return rows


def fnum(value: Any, default: float = 0.0) -> float:
    try:
        if value is None:
            return default
        return float(value)
    except Exception:
        return default


def parse_amount(value: Any) -> float:
    text = str(value or "").replace("$", "").replace(",", "").strip()
    return max(0.0, fnum(text))


def load_budget() -> dict[str, Any]:
    data = read_json(BUDGET, {})
    if not isinstance(data, dict):
        data = {}
    amount = parse_amount(data.get("daily_amount"))
    return {
        "daily_amount": round(amount, 2),
        "updated_at": data.get("updated_at"),
        "note": data.get("note") or "manual daily paper capital",
        "allocation_mode": data.get("allocation_mode") or "weighted_by_active_books",
    }


def save_budget(amount: float, note: str | None = None) -> dict[str, Any]:
    budget = {
        "daily_amount": round(max(0.0, amount), 2),
        "updated_at": now_utc().isoformat(),
        "note": note or "manual daily paper capital",
        "allocation_mode": "weighted_by_active_books",
    }
    atomic_write(BUDGET, json.dumps(budget, indent=2, sort_keys=True) + "\n")
    return budget


def state_path(book_id: str) -> Path:
    return BOOK_DIR / f"{book_id}_state.json"


def initial_state(book_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    return {
        "book_id": book_id,
        "label": cfg.get("label", book_id),
        "version": 1,
        "starting_bankroll": fnum(cfg.get("starting_bankroll"), 500.0),
        "bankroll": fnum(cfg.get("starting_bankroll"), 500.0),
        "realized_pnl": 0.0,
        "peak_bankroll": fnum(cfg.get("starting_bankroll"), 500.0),
        "max_drawdown": 0.0,
        "open_positions": [],
        "closed_positions": [],
        "history": [],
        "last_run_date": None,
        "last_run_at": None,
    }


def load_state(book_id: str, cfg: dict[str, Any]) -> dict[str, Any]:
    path = state_path(book_id)
    if not path.exists():
        return initial_state(book_id, cfg)
    state = read_json(path, initial_state(book_id, cfg))
    base = initial_state(book_id, cfg)
    for key, value in base.items():
        state.setdefault(key, value)
    return state


def save_state(book_id: str, state: dict[str, Any]) -> None:
    atomic_write(state_path(book_id), json.dumps(state, indent=2, sort_keys=True) + "\n")


def gamma_by_slug(slug: str) -> dict[str, Any] | None:
    if not slug:
        return None
    params = urllib.parse.urlencode({"slug": slug, "closed": "true"})
    req = urllib.request.Request(f"{GAMMA}?{params}", headers={"User-Agent": "paper-lab/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as response:
            rows = json.loads(response.read().decode("utf-8", "replace"))
        if isinstance(rows, list) and rows:
            return rows[0]
    except Exception:
        return None
    return None


def yes_outcome(market: dict[str, Any]) -> float | None:
    if not market or not market.get("closed"):
        return None
    raw = market.get("outcomePrices")
    try:
        prices = json.loads(raw) if isinstance(raw, str) else raw
        if not prices:
            return None
        return fnum(prices[0])
    except Exception:
        return None


def settle(state: dict[str, Any], fee_rate: float) -> list[dict[str, Any]]:
    settled: list[dict[str, Any]] = []
    still_open: list[dict[str, Any]] = []
    for pos in state.get("open_positions", []):
        market = gamma_by_slug(pos.get("slug", ""))
        outcome_yes = yes_outcome(market or {})
        if outcome_yes is None:
            still_open.append(pos)
            continue
        side = pos.get("side", "YES")
        entry = max(fnum(pos.get("entry_price")), 0.0001)
        stake = fnum(pos.get("stake"))
        side_outcome = outcome_yes if side == "YES" else 1.0 - outcome_yes
        payout = stake / entry * side_outcome
        pnl = round(payout - stake - (stake * fee_rate), 4)
        closed = dict(pos)
        closed.update({
            "status": "settled",
            "resolved_at": now_utc().isoformat(),
            "outcome_yes": round(outcome_yes, 4),
            "realized_pnl": pnl,
            "realized_return": round(pnl / stake, 4) if stake else 0.0,
        })
        settled.append(closed)
    state["open_positions"] = still_open
    if settled:
        state["closed_positions"] = (state.get("closed_positions", []) + settled)[-200:]
        pnl = sum(fnum(p.get("realized_pnl")) for p in settled)
        state["bankroll"] = round(fnum(state.get("bankroll")) + pnl, 4)
        state["realized_pnl"] = round(fnum(state.get("realized_pnl")) + pnl, 4)
        state["peak_bankroll"] = max(fnum(state.get("peak_bankroll")), fnum(state.get("bankroll")))
        peak = max(fnum(state.get("peak_bankroll")), 0.0001)
        dd = max(0.0, (peak - fnum(state.get("bankroll"))) / peak)
        state["max_drawdown"] = max(fnum(state.get("max_drawdown")), round(dd, 4))
    return settled


def pmxt_markets() -> list[dict[str, Any]]:
    snap = read_json(PMXT, {})
    themes = snap.get("themes", {}) if isinstance(snap, dict) else {}
    rows: list[dict[str, Any]] = []
    if isinstance(themes, dict):
        for theme_rows in themes.values():
            if isinstance(theme_rows, list):
                rows.extend([r for r in theme_rows if isinstance(r, dict)])
    return rows


def candidate_key(book_id: str, candidate: dict[str, Any]) -> str:
    slug = candidate.get("slug") or candidate.get("id") or candidate.get("question") or "unknown"
    side = candidate.get("side", "YES")
    return f"{book_id}:{side}:{slug}"


def candidate_from_market(book_id: str, market: dict[str, Any], side: str, reason: str, stake: float) -> dict[str, Any]:
    yes = fnum(market.get("yes"))
    entry = yes if side == "YES" else 1.0 - yes
    return {
        "book_id": book_id,
        "slug": market.get("slug") or market.get("id"),
        "question": market.get("question") or "(untitled)",
        "theme": market.get("theme"),
        "side": side,
        "entry_price": round(entry, 4),
        "stake": stake,
        "liquidity": fnum(market.get("liquidity")),
        "source": "pmxt_readonly_snapshot.json",
        "reason": reason,
    }


def pmxt_price_by_slug() -> dict[str, float]:
    out: dict[str, float] = {}
    for market in pmxt_markets():
        slug = str(market.get("slug") or market.get("id") or "")
        yes = fnum(market.get("yes"), -1.0)
        if slug and 0.0 < yes < 1.0:
            out[slug] = yes
    return out


# 2026-10-12: the old `pmxt_no_carry` source selected YES>=0.85 and bought NO — i.e. 3-14c
# longshots, the INVERSE of NO-carry. Its +65% was one ticket (Pelino RI primary NO @ 0.085).
# This source reads live gamma and applies what 171 resolved no_carry_ledger rows say:
#   liquidity >= $10k        13/18 losses sit below it
#   NO entry 0.88-0.97       0.80-0.88 realized 66.7% vs 86.6% implied; >0.97 has no carry left
#   no primaries/nominations 3 of 5 event losses ≥$10k; subset mean −3.85%/leg (FORWARD TEST —
#                            this cut was chosen after seeing the losses)
#   one leg per event        the World Cup was 22 legs of one outcome
# Entry is the executable NO ask (1 − YES best bid), not the mid.
_PRIMARY_RE = re.compile(r"primary|nominee|nomination|caucus", re.I)
_LIVE_CACHE: list[dict[str, Any]] | None = None


def live_gamma_markets() -> list[dict[str, Any]]:
    global _LIVE_CACHE
    if _LIVE_CACHE is None:
        import no_carry_scan
        try:
            # Full >=$10k universe (~17k markets, ~70s); callers elsewhere get the top 3,000.
            _LIVE_CACHE = no_carry_scan.fetch_active(min_liq=10000.0, max_rows=25000)
        except Exception:
            _LIVE_CACHE = []
    return _LIVE_CACHE


def gamma_yes_price(market: dict[str, Any]) -> float | None:
    try:
        outs = [str(o).lower() for o in json.loads(market.get("outcomes") or "[]")]
        prices = [float(x) for x in json.loads(market.get("outcomePrices") or "[]")]
    except Exception:
        return None
    if outs != ["yes", "no"] or len(prices) != 2:
        return None
    return prices[0]


def live_price_by_slug() -> dict[str, float]:
    out: dict[str, float] = {}
    for market in live_gamma_markets():
        yes = gamma_yes_price(market)
        if market.get("slug") and yes is not None and 0.0 < yes < 1.0:
            out[market["slug"]] = yes
    return out


def observer_regime(max_age_days: int = 3) -> str | None:
    """Latest MARKET OBSERVER regime (observer_intake.py). None when missing or stale — a gene must not
    sit out on an unmeasured regime."""
    try:
        snap = json.loads((BOT / "market_observer_snapshot.json").read_text())
        age = (now_utc().date() - dt.date.fromisoformat(snap["date"])).days
        return snap.get("regime") if age <= max_age_days else None
    except Exception:
        return None


def live_no_carry_candidates(book_id: str, cfg: dict[str, Any], stake: float) -> list[dict[str, Any]]:
    # genome locus skip_risk_off (2026-10-16): no NEW entries on a risk-off day; open legs are untouched.
    if cfg.get("skip_risk_off") and observer_regime() == "risk_off":
        return []
    lo = fnum(cfg.get("min_no"), 0.88)
    hi = fnum(cfg.get("max_no"), 0.97)
    liq_floor = fnum(cfg.get("min_liquidity"), 10000.0)
    min_days = fnum(cfg.get("min_days"), 3.0)
    max_days = fnum(cfg.get("max_days"), 120.0)
    skip_primaries = bool(cfg.get("skip_primaries", True))
    clusters = cfg.get("clusters") or {}
    now = now_utc()
    rows = []
    for m in live_gamma_markets():
        yes = gamma_yes_price(m)
        question = m.get("question") or ""
        if yes is None or not m.get("slug") or not m.get("acceptingOrders", True):
            continue
        if skip_primaries and _PRIMARY_RE.search(question):
            continue
        liq = fnum(m.get("liquidityNum") or m.get("liquidity"))
        if liq < liq_floor:
            continue
        try:
            end = dt.datetime.fromisoformat(str(m.get("endDate")).replace("Z", "+00:00"))
        except Exception:
            continue
        days = (end - now).total_seconds() / 86400
        if not (min_days <= days <= max_days):
            continue
        bid = fnum(m.get("bestBid"), -1.0)
        entry = 1.0 - bid if 0.0 < bid < 1.0 else min(1.0 - yes + 0.01, 0.999)
        if not (lo <= entry <= hi):
            continue
        event = ((m.get("events") or [{}])[0] or {}).get("slug") or m["slug"]
        cluster = next((name for name, words in clusters.items()
                        if any(w.lower() in question.lower() for w in words)), None)
        rows.append({
            "book_id": book_id,
            "slug": m["slug"],
            "question": question[:160],
            "theme": "no_carry",
            "side": "NO",
            "entry_price": round(entry, 4),
            "stake": stake,
            "liquidity": liq,
            "event": event,
            "cluster": cluster,
            "end_date": m.get("endDate"),
            "days_at_entry": round(days, 1),
            "annualized_carry": round(((1.0 - entry) / entry) * 365.0 / max(days, 1.0), 4),
            "source": "gamma_live",
            "reason": f"NO-carry: NO ask {entry:.3f}, liq ${liq:,.0f}, {days:.0f}d",
        })
    if cfg.get("pick_order") == "seeded":
        # genome books: a seeded random sample of THIS gene's eligible set, so each gene's results
        # estimate its own filter. Liquidity order made every gene buy the same top markets.
        rows.sort(key=lambda r: r["slug"])
        random.Random(f"{cfg.get('pick_seed', book_id)}|{today()}").shuffle(rows)
    else:
        # Deepest books first: liquidity is the one filter the losses actually separate on.
        rows.sort(key=lambda r: r["liquidity"], reverse=True)
    out, seen_events = [], set()
    for r in rows:
        if r["event"] in seen_events:
            continue
        seen_events.add(r["event"])
        out.append(r)
    return out


def mark_open_positions(state: dict[str, Any], marks: dict[str, float]) -> None:
    marked_at = now_utc().isoformat()
    for pos in state.get("open_positions", []):
        slug = str(pos.get("slug") or "")
        yes = marks.get(slug)
        side = pos.get("side", "YES")
        if yes is None or side not in {"YES", "NO"}:
            continue
        current = yes if side == "YES" else 1.0 - yes
        entry = max(fnum(pos.get("entry_price")), 0.0001)
        stake = fnum(pos.get("stake"))
        current_value = (stake / entry) * current if stake else 0.0
        unrealized = current_value - stake
        pos["current_price"] = round(current, 4)
        pos["current_value"] = round(current_value, 4)
        pos["unrealized_pnl"] = round(unrealized, 4)
        pos["unrealized_return"] = round(unrealized / stake, 4) if stake else 0.0
        pos["live_change_pct"] = round(((current / entry) - 1.0) * 100.0, 3)
        pos["marked_at"] = marked_at


def build_candidates(book_id: str, cfg: dict[str, Any]) -> list[dict[str, Any]]:
    source = cfg.get("source")
    stake = fnum(cfg.get("stake"), 5.0)
    if source == "pmxt_tail":
        lo = fnum(cfg.get("min_yes"), 0.05)
        hi = fnum(cfg.get("max_yes"), 0.25)
        liq = fnum(cfg.get("min_liquidity"), 100000.0)
        rows = [m for m in pmxt_markets()
                if lo <= fnum(m.get("yes"), -1) <= hi and fnum(m.get("liquidity")) >= liq]
        rows.sort(key=lambda r: (fnum(r.get("liquidity")), abs(fnum(r.get("one_day_change")))), reverse=True)
        return [candidate_from_market(book_id, m, "YES", "liquid tail-risk YES band", stake) for m in rows]
    if source == "pmxt_macro":
        themes = set(cfg.get("themes", []))
        liq = fnum(cfg.get("min_liquidity"), 10000.0)
        rows = [m for m in pmxt_markets()
                if m.get("theme") in themes and fnum(m.get("liquidity")) >= liq and fnum(m.get("yes"), -1) > 0]
        rows.sort(key=lambda r: (abs(fnum(r.get("one_day_change"))), fnum(r.get("liquidity"))), reverse=True)
        return [candidate_from_market(book_id, m, "YES", "macro/geopolitical watched row", stake) for m in rows]
    if source == "live_no_carry":
        return live_no_carry_candidates(book_id, cfg, stake)
    if source == "pmxt_momentum":
        liq = fnum(cfg.get("min_liquidity"), 1000.0)
        move = fnum(cfg.get("min_abs_change"), 0.01)
        lo = fnum(cfg.get("min_yes"), 0.03)
        hi = fnum(cfg.get("max_yes"), 0.97)
        rows = [m for m in pmxt_markets()
                if fnum(m.get("liquidity")) >= liq
                and lo <= fnum(m.get("yes"), -1) <= hi
                and abs(fnum(m.get("one_day_change"))) >= move]
        rows.sort(key=lambda r: (abs(fnum(r.get("one_day_change"))), fnum(r.get("liquidity"))), reverse=True)
        out = []
        for market in rows:
            change = fnum(market.get("one_day_change"))
            side = "YES" if change >= 0 else "NO"
            out.append(candidate_from_market(
                book_id,
                market,
                side,
                f"risk momentum {change:+.2%} 1d move",
                stake,
            ))
        return out
    if source == "pmxt_spicy_tail":
        liq = fnum(cfg.get("min_liquidity"), 250.0)
        move = fnum(cfg.get("min_abs_change"), 0.02)
        low_hi = fnum(cfg.get("low_yes_max"), 0.20)
        high_lo = fnum(cfg.get("high_yes_min"), 0.80)
        rows = [m for m in pmxt_markets()
                if fnum(m.get("liquidity")) >= liq
                and abs(fnum(m.get("one_day_change"))) >= move
                and (fnum(m.get("yes"), -1) <= low_hi or fnum(m.get("yes"), -1) >= high_lo)]
        rows.sort(key=lambda r: (abs(fnum(r.get("one_day_change"))) * 2.0, fnum(r.get("liquidity"))), reverse=True)
        out = []
        for market in rows:
            yes = fnum(market.get("yes"))
            change = fnum(market.get("one_day_change"))
            side = "YES" if change >= 0 else "NO"
            if yes >= high_lo:
                side = "NO" if change < 0 else "YES"
            out.append(candidate_from_market(
                book_id,
                market,
                side,
                f"spicy tail chase {change:+.2%} 1d move",
                stake,
            ))
        return out
    if source == "strategy_v2":
        rows = [r for r in read_jsonl(STRATEGY)
                if r.get("decision") in ("ENTER", "WATCH")
                and r.get("status") in ("open", "shadow")
                and iso_date_prefix(r.get("decided_at")) == today()]
        rows.sort(key=lambda r: r.get("decided_at") or "", reverse=True)
        out = []
        for row in rows:
            entry = fnum(row.get("entry_price"))
            if entry <= 0:
                continue
            out.append({
                "book_id": book_id,
                "slug": row.get("slug"),
                "question": row.get("question") or "(untitled)",
                "theme": row.get("category"),
                "side": row.get("side") or "YES",
                "entry_price": round(entry, 4),
                "stake": stake,
                "liquidity": fnum(row.get("liquidity")),
                "source": "strategy_v2_decisions.jsonl",
                "reason": row.get("reason_code") or "strategy v2 paper row",
            })
        return out
    if source == "trades":
        rows = read_json(TRADES, [])
        if not isinstance(rows, list):
            rows = []
        out = []
        for idx, opp in enumerate(rows):
            net = fnum(opp.get("net_profit_pct"))
            if net < fnum(cfg.get("min_net_profit_pct"), 3.0):
                continue
            out.append({
                "book_id": book_id,
                "slug": f"arb-{today()}-{idx}",
                "question": f"{opp.get('type', 'ARB')} cluster {opp.get('cluster_size', '?')}",
                "theme": "arb",
                "side": "BASKET",
                "entry_price": 1.0,
                "stake": stake,
                "liquidity": 0.0,
                "source": "trades.json",
                "reason": f"optimizer net {net:.2f}%",
                "unsettleable": True,
            })
        return out
    if source == "watchlist_whale":
        profiles = cfg.get("watch_profiles", [])
        if not isinstance(profiles, list):
            profiles = []
        out = []
        for profile in profiles:
            if not isinstance(profile, dict):
                continue
            handle = profile.get("handle") or profile.get("address") or "unknown whale"
            style = profile.get("style") or "microstructure watch"
            out.append({
                "book_id": book_id,
                "slug": f"watch-{str(handle).lower()}",
                "question": f"Watch {handle}: {style}",
                "theme": "crypto_microstructure",
                "side": "WATCH",
                "entry_price": fnum(profile.get("paper_entry_price"), 0.5),
                "stake": stake,
                "liquidity": fnum(profile.get("observed_volume")),
                "source": "paper_lab_config.json",
                "reason": profile.get("guardrail") or "watch-only whale evidence lane",
                "unsettleable": True,
                "watch_handle": handle,
                "watch_address": profile.get("address"),
            })
        return out
    return []


def open_new_positions(state: dict[str, Any], book_id: str, cfg: dict[str, Any], dry_run: bool) -> list[dict[str, Any]]:
    already = {p.get("key") for p in state.get("open_positions", []) + state.get("closed_positions", [])}
    max_open = int(cfg.get("max_open", 10))
    max_new = int(cfg.get("max_new_per_run", 3))
    free_slots = max(0, max_open - len(state.get("open_positions", [])))
    held_events = {p.get("event") for p in state.get("open_positions", []) if p.get("event")}
    # Distinct events can still share one outcome (every midterm market settles on 11/3).
    max_per_cluster = int(cfg.get("max_per_cluster", 0))
    held_clusters: dict[str, int] = {}
    for p in state.get("open_positions", []):
        if p.get("cluster"):
            held_clusters[p["cluster"]] = held_clusters.get(p["cluster"], 0) + 1
    # Books flagged cap_to_bankroll never commit more than they hold (no phantom leverage).
    cash = fnum(state.get("bankroll")) - sum(fnum(p.get("stake")) for p in state.get("open_positions", []))
    opened = []
    for cand in build_candidates(book_id, cfg):
        if len(opened) >= min(max_new, free_slots):
            break
        key = candidate_key(book_id, cand)
        if key in already:
            continue
        if cand.get("event") and cand["event"] in held_events:
            continue
        if max_per_cluster and cand.get("cluster") and held_clusters.get(cand["cluster"], 0) >= max_per_cluster:
            continue
        if cfg.get("cap_to_bankroll") and fnum(cand.get("stake")) > cash:
            break
        if fnum(cand.get("entry_price")) <= 0 or fnum(cand.get("entry_price")) >= 1:
            continue
        pos = {
            **cand,
            "key": key,
            "opened_at": now_utc().isoformat(),
            "opened_date": today(),
            "status": "open",
        }
        opened.append(pos)
        held_events.add(cand.get("event"))
        if cand.get("cluster"):
            held_clusters[cand["cluster"]] = held_clusters.get(cand["cluster"], 0) + 1
        cash -= fnum(cand.get("stake"))
    if opened and not dry_run:
        state["open_positions"] = state.get("open_positions", []) + opened
    return opened


def sized_book_configs(books: dict[str, Any], budget: dict[str, Any], lane_groups: dict[str, Any] | None = None) -> dict[str, Any]:
    daily = fnum(budget.get("daily_amount"))
    if daily <= 0:
        return books
    if lane_groups:
        sized: dict[str, Any] = {}
        for group_id, group in lane_groups.items():
            if not isinstance(group, dict):
                continue
            pct = max(fnum(group.get("allocation_pct")), 0.0)
            group_budget = daily * pct
            grouped = {
                book_id: cfg for book_id, cfg in books.items()
                if isinstance(cfg, dict) and cfg.get("lane_group", "core") == group_id
            }
            for book_id, cfg in _weighted_sized_books(grouped, group_budget).items():
                copy = dict(cfg)
                copy["lane_group"] = group_id
                sized[book_id] = copy
        leftovers = {book_id: cfg for book_id, cfg in books.items() if book_id not in sized}
        if leftovers:
            sized.update(_weighted_sized_books(leftovers, daily * 0.05))
        return {**books, **sized}
    return _weighted_sized_books(books, daily)


def _weighted_sized_books(books: dict[str, Any], daily: float) -> dict[str, Any]:
    weighted: list[tuple[str, dict[str, Any], float]] = []
    for book_id, cfg in books.items():
        if not isinstance(cfg, dict):
            continue
        weight = max(fnum(cfg.get("weight"), 1.0), 0.0)
        if weight > 0:
            weighted.append((book_id, cfg, weight))
    total_weight = sum(weight for _, _, weight in weighted)
    if total_weight <= 0:
        return books
    sized: dict[str, Any] = {}
    for book_id, cfg, weight in weighted:
        copy = dict(cfg)
        max_new = max(int(copy.get("max_new_per_run", 1)), 1)
        per_book_budget = daily * (weight / total_weight)
        max_per_position = fnum(copy.get("max_position_stake"), per_book_budget)
        min_per_position = fnum(copy.get("min_position_stake"), 1.0)
        stake = min(per_book_budget / max_new, max_per_position)
        copy["stake"] = round(max(stake, min_per_position), 2)
        copy["daily_allocation"] = round(per_book_budget, 2)
        sized[book_id] = copy
    return {**books, **sized}


def summarize_book(book_id: str, state: dict[str, Any], opened: list[dict[str, Any]], settled: list[dict[str, Any]]) -> dict[str, Any]:
    closed = state.get("closed_positions", [])
    wins = sum(1 for p in closed if fnum(p.get("realized_pnl")) > 0)
    losses = sum(1 for p in closed if fnum(p.get("realized_pnl")) < 0)
    open_stake = sum(fnum(p.get("stake")) for p in state.get("open_positions", []))
    unrealized_pnl = sum(fnum(p.get("unrealized_pnl")) for p in state.get("open_positions", []))
    current_value = sum(fnum(p.get("current_value"), fnum(p.get("stake"))) for p in state.get("open_positions", []))
    bankroll = fnum(state.get("bankroll"))
    start = max(fnum(state.get("starting_bankroll")), 0.0001)
    if len(closed) >= 20 and wins / max(len(closed), 1) >= 0.58 and fnum(state.get("realized_pnl")) > 0:
        verdict = "promising"
    elif fnum(state.get("realized_pnl")) < -0.05 * start:
        verdict = "veto"
    elif state.get("open_positions") or closed:
        verdict = "learning"
    else:
        verdict = "cold"
    return {
        "id": book_id,
        "label": state.get("label", book_id),
        "bankroll": round(bankroll, 4),
        "starting_bankroll": round(start, 4),
        "realized_pnl": round(fnum(state.get("realized_pnl")), 4),
        "unrealized_pnl": round(unrealized_pnl, 4),
        "live_pnl": round(fnum(state.get("realized_pnl")) + unrealized_pnl, 4),
        "return_pct": round((bankroll / start - 1.0) * 100.0, 3),
        "max_drawdown": fnum(state.get("max_drawdown")),
        "open_count": len(state.get("open_positions", [])),
        "open_stake": round(open_stake, 4),
        "current_value": round(current_value, 4),
        "settled_count": len(closed),
        "wins": wins,
        "losses": losses,
        "win_rate": round(wins / len(closed), 4) if closed else None,
        "opened_today": len(opened),
        "settled_today": len(settled),
        "verdict": verdict,
        "last_action": action_text(opened, settled),
        "open_positions": state.get("open_positions", [])[-8:],
    }


def position_date(pos: dict[str, Any], *keys: str) -> str:
    for key in keys:
        value = pos.get(key)
        if value:
            return iso_date_prefix(value)
    return ""


def in_period(date_text: str, start: dt.date | None) -> bool:
    if start is None:
        return True
    try:
        return dt.date.fromisoformat(date_text[:10]) >= start
    except Exception:
        return False


def period_row(label: str, days: int | None, states: dict[str, dict[str, Any]], daily_amount: float) -> dict[str, Any]:
    start = None if days is None else dt.date.today() - dt.timedelta(days=days - 1)
    open_positions: list[dict[str, Any]] = []
    closed_positions: list[dict[str, Any]] = []
    for state in states.values():
        open_positions.extend(state.get("open_positions", []))
        closed_positions.extend(state.get("closed_positions", []))
    period_open = [p for p in open_positions if in_period(position_date(p, "opened_date", "opened_at"), start)]
    period_closed = [p for p in closed_positions if in_period(position_date(p, "resolved_at", "opened_date", "opened_at"), start)]
    allocated = sum(fnum(p.get("stake")) for p in period_open + period_closed)
    realized = sum(fnum(p.get("realized_pnl")) for p in period_closed)
    open_stake = sum(fnum(p.get("stake")) for p in period_open)
    unrealized = sum(fnum(p.get("unrealized_pnl")) for p in period_open)
    planned = daily_amount * (days or max(1, len({position_date(p, "opened_date", "opened_at") for p in open_positions + closed_positions if position_date(p, "opened_date", "opened_at")})))
    return {
        "id": label.lower().replace(" ", "_"),
        "label": label,
        "days": days,
        "planned_capital": round(planned, 2),
        "allocated": round(allocated, 2),
        "open_stake": round(open_stake, 2),
        "realized_pnl": round(realized, 4),
        "unrealized_pnl": round(unrealized, 4),
        "live_pnl": round(realized + unrealized, 4),
        "generated": round(realized, 4),
        "return_pct": round((realized / allocated) * 100.0, 3) if allocated else 0.0,
        "opened": len(period_open),
        "settled": len(period_closed),
    }


def period_summaries(states: dict[str, dict[str, Any]], daily_amount: float) -> list[dict[str, Any]]:
    return [
        period_row("Today", 1, states, daily_amount),
        period_row("7D", 7, states, daily_amount),
        period_row("30D", 30, states, daily_amount),
        period_row("All", None, states, daily_amount),
    ]


def lane_group_summaries(books: list[dict[str, Any]], lane_groups: dict[str, Any], daily_amount: float) -> list[dict[str, Any]]:
    out = []
    for group_id, group in lane_groups.items():
        if not isinstance(group, dict):
            continue
        group_books = [book for book in books if book.get("lane_group") == group_id]
        allocation = daily_amount * fnum(group.get("allocation_pct"))
        realized = sum(fnum(book.get("realized_pnl")) for book in group_books)
        unrealized = sum(fnum(book.get("unrealized_pnl")) for book in group_books)
        open_stake = sum(fnum(book.get("open_stake")) for book in group_books)
        out.append({
            "id": group_id,
            "label": group.get("label") or group_id.replace("_", " ").title(),
            "allocation_pct": round(fnum(group.get("allocation_pct")), 4),
            "daily_allocation": round(allocation, 2),
            "description": group.get("description") or "",
            "book_count": len(group_books),
            "open_stake": round(open_stake, 2),
            "realized_pnl": round(realized, 4),
            "unrealized_pnl": round(unrealized, 4),
            "live_pnl": round(realized + unrealized, 4),
        })
    return out


def scan_sources() -> list[dict[str, Any]]:
    sources = [
        ("pmxt", "PMXT read-only", PMXT),
        ("strategy_v2", "Strategy v2", STRATEGY),
        ("world_intel", "World intel / central banks", WORLD_INTEL),
        ("decision_layer", "Decision layer", DECISION_LAYER),
        ("arb_optimizer", "Arb optimizer", TRADES),
    ]
    out = []
    for source_id, label, path in sources:
        exists = path.exists()
        modified_at = None
        if exists:
            modified_at = dt.datetime.fromtimestamp(path.stat().st_mtime, dt.timezone.utc).replace(microsecond=0).isoformat()
        out.append({
            "id": source_id,
            "label": label,
            "file": path.name,
            "exists": exists,
            "modified_at": modified_at,
        })
    return out


def source_age_hours(source_id: str, sources: list[dict[str, Any]]) -> float | None:
    for source in sources:
        if source.get("id") != source_id or not source.get("modified_at"):
            continue
        try:
            stamp = dt.datetime.fromisoformat(str(source["modified_at"]))
            return max(0.0, (now_utc() - stamp).total_seconds() / 3600.0)
        except Exception:
            return None
    return None


def watch_profiles(books: dict[str, Any]) -> list[dict[str, Any]]:
    profiles: list[dict[str, Any]] = []
    for book_id, cfg in books.items():
        if not isinstance(cfg, dict) or cfg.get("source") != "watchlist_whale":
            continue
        for raw in cfg.get("watch_profiles", []):
            if not isinstance(raw, dict):
                continue
            observed_pnl = fnum(raw.get("observed_pnl"))
            observed_volume = fnum(raw.get("observed_volume"))
            profiles.append({
                "id": str(raw.get("address") or raw.get("handle") or book_id).lower(),
                "book_id": book_id,
                "handle": raw.get("handle") or "unknown",
                "address": raw.get("address"),
                "profile_url": raw.get("profile_url"),
                "style": raw.get("style") or "microstructure watch",
                "tier": raw.get("tier"),
                "observed_volume": round(observed_volume, 2),
                "observed_pnl": round(observed_pnl, 2),
                "roi_proxy": round(observed_pnl / observed_volume, 4) if observed_volume else None,
                "guardrail": raw.get("guardrail") or "watch-only; do not copy without follow-lag tests",
                "status": "quarantined_watch",
            })
    return profiles


def factor_forces(summaries: list[dict[str, Any]], sources: list[dict[str, Any]], profiles: list[dict[str, Any]]) -> list[dict[str, Any]]:
    by_id = {book.get("id"): book for book in summaries}
    total_stake = max(sum(fnum(book.get("open_stake")) for book in summaries), 0.0001)
    stale_hours = max(
        [age for age in (source_age_hours("pmxt", sources), source_age_hours("world_intel", sources), source_age_hours("decision_layer", sources)) if age is not None],
        default=0.0,
    )
    out = []
    for definition in FORCE_DEFS:
        books = [by_id[book_id] for book_id in definition["books"] if book_id in by_id]
        positions = [pos for book in books for pos in book.get("open_positions", [])]
        theme_hits = sum(1 for pos in positions if pos.get("theme") in definition["themes"])
        exposure = sum(fnum(book.get("open_stake")) for book in books)
        realized = sum(fnum(book.get("realized_pnl")) for book in books)
        learning = sum(1 for book in books if book.get("verdict") == "learning")
        veto = sum(1 for book in books if book.get("verdict") == "veto")
        cold = sum(1 for book in books if book.get("verdict") == "cold")
        score = min(100.0, (exposure / total_stake) * 70.0 + theme_hits * 6.0 + learning * 8.0)
        if definition["id"] == "crowd_whale":
            score = min(100.0, score + len(profiles) * 14.0)
        if definition["id"] == "risk_veto":
            score = min(100.0, score + veto * 25.0 + cold * 6.0 + min(stale_hours * 3.0, 35.0))
        status = "quiet"
        if score >= 65:
            status = "dominant"
        elif score >= 30:
            status = "active"
        elif definition["id"] == "risk_veto" and stale_hours >= 6:
            status = "stale_watch"
        evidence = []
        if positions:
            evidence.append(f"{len(positions)} open paper evidence rows")
        if exposure > 0:
            evidence.append(f"${exposure:.2f} open stake")
        if realized:
            evidence.append(f"{realized:+.2f} realized P&L")
        if definition["id"] == "crowd_whale" and profiles:
            evidence.append(f"{len(profiles)} quarantined whale profile")
        if definition["id"] == "risk_veto" and stale_hours:
            evidence.append(f"oldest key source age {stale_hours:.1f}h")
        if not evidence:
            evidence.append("no active evidence yet")
        out.append({
            "id": definition["id"],
            "label": definition["label"],
            "score": round(score, 1),
            "status": status,
            "open_stake": round(exposure, 2),
            "realized_pnl": round(realized, 4),
            "driver_books": [book["id"] for book in books],
            "evidence": evidence[:4],
        })
    out.sort(key=lambda row: row["score"], reverse=True)
    return out


def action_text(opened: list[dict[str, Any]], settled: list[dict[str, Any]]) -> str:
    if opened and settled:
        return f"opened {len(opened)}, settled {len(settled)}"
    if opened:
        return f"opened {len(opened)}"
    if settled:
        return f"settled {len(settled)}"
    return "no change"


def run(dry_run: bool = False, daily_budget: float | None = None) -> dict[str, Any]:
    cfg = read_json(CONFIG, {})
    books = cfg.get("books", {}) if isinstance(cfg, dict) else {}
    # genome.py's living genes run as extra books (generated file; the bank is genome/genes.json).
    genome_books = read_json(BOT / "genome" / "books.json", {})
    if isinstance(genome_books, dict):
        books = {**books, **{k: v for k, v in genome_books.items() if k not in books}}
    lane_groups = cfg.get("lane_groups", {}) if isinstance(cfg, dict) else {}
    if not isinstance(lane_groups, dict):
        lane_groups = {}
    fee_rate = fnum(cfg.get("fee_rate"), 0.02) if isinstance(cfg, dict) else 0.02
    budget = load_budget()
    if daily_budget is not None:
        budget = save_budget(daily_budget) if not dry_run else {**budget, "daily_amount": round(max(0.0, daily_budget), 2)}
    books = sized_book_configs(books, budget, lane_groups)
    marks = pmxt_price_by_slug()
    if any(isinstance(b, dict) and b.get("source") == "live_no_carry" for b in books.values()):
        marks.update(live_price_by_slug())
    summaries = []
    run_rows = []
    states: dict[str, dict[str, Any]] = {}
    for book_id, book_cfg in books.items():
        state = load_state(book_id, book_cfg)
        state["label"] = book_cfg.get("label", state.get("label", book_id))
        settled = settle(state, fee_rate)
        already_ran_today = state.get("last_run_date") == today()
        opened = [] if already_ran_today else open_new_positions(state, book_id, book_cfg, dry_run=dry_run)
        mark_open_positions(state, marks)
        if dry_run and opened:
            mark_open_positions({"open_positions": opened}, marks)
        if not dry_run:
            state["last_run_date"] = today()
            state["last_run_at"] = now_utc().isoformat()
            state["history"] = (state.get("history", []) + [{
                "date": today(),
                "bankroll": state.get("bankroll"),
                "open": len(state.get("open_positions", [])),
                "settled": len(state.get("closed_positions", [])),
                "opened": len(opened),
                "settled_today": len(settled),
            }])[-120:]
            save_state(book_id, state)
        states[book_id] = state
        summary = summarize_book(book_id, state, opened, settled)
        summary["daily_allocation"] = fnum(book_cfg.get("daily_allocation"))
        summary["lane_group"] = book_cfg.get("lane_group", "core")
        summaries.append(summary)
        run_rows.append({"book": book_id, "opened": opened, "settled": settled})
    sources = scan_sources()
    profiles = watch_profiles(books)
    payload = {
        "date": today(),
        "generated_at": now_utc().isoformat(),
        "mode": "paper_lab_multi_book",
        "source_note": "Paper-only multi-book experiments from local scan outputs. No wallet, no orders. Whale profiles are watch-only evidence, not copy-trade signals.",
        "dry_run": dry_run,
        "capital_plan": budget,
        "periods": period_summaries(states, fnum(budget.get("daily_amount"))),
        "lane_groups": lane_group_summaries(summaries, lane_groups, fnum(budget.get("daily_amount"))),
        "scan_sources": sources,
        "watch_profiles": profiles,
        "factor_forces": factor_forces(summaries, sources, profiles),
        "books": summaries,
    }
    return payload


def text_summary(payload: dict[str, Any]) -> str:
    books = payload.get("books", [])
    lines = [
        f"PAPER LAB - {payload.get('date')}",
        "PAPER ONLY - isolated market-type books. No wallet, no orders.",
        "",
        f"Daily paper capital: ${payload.get('capital_plan', {}).get('daily_amount', 0):.2f}",
        f"Books: {len(books)}",
    ]
    for period in payload.get("periods", []):
        lines.append(
            f"  {period['label']}: realized ${period['generated']:.2f} | "
            f"live ${period.get('live_pnl', period['generated']):+.2f} | "
            f"allocated ${period['allocated']:.2f} | open ${period['open_stake']:.2f}"
        )
    if payload.get("lane_groups"):
        lines.append("Lane groups:")
        for group in payload["lane_groups"]:
            lines.append(
                f"  - {group['label']}: ${group['daily_allocation']:.2f}/day | "
                f"open ${group['open_stake']:.2f} | live ${group['live_pnl']:+.2f}"
            )
    if payload.get("factor_forces"):
        lines.append("Forces:")
        for force in payload["factor_forces"]:
            lines.append(
                f"  - {force['label']}: {force['status']} {force['score']:.1f}/100 | "
                f"open ${force['open_stake']:.2f} | {force['evidence'][0]}"
            )
    for book in books:
        lines.append(
            f"  - {book['label']}: {book['verdict']} | bank ${book['bankroll']:.2f} "
            f"({book['return_pct']:+.2f}%) | open {book['open_count']} "
            f"${book['open_stake']:.2f} | live ${book.get('live_pnl', book['realized_pnl']):+.2f} "
            f"| settled {book['settled_count']} | {book['last_action']}"
        )
    lines.append("")
    lines.append("[PAPER_LAB] " + " ".join(f"{b['id']}={b['verdict']}:open{b['open_count']}" for b in books))
    return "\n".join(lines) + "\n"


def append_scan_summary(text: str) -> None:
    if not SCAN_SUMMARY.exists():
        return
    existing = SCAN_SUMMARY.read_text(errors="replace")
    section = "\n\n-------- paper lab --------\n" + text
    atomic_write(SCAN_SUMMARY, existing.rstrip() + section)


def main() -> int:
    parser = argparse.ArgumentParser(description="Run multi-book Polymarket paper lab")
    parser.add_argument("command", nargs="?", default="run", choices=["run", "report"])
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--daily-budget", type=parse_amount, help="Manual daily paper capital amount, e.g. 1000")
    args = parser.parse_args()

    payload = run(dry_run=args.dry_run or args.command == "report", daily_budget=args.daily_budget)
    text = text_summary(payload)
    if not args.dry_run and args.command != "report":
        atomic_write(SUMMARY_JSON, json.dumps(payload, indent=2, sort_keys=True) + "\n")
        atomic_write(SUMMARY_TXT, text)
    if not args.dry_run and args.command != "report":
        with LEDGER.open("a") as f:
            f.write(json.dumps(payload, sort_keys=True) + "\n")
        append_scan_summary(text)
    print(text, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
