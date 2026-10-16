#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: FORWARD paper LP. lp_paper.py replays the past; this one posts paper quotes NOW
#   and settles them against what the live market actually does next: fills from the real 1-minute
#   price path, reward share from the real book, settlement from the real outcome.
# @jarvis-why: 2026-10-12 — LP rewards is the only lane whose sims stayed green, but every number
#   behind it is a replay or Monte-Carlo. A sim can't fail a lane; a forward book can.
# @jarvis-warning: PAPER ONLY. No wallet, no orders. Two deliberate modelling choices, both stated
#   so nobody reads the result as better than it is:
#     * FILLS: a quote fills only when the price trades THROUGH its level (we join the back of a
#       deep queue, so a touch is not a fill). That counts every adverse fill and misses benign
#       queue-front ones — a pessimistic spread-capture model.
#     * REWARDS: Polymarket's quadratic score ((v-s)/v)^2 * size, sampled from the live book once per
#       run. Our share = our Qmin / (book Qmin + ours). The real denominator is per-maker and
#       per-minute; this is an estimate and is labelled as one.
# @jarvis-verify: python3 ~/code/polymarket-bot/lp_forward.py run && cat ~/code/polymarket-bot/lp_forward_brief.txt

from __future__ import annotations

import argparse
import datetime as dt
import json
import time
from pathlib import Path

import lp_paper as P   # reuse get(), CLOB, GAMMA

BOT = Path.home() / "code" / "polymarket-bot"
STATE = BOT / "lp_forward_state.json"
LEDGER = BOT / "lp_forward_ledger.jsonl"
BRIEF = BOT / "lp_forward_brief.txt"
SINGLE_SIDED_DIVISOR = 3.0   # Polymarket: one-sided quoting scores Q/3 while 0.10 <= mid <= 0.90


MAX_LOSS_FRAC = 0.25   # pull quotes once a book has lost this share of its capital


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {"books": {}}


def save_state(state: dict) -> None:
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n")
    tmp.replace(STATE)


def log(row: dict) -> None:
    with LEDGER.open("a") as f:
        f.write(json.dumps({"ts": now_utc().isoformat(), **row}) + "\n")


def score(dist_c: float, size: float, v: float) -> float:
    return ((v - dist_c) / v) ** 2 * size if dist_c < v else 0.0


def qmin(q_bid: float, q_ask: float, mid: float) -> float:
    if 0.10 <= mid <= 0.90:
        return max(min(q_bid, q_ask), max(q_bid, q_ask) / SINGLE_SIDED_DIVISOR)
    return min(q_bid, q_ask)


def snapshot(book: dict) -> dict | None:
    """Live reward params + YES book for one market."""
    m = P.get(f"{P.CLOB}/markets/{book['condition_id']}")
    rw = m.get("rewards") or {}
    tok = next(t["token_id"] for t in m["tokens"] if t["outcome"] == "Yes")
    b = P.get(f"{P.CLOB}/book", {"token_id": tok})
    bids = sorted(((float(o["price"]), float(o["size"])) for o in b.get("bids", [])), reverse=True)
    asks = sorted((float(o["price"]), float(o["size"])) for o in b.get("asks", []))
    if not bids or not asks:
        return None
    return {
        "token": tok, "bids": bids, "asks": asks,
        "best_bid": bids[0][0], "best_ask": asks[0][0], "mid": (bids[0][0] + asks[0][0]) / 2,
        "pool": sum(float(r.get("rewards_daily_rate") or 0) for r in rw.get("rates") or []),
        "min_size": float(rw.get("min_size") or 0), "max_spread": float(rw.get("max_spread") or 3),
        "closed": bool(m.get("closed")), "accepting": bool(m.get("accepting_orders")),
    }


def price_path(token: str, start: int, end: int) -> list[float]:
    h = P.get(f"{P.CLOB}/prices-history", {"market": token, "startTs": start, "endTs": end, "fidelity": 1})
    return [float(x["p"]) for x in (h.get("history", []) if isinstance(h, dict) else h)]


