#!/usr/bin/env python3
"""drill.py — a one-day, pre-registered paper-trade drill built from every lesson in lessons.md.

Not a strategy test. A drill rehearses the full trade loop against the LIVE market with every rule
the bot learned the hard way enforced as a hard gate, and writes a reason code for every reject so
the slate can be audited. Fills walk the real CLOB ask ladder and pay the market's own taker fee.

  python3 drill.py open      # build today's slate → drill/<date>.json + drill_ledger.jsonl (hash-chained)
  python3 drill.py grade     # settle legs that resolved (gamma closed=true), per-event
  python3 drill.py report    # print every drill's state

Lessons encoded (lessons.md → gate):
  silent-stall          PREFLIGHT: universe size must be sane, homeostasis must not be failing a
                        sensor the drill depends on. Anything unreadable = NOT_SENSED → no drill.
  lookahead             live CLOB book at entry; market must end ≥ min_days out; OBSERVER rows must be
                        today's, contamination_check PASS.
  favorite / longshot   NO band 0.88–0.95 (the probe's tradeable band; above 0.95 the tail eats it,
                        below 0.88 is the inverted-book trap).
  cost-drag             fill = walk asks for the full stake; reject if spread > max_spread or the
                        ladder can't fill; taker fee from the market's own feeSchedule.
  favorite (sports)     Yes/No markets only, no single-game (gameStartTime) markets.
  non-exhaustive /      one leg per event, ≤ max_per_cluster per theme cluster, primaries skipped.
  cluster
  $10k rule / depth     liquidity ≥ $10k AND CLOB depth covers the stake at ≤ max_slippage.
  stale-data            book timestamp must be < 5 min old.

Deliberately NOT recorded in trials.db: every new family raises the Bonferroni N and deflates every
real lane. A drill is practice; its slate hash lives in drill_ledger.jsonl.
Paper only. No orders, no keys, nothing leaves the machine except public GET requests.
"""
from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import sys
from pathlib import Path

import lp_paper as P            # get(), CLOB
import no_carry_scan as S       # fetch_active (keyset-paged)
import paper_lab as L           # _PRIMARY_RE, gamma_by_slug, yes_outcome

BOT = Path.home() / "code" / "polymarket-bot"
DIR = BOT / "drill"
LEDGER = BOT / "drill_ledger.jsonl"

RULES = {
    "version": "2026-10-12.1",
    "bankroll": 500.0,
    "nc_stake": 20.0, "nc_max_legs": 10,
    "nc_min_no": 0.88, "nc_max_no": 0.95,
    "nc_min_days": 3, "nc_max_days": 45,          # ≤45d so the drill grades inside ~6 weeks
    "min_liquidity": 10000.0,
    "max_spread": 0.03, "max_slippage": 0.01,
    "max_per_cluster": 1,                          # 10-12: two midterm NOs = one bet (R House)
    "obs_stake": 10.0, "obs_max_legs": 2,          # unproven lane → half size
    "obs_min_div": 0.30, "obs_min_mkt": 0.10, "obs_max_mkt": 0.90, "obs_max_days": 7,
    "obs_min_liquidity": 1000.0,
    "min_universe": 1500,                          # ≥$10k markets; 10-12 had ~2-3k. 500 = the old bug
    "max_book_age_s": 300,
}
HOMEO_BLOCKING = ("observer_forecasts", "polyllm", "trials_chain")   # sensors the drill relies on


def now() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


EXTRA_CLUSTERS = {"brazil_election": ["Lula", "Brazil", "Bolsonaro", "Tarcísio"]}


def clusters() -> dict:
    cfg = json.loads((BOT / "paper_lab_config.json").read_text())
    books = cfg.get("books", cfg)
    return {**books["no_carry_watch"].get("clusters", {}), **EXTRA_CLUSTERS}


