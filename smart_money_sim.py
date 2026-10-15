#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: COPY-TRADE edge test (new lane, ported idea from MrFadiAi/Polymarket-bot's "smart-money" strategy). Ranks Polymarket leaderboard traders, quality-filters them on a TRUE win rate / profit factor / consistency / net PnL reconstructed from their own fills + market resolution (incl. losses), plus an anti-one-hit-wonder whale guard, then BACKTESTS lookahead-safe whether copying their subsequent fills (at fill price + slippage, sized down, booked ONLY at resolution) produces positive realized markout after costs. Answers: is following top traders a retail edge, or do you just inherit their drift + copy-lag execution drag?
# @jarvis-why: It's the one strategy in that repo we'd never tested. Their live bot copies leaderboard traders blind (and their actual code qualifies on net-PnL+volume only — the README's win-rate/profit-factor/consistency gate is aspirational, NOT computable from /closed-positions which is survivorship-biased: it returns winners only, verified 2026-06-05). We measure the edge in paper first (house rule), reconstructing real win/loss from fills+gamma resolution. Their on-chain subgraph path is also dead (Goldsky orderbook frozen at the 2026-04-28 v2 migration). Sources here are all FREE public: data-api leaderboard + per-user trades, gamma resolution (batched via condition_ids) — same family as pnl_decompose.py / no_carry_backfill.py.
# @jarvis-warning: PAPER / BACKTEST. No orders, no wallet. Lookahead-safe by construction: a trader is QUALIFIED only on markets that resolved with last fill < --as-of, and we copy only fills with timestamp >= --as-of, booking each at its market's actual gamma resolution (open markets = pending, excluded from realized — never instant-booked, same discipline as paper_sim.py's resolution-time fix). CAVEAT: leaderboard *membership* is current-period (we can't query a historical leaderboard), so there is mild survivorship in WHO we consider; the per-trader pass/fail uses only pre-as-of resolved markets. mid_at_copy (alpha/exec split) ~ nearest prices-history point, purged for many resolved tokens → that split is best-effort with coverage reported; the headline net-markout-per-$ is exact.
# @jarvis-verify: python3 ~/code/polymarket-bot/smart_money_sim.py --top 20 --lookback-days 35

from __future__ import annotations

import argparse
import datetime as dt
import json
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict
from pathlib import Path

from crypto_taker_sim import wilson_lower      # Wilson-95 lower bound on the copy win-rate
try:
    import trials                               # multiple-testing correction (deflated Wilson + tamper-evident trial log)
except Exception:
    trials = None

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
LEADERBOARD = "https://data-api.polymarket.com/v1/leaderboard"
TRADES = "https://data-api.polymarket.com/trades"
GAMMA = "https://gamma-api.polymarket.com/markets"
CLOB = "https://clob.polymarket.com"

BOT_DIR = Path.home() / "code" / "polymarket-bot"
CONFIG = BOT_DIR / "smart_money_config.json"
LEDGER = BOT_DIR / "smart_money_ledger.jsonl"
BRIEF = BOT_DIR / "smart_money_brief.txt"


def get(url, params=None, t=30):
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=t) as r:
        return json.loads(r.read())


def load_config():
    try:
        return json.loads(CONFIG.read_text())
    except Exception:
        return {}


# ---------------------------------------------------------------- data fetch

def fetch_leaderboard(period, top_n):
    try:
        rows = get(LEADERBOARD, {"period": period, "limit": str(top_n)})
    except Exception as e:
        print(f"  leaderboard fetch failed: {e}", file=sys.stderr)
        return []
    return rows if isinstance(rows, list) else []


def fetch_trades(wallet, max_pages, page=500):
    out, off = [], 0
    for _ in range(max_pages):
        try:
            b = get(TRADES, {"user": wallet, "limit": str(page), "offset": str(off)})
        except Exception:
            break
        if not b:
            break
        out += b
        off += len(b)
        if len(b) < page:
            break
        time.sleep(0.02)
    return out


