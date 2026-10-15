#!/usr/bin/env python3
"""cpi_day.py — pre-registered CPI-release plan (paper only).

  python3 cpi_day.py open    # freeze CPI ladders + paper legs → drill/cpi-<release>.json, sha256 in drill_ledger.jsonl
  python3 cpi_day.py snap    # append a timestamped Fed/CPI price snapshot (run before + after 8:30 ET)
  python3 cpi_day.py grade   # settle ladders + legs from gamma (closed=true); score market Brier per ladder

Why: no strategy has earned the right to bet a data release (all lanes NO_EDGE). This records what the
market believed BEFORE the print, the single rule-based leg strategy v2 flagged (WATCH band, half stake),
and how far the Fed guardians moved AFTER — so the next CPI day is decided on evidence, not vibes.
Not recorded in trials.db (same reason as drill.py: a new family deflates every real lane).
Public GETs only. No orders, no keys.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
import urllib.parse
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from market_data import ipv4_only  # noqa: E402

BOT = Path.home() / "code" / "polymarket-bot"
RELEASE = "2026-10-14"                      # Sept CPI, 08:30 ET
PLAN = BOT / "drill" / "cpi" / f"{RELEASE}.json"   # subdir: drill.py globs drill/*.json
LEDGER = BOT / "drill_ledger.jsonl"
GAMMA = "https://gamma-api.polymarket.com"

LADDERS = {                                  # event title → short key
    "September Inflation US - Monthly": "cpi_mom",
    "September Inflation US - Annual": "cpi_yoy",
    "Core CPI MoM - September 2026": "core_mom",
    "Core CPI YoY - September 2026": "core_yoy",
}
FED = {"fed_oct_hold": "2589812", "fed_dec_hike": "3215008", "fed_cut_mar27": "4617381"}

# Paper legs: ONLY what an existing rule produced. strategy_v2 WATCH (|div| 0.15–0.30) → half stake.
LEGS = [
    {"id": "v2_core_yoy_2.4_NO", "market_id": "4469649", "side": "NO", "stake": 10.0,
     "source": "strategy_v2 WATCH 2026-10-13T12:05Z: OBSERVER 0.25 vs mkt 0.475, div -0.225",
     "why_wrong": "OBSERVER LLM has no CPI nowcast; gate in-sample n=19; -100% on a miss"},
]


def get(path: str):
    req = urllib.request.Request(GAMMA + path, headers={"User-Agent": "cpi_day/1"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def market(mid: str) -> dict:
    m = get(f"/markets/{mid}")
    return {"id": mid, "q": m["question"], "yes": float(json.loads(m["outcomePrices"])[0]),
            "bid": m.get("bestBid"), "ask": m.get("bestAsk"), "closed": bool(m.get("closed"))}


def ladders() -> dict:
    out = {}
    for title, key in LADDERS.items():
        r = get("/public-search?" + urllib.parse.urlencode({"q": title, "limit_per_type": 5}))
        ev = next((e for e in r.get("events", []) if e["title"] == title), None)
        if not ev:
            raise SystemExit(f"NOT_SENSED: ladder '{title}' not found")
        out[key] = [{"id": m["id"], "bucket": m.get("groupItemTitle"),
                     "yes": float(json.loads(m["outcomePrices"])[0]),
                     "bid": m.get("bestBid"), "ask": m.get("bestAsk")}
                    for m in ev["markets"]]
    return out


def now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def ledger_append(row: dict) -> None:
    prev = "GENESIS"
    if LEDGER.exists():
        lines = LEDGER.read_text().strip().splitlines()
        if lines:
            prev = json.loads(lines[-1])["hash"]
    row["prev"] = prev
    row["hash"] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    with LEDGER.open("a") as f:
        f.write(json.dumps(row) + "\n")


def cmd_open() -> None:
    if PLAN.exists():
        raise SystemExit(f"already opened: {PLAN} (pre-registration is one-shot)")
    legs = []
    for leg in LEGS:
        m = market(leg["market_id"])
        ask_yes = float(m["ask"] or m["yes"])
        bid_yes = float(m["bid"] or m["yes"])
        entry = round(1 - bid_yes, 4) if leg["side"] == "NO" else ask_yes   # cross the spread
        legs.append({**leg, "question": m["q"], "entry": entry, "shares": round(leg["stake"] / entry, 2)})
    plan = {"release": RELEASE, "opened_at": now(), "ladders": ladders(), "legs": legs,
            "fed_pre": {k: market(v)["yes"] for k, v in FED.items()}, "snaps": []}
    body = json.dumps({k: plan[k] for k in ("release", "opened_at", "ladders", "legs")}, sort_keys=True)
    plan["sha256"] = hashlib.sha256(body.encode()).hexdigest()
    PLAN.write_text(json.dumps(plan, indent=1))
    ledger_append({"kind": "cpi_open", "date": RELEASE, "at": plan["opened_at"],
                   "slate_sha256": plan["sha256"], "legs": len(legs),
                   "at_risk": sum(l["stake"] for l in legs)})
    print(f"opened {PLAN.name} sha256={plan['sha256'][:16]} legs={len(legs)}")
    for l in legs:
        print(f"  {l['id']}: {l['side']} @ {l['entry']} x{l['shares']} (${l['stake']})")
    for k, v in plan["fed_pre"].items():
        print(f"  {k}: {v}")


def cmd_snap() -> None:
    plan = json.loads(PLAN.read_text())
    snap = {"at": now(), **{k: market(v)["yes"] for k, v in FED.items()}}
    plan["snaps"].append(snap)
    PLAN.write_text(json.dumps(plan, indent=1))
    pre = plan["fed_pre"]
    print(" ".join(f"{k}={snap[k]} ({snap[k] - pre[k]:+.3f})" for k in FED))


def cmd_grade() -> None:
    plan = json.loads(PLAN.read_text())
    if plan.get("graded") and len(plan["graded"]["ladders"]) == len(plan["ladders"]) \
            and all("pnl" in l for l in plan["legs"]):
        print(f"already graded {plan['graded']['at']} — ledger untouched")
        return
    graded = {}
    for key, rows in plan["ladders"].items():
        res = [(r, market(r["id"])) for r in rows]
        if not all(m["closed"] for _, m in res):
            print(f"{key}: not settled yet")
            continue
        won = [r["bucket"] for r, m in res if m["yes"] > 0.5]
        brier = sum((r["yes"] - (1.0 if m["yes"] > 0.5 else 0.0)) ** 2 for r, m in res)
        p_won = next((r["yes"] for r, m in res if m["yes"] > 0.5), None)
        graded[key] = {"winner": won, "pre_prob_of_winner": p_won, "brier": round(brier, 4)}
        print(f"{key}: printed {won} — market had it at {p_won}, Brier {brier:.3f}")
    for leg in plan["legs"]:
        m = market(leg["market_id"])
        if not m["closed"]:
            print(f"{leg['id']}: open")
            continue
        yes_won = m["yes"] > 0.5
        win = yes_won == (leg["side"] == "YES")
        leg["pnl"] = round(leg["shares"] - leg["stake"], 2) if win else -leg["stake"]
        print(f"{leg['id']}: {'WIN' if win else 'LOSS'} {leg['pnl']:+.2f}")
    plan["graded"] = {"at": now(), "ladders": graded}
    PLAN.write_text(json.dumps(plan, indent=1))
    if graded:
        ledger_append({"kind": "cpi_grade", "date": RELEASE, "at": plan["graded"]["at"],
                       "slate_sha256": plan["sha256"], "ladders": graded,
                       "legs_pnl": {l["id"]: l.get("pnl") for l in plan["legs"]}})


def main() -> None:
    ipv4_only()
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["open", "snap", "grade"])
    {"open": cmd_open, "snap": cmd_snap, "grade": cmd_grade}[ap.parse_args().cmd]()


if __name__ == "__main__":
    main()