def lp_overlap_clusters(cmap: dict) -> dict:
    """Clusters already carrying inventory in an open lp_forward book → {cluster: lp_slug}.
    Overlap is TAGGED, not rejected: the drill is its own book, but the portfolio read must
    net them (10-12 handoff: read midterm NO-carry and the Senate LP inventory together)."""
    try:
        st = json.loads((BOT / "lp_forward_state.json").read_text())
    except Exception:
        return {}
    out = {}
    for slug in (st.get("books") or st):
        cl = cluster_of(str(slug).replace("-", " "), cmap)
        if cl:
            out[cl] = slug
    return out


def cluster_of(q: str, cmap: dict) -> str | None:
    return next((k for k, ws in cmap.items() if any(w.lower() in q.lower() for w in ws)), None)


def taker_fee(m: dict, price: float, shares: float) -> float:
    """Polymarket feeSchedule: fee = shares · rate · (p(1−p))^exponent  (taker only).
    ASSUMPTION — formula as published for fee-enabled markets; flagged in every slate."""
    sch = m.get("feeSchedule") or {}
    if not m.get("feesEnabled") or not sch:
        return 0.0
    return round(shares * float(sch.get("rate", 0)) * (price * (1 - price)) ** float(sch.get("exponent", 1)), 4)


def walk_asks(token: str, dollars: float) -> dict:
    """Buy `dollars` of token by walking the live ask ladder. Returns fill or reject code."""
    try:
        b = P.get(f"{P.CLOB}/book", {"token_id": token}, t=10)
    except Exception as e:
        return {"reject": "D_BOOK_UNREADABLE", "detail": str(e)[:80]}
    asks = sorted(((float(a["price"]), float(a["size"])) for a in b.get("asks", [])), key=lambda x: x[0])
    bids = sorted((float(x["price"]) for x in b.get("bids", [])), reverse=True)
    if not asks or not bids:
        return {"reject": "D_ONE_SIDED_BOOK"}
    age = now().timestamp() - int(b.get("timestamp", 0)) / 1000
    if age > RULES["max_book_age_s"]:
        return {"reject": "D_STALE_BOOK", "detail": f"{age:.0f}s"}
    best_ask, best_bid = asks[0][0], bids[0]
    spread = round(best_ask - best_bid, 4)
    if spread > RULES["max_spread"]:
        return {"reject": "D_SPREAD", "detail": f"{spread:.3f}"}
    left, shares, cost = dollars, 0.0, 0.0
    for px, sz in asks:
        if px - best_ask > RULES["max_slippage"] + 1e-9:
            break
        take = min(sz, left / px)
        shares += take; cost += take * px; left -= take * px
        if left <= 1e-6:
            break
    if left > 0.01:
        return {"reject": "D_DEPTH", "detail": f"${dollars - left:.2f} of ${dollars:.0f} within {RULES['max_slippage']:.2f}"}
    return {"shares": round(shares, 4), "cost": round(cost, 4), "avg": round(cost / shares, 4),
            "best_ask": best_ask, "best_bid": best_bid, "spread": spread, "book_age_s": round(age)}


def preflight(universe: int) -> list[str]:
    bad = []
    if universe < RULES["min_universe"]:
        bad.append(f"P_UNIVERSE {universe} < {RULES['min_universe']} (fetch_active stall?)")
    try:
        st = json.loads((BOT / "homeostasis_state.json").read_text())
        failing = st.get("failing") or []
        hit = [f for f in failing if any(b in f for b in HOMEO_BLOCKING)]
        if hit:
            bad.append(f"P_HOMEOSTASIS failing {hit}")
    except Exception:
        bad.append("P_HOMEOSTASIS NOT_SENSED")
    return bad