def batch_resolve(condition_ids, chunk=50):
    """conditionId -> winner outcomeIndex, for RESOLVED markets only. Open/unknown omitted."""
    res = {}
    cids = list(condition_ids)
    for i in range(0, len(cids), chunk):
        part = cids[i:i + chunk]
        try:
            ms = get(GAMMA, {"condition_ids": part, "closed": "true", "limit": str(chunk * 2)})
        except Exception:
            continue
        for m in ms or []:
            cid = m.get("conditionId")
            op = m.get("outcomePrices")
            if isinstance(op, str):
                try:
                    op = json.loads(op)
                except Exception:
                    op = None
            if cid and m.get("closed") and op:
                vals = [float(x) for x in op]
                if max(vals) > 0.99:
                    res[cid] = vals.index(max(vals))
        time.sleep(0.02)
    return res


# ---------------------------------------------------------------- trader quality (true win/loss from fills + resolution)

def market_nets(fills, res):
    """Net realized PnL per resolved conditionId from a list of fills. Returns {cid: (pnl, last_ts)}."""
    by_cid = defaultdict(list)
    for t in fills:
        cid = t.get("conditionId")
        if cid in res:
            by_cid[cid].append(t)
    nets = {}
    for cid, ts_list in by_cid.items():
        winner = res[cid]
        pnl = 0.0
        last_ts = 0
        for t in ts_list:
            try:
                price = float(t["price"]); size = float(t["size"])
                oi = int(t.get("outcomeIndex", 0)); side = (t.get("side") or "BUY").upper()
                ts = int(t.get("timestamp", 0))
            except Exception:
                continue
            settle = 1.0 if oi == winner else 0.0
            sign = 1.0 if side == "BUY" else -1.0
            pnl += sign * (settle - price) * size
            last_ts = max(last_ts, ts)
        nets[cid] = (pnl, last_ts)
    return nets


def qualify(pre_fills, res, q):
    """Pass/fail a trader on markets resolved before as-of. Returns (passed, metrics)."""
    nets = market_nets(pre_fills, res)
    items = list(nets.values())
    n = len(items)
    if n < q["min_closed"]:
        return False, {"reason": f"too few resolved markets ({n}<{q['min_closed']})", "n_markets": n}
    pnls = [p for p, _ in items]
    wins = [p for p in pnls if p > 0]
    losses = [p for p in pnls if p < 0]
    decided = len(wins) + len(losses)
    winrate = len(wins) / decided if decided else 0.0
    gross_win = sum(wins); gross_loss = -sum(losses)
    pf = gross_win / gross_loss if gross_loss > 1e-9 else (float("inf") if gross_win > 0 else 0.0)
    total = sum(pnls)
    whale = (max(wins) / gross_win) if wins and gross_win > 1e-9 else 1.0
    recent = [p for p, _ in sorted(items, key=lambda z: z[1])[-q["consistency_window"]:]]
    rec_dec = [p for p in recent if p != 0]
    consistency = (sum(1 for p in rec_dec if p > 0) / len(rec_dec)) if rec_dec else 0.0

    m = {"n_markets": n, "winrate": round(winrate, 3),
         "profit_factor": (round(pf, 2) if pf != float("inf") else None),
         "total_pnl": round(total, 2), "whale_share": round(whale, 3), "consistency": round(consistency, 3)}
    passed = (winrate >= q["min_winrate"] and pf >= q["min_profit_factor"]
              and consistency >= q["min_consistency"] and total >= q["min_total_pnl"]
              and whale <= q["whale_max_share"])
    if not passed:
        fails = []
        if winrate < q["min_winrate"]: fails.append("winrate")
        if pf < q["min_profit_factor"]: fails.append("pf")
        if consistency < q["min_consistency"]: fails.append("consistency")
        if total < q["min_total_pnl"]: fails.append("pnl")
        if whale > q["whale_max_share"]: fails.append("whale")
        m["reason"] = "fail:" + ",".join(fails)
    return passed, m


# ---------------------------------------------------------------- mid-price (best-effort alpha/exec split)

_series_cache: dict[str, list] = {}