def resolved_yes(slug: str) -> float | None:
    rows = P.get(P.GAMMA, {"slug": slug, "closed": "true"})
    if not rows or not rows[0].get("closed"):
        return None
    try:
        return float(json.loads(rows[0]["outcomePrices"])[0])
    except Exception:
        return None


def step(slug: str, bk: dict) -> None:
    now = now_utc()
    now_ts = int(now.timestamp())
    if bk["status"] == "settled":
        return
    out = resolved_yes(slug)
    if out is not None:
        payout = bk["inventory"] * out
        bk["cash"] += payout
        bk.update(status="settled", settled_at=now.isoformat(), outcome_yes=out, mark=out, inventory=0.0)
        log({"slug": slug, "event": "settle", "outcome_yes": out, "payout": round(payout, 4)})
        return
    snap = snapshot(bk)
    if snap is None:
        return
    last_ts = bk.get("last_ts") or now_ts

    # 1. Fills on the quotes that were resting since the last run.
    q = bk.get("quotes")
    if q and now_ts > last_ts:
        path = price_path(snap["token"], last_ts, now_ts)
        if path:
            if q.get("bid") is not None and min(path) < q["bid"]:
                bk["cash"] -= q["size"] * q["bid"]; bk["inventory"] += q["size"]; bk["fills"] += 1
                log({"slug": slug, "event": "fill", "side": "BUY", "px": q["bid"], "size": q["size"], "path_low": min(path)})
            if q.get("ask") is not None and max(path) > q["ask"]:
                bk["cash"] += q["size"] * q["ask"]; bk["inventory"] -= q["size"]; bk["fills"] += 1
                log({"slug": slug, "event": "fill", "side": "SELL", "px": q["ask"], "size": q["size"], "path_high": max(path)})

    # 2. Reward accrual for the interval the quotes rested (scored on the current book).
    if q and now_ts > last_ts:
        v, mid = snap["max_spread"], snap["mid"]
        book_qb = sum(score(abs(mid - p) * 100, s, v) for p, s in snap["bids"])
        book_qa = sum(score(abs(p - mid) * 100, s, v) for p, s in snap["asks"])
        our_qb = score(abs(mid - q["bid"]) * 100, q["size"], v) if q.get("bid") is not None else 0.0
        our_qa = score(abs(q["ask"] - mid) * 100, q["size"], v) if q.get("ask") is not None else 0.0
        ours = qmin(our_qb, our_qa, mid) if q["size"] >= snap["min_size"] else 0.0
        share = ours / (qmin(book_qb, book_qa, mid) + ours) if ours else 0.0
        earned = snap["pool"] * (now_ts - last_ts) / 86400 * share
        bk["rewards"] += earned
        bk["last_share"] = share

    # 3. Re-quote (join the touch, equal shares both sides) unless past the event cutoff.
    stop = dt.datetime.fromisoformat(bk["stop_quoting_at"])
    # 2026-10-16: loss stop. The Lula book quoted on for days at -39% because only the event cutoff
    # and the inventory cap could pull quotes. Past max_loss_frac of capital we stop adding risk and
    # hold the inventory to resolution (no simulated exit — that would invent a fill).
    net = bk["cash"] + bk["inventory"] * snap["mid"] + bk["rewards"]
    loss_stop = net <= -bk.get("max_loss_frac", MAX_LOSS_FRAC) * bk["capital"]
    if loss_stop or bk["status"] == "stopped_loss":
        if bk["status"] != "stopped_loss":
            log({"slug": slug, "event": "loss_stop", "net": round(net, 2), "capital": bk["capital"]})
        bk["quotes"] = None
        bk["status"] = "stopped_loss"
    elif now >= stop or not snap["accepting"]:
        if bk.get("quotes"):
            log({"slug": slug, "event": "quotes_pulled", "reason": "event cutoff" if now >= stop else "not accepting"})
        bk["quotes"] = None
        bk["status"] = "holding"
    else:
        size = round(bk["capital"] / (snap["best_bid"] + (1 - snap["best_ask"])), 1)
        size = max(size, snap["min_size"])
        cap = bk["max_inventory"]
        bk["quotes"] = {
            "bid": snap["best_bid"] if bk["inventory"] < cap else None,
            "ask": snap["best_ask"] if bk["inventory"] > -cap else None,
            "size": size, "posted_at": now.isoformat(),
        }
    bk["mark"] = snap["mid"]
    bk["last_ts"] = now_ts
    bk["runs"] += 1