def no_carry_legs(markets: list[dict], rejects: dict) -> list[dict]:
    R, cmap, t0 = RULES, clusters(), now()
    lp = lp_overlap_clusters(cmap)
    pool = []
    for m in markets:
        q = m.get("question") or ""
        def rej(code):
            rejects[code] = rejects.get(code, 0) + 1
        if not m.get("acceptingOrders", True) or not m.get("clobTokenIds"):
            rej("N_NOT_TRADEABLE"); continue
        if float(m.get("liquidityNum") or 0) < R["min_liquidity"]:
            rej("N_LIQUIDITY"); continue
        if L._PRIMARY_RE.search(q):
            rej("N_PRIMARY"); continue
        try:
            outcomes = [o.lower() for o in json.loads(m.get("outcomes") or "[]")]
        except Exception:
            outcomes = []
        if outcomes != ["yes", "no"]:
            rej("N_NOT_YES_NO"); continue          # "NO" on Guo-vs-Cirstea = backing the favourite
        if m.get("gameStartTime"):
            rej("N_SINGLE_GAME"); continue         # single matches: favourite trap + tennis 0.5/0.5 voids
        try:
            days = (dt.datetime.fromisoformat(str(m["endDate"]).replace("Z", "+00:00")) - t0).total_seconds() / 86400
        except Exception:
            rej("N_NO_END_DATE"); continue
        if not (R["nc_min_days"] <= days <= R["nc_max_days"]):
            rej("N_HORIZON"); continue
        bid = float(m.get("bestBid") or 0)
        no_ask = 1 - bid if 0 < bid < 1 else None
        if no_ask is None or not (R["nc_min_no"] <= no_ask <= R["nc_max_no"]):
            rej("N_BAND"); continue
        pool.append((m, days, no_ask, cluster_of(q, cmap)))
    pool.sort(key=lambda t: -float(t[0].get("liquidityNum") or 0))   # liquidity: the one filter losses split on
    legs, events, per_cluster = [], set(), {}
    for m, days, no_ask, cl in pool:
        if len(legs) >= R["nc_max_legs"]:
            break
        ev = ((m.get("events") or [{}])[0] or {}).get("slug") or m["slug"]
        if ev in events:
            rejects["N_SAME_EVENT"] = rejects.get("N_SAME_EVENT", 0) + 1; continue
        if cl and per_cluster.get(cl, 0) >= R["max_per_cluster"]:
            rejects["N_CLUSTER_CAP"] = rejects.get("N_CLUSTER_CAP", 0) + 1; continue
        token = json.loads(m["clobTokenIds"])[1]
        fill = walk_asks(token, R["nc_stake"])
        if "reject" in fill:
            rejects[fill["reject"]] = rejects.get(fill["reject"], 0) + 1; continue
        if not (R["nc_min_no"] <= fill["avg"] <= R["nc_max_no"]):
            rejects["N_BAND_AT_FILL"] = rejects.get("N_BAND_AT_FILL", 0) + 1; continue
        fee = taker_fee(m, fill["avg"], fill["shares"])
        events.add(ev); per_cluster[cl] = per_cluster.get(cl, 0) + 1
        legs.append({"lane": "no_carry", "slug": m["slug"], "question": (m.get("question") or "")[:140],
                     "side": "NO", "event": ev, "cluster": cl, "end_date": m["endDate"],
                     "days": round(days, 1), "liquidity": round(float(m.get("liquidityNum") or 0)),
                     "fee_type": m.get("feeType"), "fee": fee, **fill,
                     "implied_win": fill["avg"], "overlaps": f"lp_forward:{lp[cl]}" if cl in lp else None,
                     "breakeven_win": round((fill["cost"] + fee) / fill["shares"], 4)})
    return legs