def nearest_mid(asset, ts):
    if asset not in _series_cache:
        try:
            ph = get(f"{CLOB}/prices-history", {"market": asset, "interval": "max", "fidelity": 60})
            pts = ph.get("history", []) if isinstance(ph, dict) else ph
            _series_cache[asset] = sorted([(int(x["t"]), float(x["p"])) for x in pts], key=lambda z: z[0])
        except Exception:
            _series_cache[asset] = []
    series = _series_cache[asset]
    if not series:
        return None
    best, bd = None, 1e18
    for t, p in series:
        d = abs(t - ts)
        if d < bd:
            best, bd = p, d
    return best if bd < 6 * 3600 else None


# ---------------------------------------------------------------- copy backtest

def copy_fills(post_fills, res, cp, want_mid):
    out = []
    slip = cp["slippage_c"] / 100.0
    fee = cp["fee_c"] / 100.0
    for t in post_fills:
        try:
            price = float(t["price"]); size = float(t["size"])
            oi = int(t.get("outcomeIndex", 0)); side = (t.get("side") or "BUY").upper()
            ts = int(t.get("timestamp", 0))
        except Exception:
            continue
        cid = t.get("conditionId")
        entry = price + slip if side == "BUY" else price - slip
        entry = min(max(entry, 0.001), 0.999)
        copy_size = size * cp["size_scale"]
        copy_val = copy_size * entry
        if copy_val > cp["max_size_usd"]:
            copy_size *= cp["max_size_usd"] / copy_val
            copy_val = cp["max_size_usd"]
        rec = {"slug": t.get("slug"), "title": (t.get("title") or "")[:60], "side": side,
               "outcome_index": oi, "fill_price": price, "entry": round(entry, 4),
               "copy_value": round(copy_val, 2), "ts": ts}
        winner = res.get(cid)
        if winner is None:
            rec["status"] = "pending"
            out.append(rec)
            continue
        settle = 1.0 if oi == winner else 0.0
        sign = 1.0 if side == "BUY" else -1.0
        pnl = sign * (settle - entry) * copy_size - fee * copy_size
        rec["status"] = "settled"; rec["settle"] = settle
        rec["pnl"] = round(pnl, 4); rec["win"] = pnl > 0
        if want_mid:
            mid = nearest_mid(t.get("asset"), ts)
            if mid is not None:
                rec["alpha"] = round(sign * (settle - mid) * copy_size, 4)
                rec["exec"] = round(sign * (mid - entry) * copy_size, 4)
        out.append(rec)
    return out