def brief(state: dict) -> str:
    lines = [f"LP FORWARD PAPER — {now_utc():%Y-%m-%d %H:%M} UTC",
             "PAPER ONLY. Fills = price traded THROUGH our level (pessimistic); reward share is an estimate.", ""]
    tags = []
    for slug, bk in state["books"].items():
        inv_val = bk["inventory"] * bk.get("mark", 0.0)
        net = bk["cash"] + inv_val + bk["rewards"]
        trading = bk["cash"] + inv_val
        days = max((now_utc() - dt.datetime.fromisoformat(bk["opened_at"])).total_seconds() / 86400, 1e-9)
        lines += [
            f"• {bk['question'][:70]}",
            f"  status {bk['status']} | capital ${bk['capital']:.0f} | {days:.1f}d | runs {bk['runs']} | fills {bk['fills']}",
            f"  rewards ${bk['rewards']:+.2f} (last share {bk.get('last_share', 0):.4%}) | trading ${trading:+.2f} "
            f"| inventory {bk['inventory']:+.0f} YES @ mark {bk.get('mark', 0):.3f}",
            f"  NET ${net:+.2f} ({net / bk['capital']:+.2%}) | quotes off at {bk['stop_quoting_at'][:16]}",
        ]
        if bk.get("quotes"):
            qt = bk["quotes"]
            lines.append(f"  resting: bid {qt['bid']} / ask {qt['ask']} × {qt['size']:.0f}")
        tags.append(f"{slug[:24]}={bk['status']}:net{net:+.2f}")
    lines += ["", "[LP_FORWARD] " + " ".join(tags)]
    return "\n".join(lines) + "\n"


def cmd_open(a) -> None:
    state = load_state()
    if a.slug in state["books"]:
        raise SystemExit(f"{a.slug} already open")
    g = P.get(P.GAMMA, {"slug": a.slug})
    if not g:
        raise SystemExit("slug not found on gamma")
    state["books"][a.slug] = {
        "question": g[0]["question"], "condition_id": g[0]["conditionId"],
        "capital": a.capital, "max_inventory": a.max_inventory, "stop_quoting_at": a.stop_quoting_at,
        "opened_at": now_utc().isoformat(), "status": "quoting",
        "cash": 0.0, "inventory": 0.0, "rewards": 0.0, "fills": 0, "runs": 0,
        "quotes": None, "last_ts": None,
    }
    log({"slug": a.slug, "event": "open", "capital": a.capital, "stop_quoting_at": a.stop_quoting_at})
    save_state(state)
    cmd_run(a)


def cmd_run(a) -> None:
    state = load_state()
    for slug, bk in state["books"].items():
        try:
            step(slug, bk)
        except Exception as e:   # one bad fetch must not lose the other books' state
            print(f"lp_forward: {slug}: {type(e).__name__}: {e}")
    save_state(state)
    BRIEF.write_text(brief(state))
    print(BRIEF.read_text(), end="")


def main() -> int:
    ap = argparse.ArgumentParser(description="forward paper LP (no orders)")
    sub = ap.add_subparsers(dest="cmd", required=True)
    o = sub.add_parser("open", help="open a forward paper LP book")
    o.add_argument("--slug", required=True)
    o.add_argument("--capital", type=float, default=300.0, help="$ per side-pair (sizes equal shares both sides)")
    o.add_argument("--max-inventory", type=float, default=1000.0, help="stop quoting a side past this many YES shares")
    o.add_argument("--stop-quoting-at", required=True, help="ISO UTC — pull quotes before the event resolves")
    sub.add_parser("run", help="settle fills, accrue rewards, re-quote, write brief")
    sub.add_parser("report", help="print the brief without stepping")
    a = ap.parse_args()
    if a.cmd == "open":
        cmd_open(a)
    elif a.cmd == "run":
        cmd_run(a)
    else:
        print(brief(load_state()), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