def observer_legs(markets_by_slug: dict, rejects: dict) -> list[dict]:
    R, today = RULES, now().date().isoformat()
    rows = []
    for line in (BOT / "brier_ledger.jsonl").read_text().splitlines():
        try:
            r = json.loads(line)
        except Exception:
            continue
        if r.get("forecast_source") == "observer" and str(r.get("forecasted_at", "")).startswith(today):
            rows.append(r)
    legs = []
    for r in sorted(rows, key=lambda r: -abs(float(r.get("divergence") or 0))):
        def rej(code):
            rejects[code] = rejects.get(code, 0) + 1
        if r.get("contamination_check") != "PASS" or r.get("reason_code") != "O_ACCEPTED":
            rej("O_NOT_CLEAN"); continue
        div, mkt = float(r.get("divergence") or 0), float(r.get("crowd_price_at_forecast") or 0)
        if abs(div) < R["obs_min_div"]:
            rej("O_DIVERGENCE"); continue
        if not (R["obs_min_mkt"] <= mkt <= R["obs_max_mkt"]) or float(r.get("time_to_resolution_days") or 99) > R["obs_max_days"]:
            rej("O_V2_GATE"); continue
        m = markets_by_slug.get(r["slug"]) or (S.get(S.GAMMA, {"slug": r["slug"]}) or [None])[0]
        if not m or not m.get("clobTokenIds"):
            rej("O_MARKET_GONE"); continue
        if float(m.get("liquidityNum") or 0) < R["obs_min_liquidity"]:
            rej("O_THIN_BOOK"); continue
        side = "NO" if div < 0 else "YES"
        fill = walk_asks(json.loads(m["clobTokenIds"])[1 if side == "NO" else 0], R["obs_stake"])
        if "reject" in fill:
            rej(fill["reject"]); continue
        fee = taker_fee(m, fill["avg"], fill["shares"])
        p_side = 1 - float(r["observer_probability"]) if side == "NO" else float(r["observer_probability"])
        legs.append({"lane": "observer", "slug": r["slug"], "question": r["question"][:140], "side": side,
                     "event": r["slug"], "cluster": None, "end_date": r.get("end_date"),
                     "days": r.get("time_to_resolution_days"), "liquidity": round(float(m.get("liquidityNum") or 0)),
                     "fee_type": m.get("feeType"), "fee": fee, **fill, "implied_win": fill["avg"],
                     "observer_win": round(p_side, 3), "forecast_id": r.get("forecast_id"),
                     "breakeven_win": round((fill["cost"] + fee) / fill["shares"], 4)})
        if len(legs) >= R["obs_max_legs"]:
            break
    return legs


def prev_hash() -> str:
    if not LEDGER.exists():
        return "GENESIS"
    lines = [l for l in LEDGER.read_text().splitlines() if l.strip()]
    return json.loads(lines[-1])["hash"] if lines else "GENESIS"


def chain(row: dict) -> dict:
    row["prev"] = prev_hash()
    row["hash"] = hashlib.sha256(json.dumps(row, sort_keys=True).encode()).hexdigest()
    with LEDGER.open("a") as f:
        f.write(json.dumps(row) + "\n")
    return row


def cmd_open(a) -> int:
    if a.bankroll:   # resize: stakes scale with bankroll (500 → 20/10 is ~4%/2%; sized-up drills deploy ~90%)
        RULES.update(bankroll=a.bankroll, nc_stake=round(a.bankroll * 0.085, 2),
                     obs_stake=round(a.bankroll * 0.034, 2), version=f"{RULES['version']}+b{a.bankroll:g}")
    date = now().date().isoformat()
    out = DIR / f"{date}.json"
    if out.exists() and not a.force:
        print(f"drill {date} already pre-registered → {out} (slates are immutable; --force only to rebuild before any grade)")
        return 1
    t0 = now()
    markets = S.fetch_active(min_liq=RULES["min_liquidity"], max_rows=25000)
    fetch_s = (now() - t0).total_seconds()
    bad = preflight(len(markets))
    if bad:
        print("DRILL ABORTED — preflight:", *bad, sep="\n  ")
        chain({"kind": "abort", "date": date, "at": now().isoformat(), "preflight": bad})
        return 2
    rejects: dict = {}
    legs = no_carry_legs(markets, rejects)
    legs += observer_legs({m["slug"]: m for m in markets}, rejects)
    spent = sum(l["cost"] + l["fee"] for l in legs)
    slate = {"date": date, "opened_at": now().isoformat(), "rules": RULES, "universe": len(markets),
             "fetch_s": round(fetch_s, 1), "rejects": dict(sorted(rejects.items(), key=lambda kv: -kv[1])),
             "legs": legs, "at_risk": round(spent, 2), "cash": round(RULES["bankroll"] - spent, 2),
             "assumptions": ["taker fee = shares·rate·(p(1−p))^exp from feeSchedule",
                             "fill = walk live asks within max_slippage; no queue/latency modelled",
                             "graded per EVENT; drill is not a trials.db family"],
             "pass_criteria": "NO-carry legs: realized event win-rate ≥ mean breakeven_win. "
                              "OBSERVER legs: Brier(observer) < Brier(fill price). n is tiny — a drill "
                              "rehearses the loop; it cannot prove edge."}
    slate["slate_sha256"] = hashlib.sha256(json.dumps(legs, sort_keys=True).encode()).hexdigest()
    DIR.mkdir(exist_ok=True)
    out.write_text(json.dumps(slate, indent=2))
    chain({"kind": "open", "date": date, "at": slate["opened_at"], "slate_sha256": slate["slate_sha256"],
           "legs": len(legs), "at_risk": slate["at_risk"], "rules_version": RULES["version"]})
    print_slate(slate)
    return 0