def main() -> int:
    cfg = load_config()
    q0 = cfg.get("qualify", {}); c0 = cfg.get("copy", {}); l0 = cfg.get("limits", {})
    ap = argparse.ArgumentParser(description="Smart-money copy-trade edge test (paper/backtest)")
    ap.add_argument("--period", default=cfg.get("leaderboard_period", "month"))
    ap.add_argument("--top", type=int, default=cfg.get("top_n", 40))
    ap.add_argument("--lookback-days", type=float, default=l0.get("lookback_days", 35),
                    help="as-of = now - this; qualify pre-as-of, copy post-as-of")
    ap.add_argument("--as-of", default=None, help="explicit YYYY-MM-DD cutoff (overrides --lookback-days)")
    ap.add_argument("--min-winrate", type=float, default=q0.get("min_winrate", 0.60))
    ap.add_argument("--min-pf", type=float, default=q0.get("min_profit_factor", 1.5))
    ap.add_argument("--min-consistency", type=float, default=q0.get("min_consistency", 0.70))
    ap.add_argument("--min-pnl", type=float, default=q0.get("min_total_pnl", 500.0))
    ap.add_argument("--whale-max", type=float, default=q0.get("whale_max_share", 0.30))
    ap.add_argument("--size-scale", type=float, default=c0.get("size_scale", 0.10))
    ap.add_argument("--max-size", type=float, default=c0.get("max_size_usd", 50.0))
    ap.add_argument("--slippage-c", type=float, default=c0.get("slippage_c", 1.0))
    ap.add_argument("--fee-c", type=float, default=c0.get("fee_c", 0.0))
    ap.add_argument("--no-split", action="store_true", help="skip the alpha/exec mid-price split (faster)")
    ap.add_argument("--write", action="store_true", help="write per-position records to smart_money_ledger.jsonl")
    ap.add_argument("--brief", action="store_true", help="write Discord-style summary to smart_money_brief.txt")
    a = ap.parse_args()

    if a.as_of:
        as_of_ts = int(dt.datetime.fromisoformat(a.as_of).replace(tzinfo=dt.timezone.utc).timestamp())
    else:
        as_of_ts = int(dt.datetime.now(dt.timezone.utc).timestamp() - a.lookback_days * 86400)
    as_of_str = dt.datetime.utcfromtimestamp(as_of_ts).strftime("%Y-%m-%d")

    q = {"min_winrate": a.min_winrate, "min_profit_factor": a.min_pf, "min_consistency": a.min_consistency,
         "min_total_pnl": a.min_pnl, "whale_max_share": a.whale_max,
         "min_closed": q0.get("min_closed", 15), "consistency_window": q0.get("consistency_window", 20)}
    cp = {"size_scale": a.size_scale, "max_size_usd": a.max_size, "slippage_c": a.slippage_c, "fee_c": a.fee_c}
    max_trade_pages = l0.get("max_trade_pages", 4)

    print(f"Leaderboard ({a.period}) top {a.top}; as-of {as_of_str} "
          f"(qualify <{as_of_str}, copy >={as_of_str})…", file=sys.stderr)
    board = fetch_leaderboard(a.period, a.top)
    if not board:
        print("no leaderboard rows", file=sys.stderr); return 1

    # 1) fetch every trader's fills once; split by as-of
    traders = []
    all_cids = set()
    for row in board:
        w = row.get("proxyWallet")
        if not w:
            continue
        fills = fetch_trades(w, max_trade_pages)
        pre = [t for t in fills if t.get("timestamp", 0) < as_of_ts]
        post = [t for t in fills if t.get("timestamp", 0) >= as_of_ts]
        for t in fills:
            if t.get("conditionId"):
                all_cids.add(t["conditionId"])
        traders.append({"wallet": w, "name": row.get("userName") or w[:10], "pre": pre, "post": post})
    print(f"  fetched fills for {len(traders)} traders; resolving {len(all_cids)} markets (batched)…", file=sys.stderr)

    # 2) one batched resolution pass for all markets touched
    res = batch_resolve(all_cids)
    print(f"  resolved {len(res)}/{len(all_cids)} markets", file=sys.stderr)

    # 3) qualify on pre-as-of, copy post-as-of
    qualified = []
    for tr in traders:
        passed, m = qualify(tr["pre"], res, q)
        if passed:
            m["wallet"] = tr["wallet"]; m["name"] = tr["name"]; m["post"] = tr["post"]
            qualified.append(m)
    print(f"  qualified {len(qualified)}/{len(traders)} traders", file=sys.stderr)
    if not qualified:
        print("\nNo traders pass the quality gate at these thresholds.")
        print(f"\n  [RESULT] NO_TRADERS top={a.top} qualified=0")
        if a.brief:   # 2026-10-14: this path returned before writing, so the digest called a weekly run "stale"
            BRIEF.write_text(f"SMART-MONEY COPY-TRADE — {dt.date.today()}\n  No traders pass the quality gate "
                             f"(top {a.top}).\n\n  [RESULT] NO_TRADERS top={a.top} qualified=0\n")
        return 0

    positions = []
    for m in qualified:
        recs = copy_fills(m["post"], res, cp, want_mid=not a.no_split)
        for r in recs:
            r["trader_name"] = m["name"]; r["wallet"] = m["wallet"]
        positions += recs
        ns = sum(1 for r in recs if r["status"] == "settled")
        np_ = sum(1 for r in recs if r["status"] == "pending")
        print(f"    {m['name'][:18]:18} wr={m['winrate']:.0%} pf={m['profit_factor']} "
              f"n={m['n_markets']} → copied {ns} settled ({np_} pending)", file=sys.stderr)

    settled = [r for r in positions if r["status"] == "settled"]
    pending = [r for r in positions if r["status"] == "pending"]
    L = []
    L.append("Smart-money copy-trade backtest — REAL leaderboard + fills (data-api) + gamma resolution")
    L.append("  *** PAPER / backtest only. Not a trade recommendation. ***")
    L.append(f"  leaderboard {a.period} top {a.top} | as-of {as_of_str} | "
             f"gate wr>={a.min_winrate:.0%} pf>={a.min_pf} cons>={a.min_consistency:.0%} pnl>=${a.min_pnl:.0f} whale<={a.whale_max:.0%}")
    L.append(f"  copy: {a.size_scale:.0%} size, cap ${a.max_size:.0f}/trade, +{a.slippage_c}c slippage, {a.fee_c}c fee\n")
    L.append(f"  qualified traders: {len(qualified)}/{len(traders)}")
    L.append(f"  copied positions:  {len(settled)} settled, {len(pending)} pending (open, excluded from realized)")

    if not settled:
        L.append("\n  no settled copied positions yet — widen lookback/top or wait for resolution.")
        L.append(f"\n  [RESULT] NO_DATA qualified={len(qualified)} settled=0 pending={len(pending)}")
        _finish(a, positions, L)
        return 0

    deployed = sum(r["copy_value"] for r in settled)
    realized = sum(r["pnl"] for r in settled)
    wins = sum(1 for r in settled if r["win"]); n = len(settled)
    markout = realized / deployed if deployed > 1e-9 else 0.0
    wl = wilson_lower(wins / n, n)
    # multiple-testing correction: deflate the Wilson bar by the number of distinct hypotheses ever tested
    tid = (f"period={a.period}|top={a.top}|wr={a.min_winrate}|pf={a.min_pf}|cons={a.min_consistency}"
           f"|pnl={a.min_pnl}|whale={a.whale_max}|scale={a.size_scale}|slip={a.slippage_c}")
    N, wl_def = None, wl
    if trials:
        try:
            N = trials.family_N("smart_money", tid)
            wl_def = trials.wilson_lower_deflated(wins / n, n, N)
        except Exception as e:
            print(f"  (trials unavailable: {e}; using raw Wilson)", file=sys.stderr)
    L.append(f"\n  REALIZED (copied notional ${deployed:,.0f} across {n} settled positions):")
    L.append(f"    win rate:            {wins/n*100:.1f}%  ({wins}/{n})   Wilson95↓ {wl*100:.1f}%")
    if N:
        L.append(f"    multiplicity-adj:    {wl_def*100:.1f}%↓  (deflated for N={N} distinct hypotheses tested)")
    L.append(f"    net P&L:             ${realized:+,.2f}")
    L.append(f"    net markout per $:   {markout*100:+.2f}%   (after {a.slippage_c}c slippage + {a.fee_c}c fee)")

    split = [r for r in settled if "alpha" in r]
    if split:
        ta = sum(r["alpha"] for r in split); te = sum(r["exec"] for r in split)
        L.append(f"\n  ALPHA vs EXECUTION (coverage {len(split)/n*100:.0f}%, mid purged for the rest):")
        L.append(f"    directional alpha:   ${ta:+,.2f}")
        L.append(f"    execution drag:      ${te:+,.2f}   (you copy at price+slippage, after they moved it)")

    edge = markout > 0 and wl_def > 0.5
    verdict = ("EDGE: copying these traders beat costs with a win-rate that survives the multiplicity correction"
               if edge else
               "NO MEASURABLE EDGE: net markout/win-rate doesn't clear costs with confidence — "
               "you inherit their drift + copy-lag execution drag")
    L.append(f"\n  → {verdict}")
    if trials and N:
        try:
            trials.record("smart_money", tid, n=n, stat=round(markout, 4), verdict=("EDGE" if edge else "NO_EDGE"))
        except Exception:
            pass
    L.append(f"\n  [RESULT] {'EDGE' if edge else 'NO_EDGE'} traders={len(qualified)} n={n} "
             f"markout={markout*100:+.2f}% win={wins/n*100:.1f}% trials={N if N else '-'}")
    _finish(a, positions, L)
    return 0


def _finish(a, positions, lines):
    report = "\n".join(lines)
    print("\n" + report)
    if a.write:
        LEDGER.write_text("".join(json.dumps(r) + "\n" for r in positions))
        print(f"\n  wrote {len(positions)} records → {LEDGER}", file=sys.stderr)
    if a.brief:
        BRIEF.write_text(report + "\n")
        print(f"  wrote brief → {BRIEF}", file=sys.stderr)


if __name__ == "__main__":
    sys.exit(main())