def print_slate(s: dict) -> None:
    print(f"DRILL {s['date']}  universe {s['universe']} markets ≥$10k ({s['fetch_s']}s)  "
          f"sha {s['slate_sha256'][:12]}")
    print(f"at risk ${s['at_risk']:.2f} of ${s['rules']['bankroll']:.0f} · {len(s['legs'])} legs")
    for l in s["legs"]:
        extra = f" obs {l['observer_win']:.2f}" if l["lane"] == "observer" else ""
        res = f"  → {l['result']} {l['pnl']:+.2f}" if "result" in l else ""
        print(f"  [{l['lane'][:3]}] {l['side']:3} @{l['avg']:.3f} ×{l['shares']:.1f}  fee ${l['fee']:.3f}  "
              f"BE {l['breakeven_win']:.3f}{extra}  {l['days']}d  {l['cluster'] or '-':15} {l['question'][:58]}"
              f"{'  ⚠LP' if l.get('overlaps') else ''}{res}")
    print("rejects:", ", ".join(f"{k} {v}" for k, v in s["rejects"].items()))


def cmd_grade(a) -> int:
    for p in sorted(DIR.glob("*.json")):
        s = json.loads(p.read_text())
        changed = False
        for l in s["legs"]:
            if "result" in l:
                continue
            m = L.gamma_by_slug(l["slug"])
            y = L.yes_outcome(m) if m else None
            if y is None:
                continue
            won = (y >= 0.99) if l["side"] == "YES" else (y <= 0.01)
            payout = l["shares"] * (y if l["side"] == "YES" else 1 - y)
            l["result"] = "WIN" if won else ("VOID" if 0.01 < y < 0.99 else "LOSS")
            l["pnl"] = round(payout - l["cost"] - l["fee"], 4)
            l["graded_at"] = now().isoformat()
            changed = True
        if changed:
            p.write_text(json.dumps(s, indent=2))
            chain({"kind": "grade", "date": s["date"], "at": now().isoformat(),
                   "graded": sum("result" in l for l in s["legs"]), "legs": len(s["legs"])})
    return cmd_report(a)


def cmd_report(a) -> int:
    files = sorted(DIR.glob("*.json"))
    if not files:
        print("no drills yet — python3 drill.py open"); return 0
    for p in files:
        s = json.loads(p.read_text())
        print_slate(s)
        g = [l for l in s["legs"] if l.get("result") in ("WIN", "LOSS")]
        if g:
            nc = [l for l in g if l["lane"] == "no_carry"]
            if nc:
                wr = sum(l["result"] == "WIN" for l in nc) / len(nc)
                be = sum(l["breakeven_win"] for l in nc) / len(nc)
                print(f"  NO-carry graded {len(nc)}: win {wr:.1%} vs breakeven {be:.1%} → "
                      f"{'PASS' if wr >= be else 'FAIL'} (n={len(nc)}, not evidence)")
            print(f"  realized P&L ${sum(l['pnl'] for l in g):+.2f} on {len(g)} graded legs")
        print()
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open"); o.add_argument("--force", action="store_true")
    o.add_argument("--bankroll", type=float, help="resize the drill (default 500, 10×$20 + 2×$10)")
    sub.add_parser("grade"); sub.add_parser("report")
    a = ap.parse_args()
    return {"open": cmd_open, "grade": cmd_grade, "report": cmd_report}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
