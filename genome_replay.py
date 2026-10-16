#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Daily replay evolution for genome.py. The forward genes need weeks of resolutions per
#   generation; meanwhile no_carry_ledger.jsonl already holds months of resolved NO-carry markets. This
#   evolves a replay population against that history EVERY DAY (one generation per day, seeded by date)
#   so the search keeps moving while forward evidence accumulates.
# @jarvis-why: Andy 2026-10-16: "we got months and months of valuable info — daily improvements please".
# @jarvis-warning: Replay fitness is a PRIOR, never a verdict.
#     1. Train/holdout split by event hash: genes are SELECTED on train events only; holdout events are
#        only REPORTED. A champion must clear the holdout to be spawned.
#     2. A spawned champion becomes an ordinary forward gene in genome.py. Promotion still requires its
#        own forward settled events through trials.py — replay can never promote anything.
#     3. Replay runs are NOT recorded in trials.py: they can't produce a verdict, and recording ~24
#        configs/day would inflate N for every other lane's deflated bar.
#     4. Known bias: resolved rows skew short-dated (long-dated markets haven't resolved yet), so replay
#        under-tests long max_days. Event grouping is a heuristic (the ledger has no event slug).
# @jarvis-verify: python3 ~/code/polymarket-bot/genome_replay.py selftest && python3 ~/code/polymarket-bot/genome_replay.py report

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import math
import statistics
import re
from pathlib import Path

import genome

BOT = genome.BOT
LEDGER = BOT / "no_carry_ledger.jsonl"
STATE = genome.HOME / "replay.json"
BRIEF = BOT / "genome_replay_brief.txt"
LANE = "no_carry"
Z95 = 1.6449


def wilson_lower(p: float, n: int, z: float = Z95) -> float:
    if n == 0:
        return 0.0
    d = 1 + z * z / n
    c = p + z * z / (2 * n)
    return (c - z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n))) / d


# ── DATA ────────────────────────────────────────────────────────────────────────────────────────

def event_key(r: dict) -> str:
    """Legs of one event share end date + question tail ('Will England|Brazil win the 2026 FIFA World Cup?')."""
    words = re.sub(r"[^a-z0-9 ]", "", r["question"].lower()).split()
    return f"{str(r['end_date'])[:10]}|{' '.join(words[3:])}"


def load_rows() -> list[dict]:
    """Merged history (genome_history.py, 2026-10-16): no_carry + calibration + pmxt ledgers, earliest
    in-band sighting per slug, each tagged with the market-observer regime of its entry day."""
    import genome_history
    rows = genome_history.build(fetch=False)
    for r in rows:
        r["event"] = event_key(r)
    return rows


def in_holdout(r: dict, holdout_frac: float) -> bool:
    """Holdout by EVENT hash, not by date: one Oct-12 snapshot of same-day sports is half of all resolved
    rows, so a date split made train=politics/long-dated and holdout=sports. Hashing keeps both mixed;
    all legs of an event land on the same side."""
    h = int(hashlib.sha256(r["event"].encode()).hexdigest()[:8], 16)
    return h / 0xFFFFFFFF < holdout_frac


# ── SIMULATION ──────────────────────────────────────────────────────────────────────────────────

def picks(params: dict, rows: list[dict], clusters: dict) -> list[dict]:
    """Walk snapshots in order the way paper_lab would: band/liquidity/horizon/primary filters, one leg
    per event, at most max_per_cluster legs held per cluster at once (open rows hold slots too)."""
    held: list[tuple[str, str | None, str]] = []          # (event, cluster, release_date)
    out = []
    for r in rows:
        snap = r["snapshot_date"]
        held = [h for h in held if h[2] > snap]
        if not (params["min_no"] <= r["entry"] <= params["max_no"]):
            continue
        if r["liquidity"] < params["min_liquidity"]:
            continue
        if not (params["min_days"] <= r["days_at_entry"] <= params["max_days"]):
            continue
        if params.get("skip_risk_off") and r.get("regime") == "risk_off":
            continue
        if params["skip_primaries"] and re.search(r"primary|nominee|nomination|caucus", r["question"], re.I):
            continue
        q = r["question"].lower()
        cl = next((n for n, ws in clusters.items() if any(w.lower() in q for w in ws)), None)
        if any(h[0] == r["event"] for h in held):
            continue
        if cl and sum(h[1] == cl for h in held) >= params["max_per_cluster"]:
            continue
        held.append((r["event"], cl, r.get("resolved_date") or "9999"))
        out.append(r)
    return out


def score(taken: list[dict], holdout: bool, frac: float, weights: dict) -> dict:
    """Event-level fitness on resolved picks on one side of the split — same shape as genome.evaluate."""
    legs = [r for r in taken if r["status"] == "resolved" and in_holdout(r, frac) == holdout]
    ev = collections.defaultdict(list)
    for r in legs:
        ev[r["event"]].append(r)
    n = len(ev)
    if not n:
        return {"events": 0, "legs": 0, "score": -9.0}
    wins = sum(all(x["outcome"] == "no" for x in g) for g in ev.values())
    implied = sum(sum(x["entry"] for x in g) / len(g) for g in ev.values()) / n
    wl = wilson_lower(wins / n, n)
    mean_ret = sum(x["realized_return"] for x in legs) / len(legs)
    s = weights["edge_margin"] * (wl - implied) + weights["mean_return"] * mean_ret
    return {"events": n, "legs": len(legs), "wins": wins, "win_rate": round(wins / n, 4),
            "implied": round(implied, 4), "wilson": round(wl, 4), "margin": round(wl - implied, 4),
            "mean_return": round(mean_ret, 4), "score": round(s, 5)}


def fold_of(r: dict, k: int) -> int:
    return int(hashlib.sha256(("fold|" + r["event"]).encode()).hexdigest()[:8], 16) % k


def evaluate(params: dict, rows: list[dict], clusters: dict, rc: dict, weights: dict) -> dict:
    """Selection score = consistency across K train folds: mean(fold scores) − λ·stdev(fold scores).
    2026-10-16: on the merged history a single train score overfit (21 sandbox generations: train
    ret/leg −0.8% → +3.2% while holdout fell −0.7% → −1.7%). The fold score generalized instead
    (holdout −0.7% → +1.5%, train flat ≈ 0). A gene that only wins on one lucky slice is penalized."""
    taken = picks(params, rows, clusters)
    tr, ho = (score(taken, h, rc["holdout_frac"], weights) for h in (False, True))
    k, lam = rc.get("cv_folds", 4), rc.get("cv_lambda", 1.0)
    train_rows = [r for r in taken if not in_holdout(r, rc["holdout_frac"])]
    folds = [score([r for r in train_rows if fold_of(r, k) == f], False, rc["holdout_frac"], weights) for f in range(k)]
    if tr["events"] < rc["min_train_events"] or min(f["events"] for f in folds) < rc["min_train_events"] // k:
        tr["score"] = -9.0                              # can't select on a handful of events
    else:
        fs = [f["score"] for f in folds]
        tr["score"] = round(statistics.mean(fs) - lam * statistics.pstdev(fs), 5)
    tr["fold_scores"] = [f["score"] for f in folds]
    return {"train": tr, "holdout": ho}


# ── DAILY GENERATION ────────────────────────────────────────────────────────────────────────────

def load_state() -> dict:
    return json.loads(STATE.read_text()) if STATE.exists() else {"population": [], "days": []}


def seed_population(conf: dict, bank: dict, rc: dict) -> list[dict]:
    lc = conf["lanes"][LANE]
    pop = [genome.normalize(lc, g["params"]) for g in bank["genes"].values() if g["lane"] == LANE]
    i = 0
    while len(pop) < rc["population"]:
        pop.append(genome.mutate(lc, pop[i % len(pop)], genome.rng_for(conf["seed"], -1, i, "replay-seed")))
        i += 1
    return [{"params": p} for p in pop[: rc["population"]]]


def run_day(conf: dict, bank: dict, date: str, label: str | None = None) -> dict:
    lc, rc = conf["lanes"][LANE], conf["replay"]
    clusters = genome.base_book(lc).get("clusters") or {}
    rows = load_rows()
    st = load_state()
    key = label or date
    if st["days"] and st["days"][-1].get("label", st["days"][-1]["date"]) == key:
        return st["days"][-1]                            # one generation per label — idempotent re-runs
    pop = st["population"] or seed_population(conf, bank, rc)
    for g in pop:
        g["params"] = genome.normalize(lc, g["params"])
    for g in pop:                                        # re-score every day: the ledger keeps resolving
        g.update(evaluate(g["params"], rows, clusters, rc, lc["fitness_weights"]))
        g["gene_id"] = genome.gene_id(LANE, g["params"])
    ranked = sorted(pop, key=lambda g: (g["train"]["score"], g["gene_id"]), reverse=True)
    champ = ranked[0]
    gen_no = len(st["days"]) + 1
    nxt = [dict(g) for g in ranked[: rc["elites"]]]
    seen = {g["gene_id"] for g in nxt}
    i = 0
    while len(nxt) < rc["population"] and i < rc["population"] * 20:
        rng = genome.rng_for(conf["seed"], gen_no, i, f"replay|{key}")
        a, b = (max((ranked[rng.randrange(len(ranked))] for _ in range(lc["selection"]["k"])),
                    key=lambda g: g["train"]["score"]) for _ in range(2))
        child = {k: (a if rng.random() < 0.5 else b)["params"][k] for k in lc["schema"]}   # uniform crossover
        if rng.random() < 0.8 or child == a["params"]:
            child = genome.mutate(lc, child, rng)
        i += 1
        gid = genome.gene_id(LANE, child)
        if gid in seen or not genome.satisfies(child, lc.get("constraints", [])):
            continue
        seen.add(gid)
        g = {"params": child, "gene_id": gid}
        g.update(evaluate(child, rows, clusters, rc, lc["fitness_weights"]))
        nxt.append(g)
    st["population"] = nxt
    best_ever = max((d["champion"]["train"]["score"] for d in st["days"]), default=None)
    day = {"date": date, "label": key, "generation": gen_no, "split": f"event-hash {rc['holdout_frac']:.0%}",
           "resolved_rows": sum(r["status"] == "resolved" for r in rows),
           "champion": {k: champ[k] for k in ("gene_id", "params", "train", "holdout")},
           "improved": best_ever is None or champ["train"]["score"] > best_ever,
           "pop_median_train": sorted(g["train"]["score"] for g in ranked)[len(ranked) // 2]}
    st["days"].append(day)
    genome.atomic_write(STATE, st)
    return day


def maybe_spawn(conf: dict, bank: dict, day: dict) -> str | None:
    """Champion that also clears the HOLDOUT joins the forward population as an ordinary gene."""
    rc = conf["replay"]
    c = day["champion"]
    ho = c["holdout"]
    # Spawning only starts a forward PAPER test, so the bar is a positive point return on unseen events,
    # not the deflated edge a verdict needs (that bar has never been cleared by any NO-carry config).
    if ho["events"] < rc["min_holdout_events"] or ho.get("mean_return", -1) <= 0:
        return None
    gid = genome.gene_id(LANE, c["params"])
    if gid in bank["genes"]:
        return None
    alive = [g for g in bank["genes"].values() if g["lane"] == LANE and g["status"] == genome.ALIVE]
    if len(alive) >= rc["max_alive"]:
        return None
    g = genome.new_gene(LANE, c["params"], 0, None,
                        f"replay champion {day['date']} (train {c['train']['score']:+.3f}, holdout {ho['events']}ev ret/leg {ho['mean_return']:+.2%})")
    bank["genes"][gid] = g
    return gid


def report(st: dict | None = None) -> str:
    st = st or load_state()
    if not st["days"]:
        return "genome replay: no days run yet\n"
    d = st["days"][-1]
    c = d["champion"]
    p, tr, ho = c["params"], c["train"], c["holdout"]
    lines = [f"🧬🔁 genome replay — {d['date']} · generation {d['generation']} · {d['resolved_rows']} resolved markets",
             "PRIOR ONLY — selects on train events, checks on held-out events (" + d["split"] + "). Never promotes.",
             f"champion {c['gene_id'][:8]} | NO {p['min_no']:.2f}-{p['max_no']:.3f} liq≥${p['min_liquidity']:,.0f} "
             f"{p['min_days']}-{p['max_days']}d prim={'skip' if p['skip_primaries'] else 'keep'} clus≤{p['max_per_cluster']}"
             f"{' risk-off=skip' if p.get('skip_risk_off') else ''}",
             f"  train   {tr['events']} events  win {tr.get('win_rate', 0):.1%}  W95↓ {tr.get('wilson', 0):.1%} vs paid {tr.get('implied', 0):.1%}  "
             f"margin {tr.get('margin', 0):+.3f}  ret/leg {tr.get('mean_return', 0):+.2%}",
             f"  holdout {ho['events']} events  win {ho.get('win_rate', 0):.1%}  W95↓ {ho.get('wilson', 0):.1%} vs paid {ho.get('implied', 0):.1%}  "
             f"margin {ho.get('margin', 0):+.3f}  ret/leg {ho.get('mean_return', 0):+.2%}"]
    trail = st["days"][-7:]
    lines.append("trend (champion cv score / holdout ret per leg): " + "  ".join(f"{x.get('label', x['date'])[5:]} {x['champion']['train']['score']:+.3f}/{x['champion']['holdout'].get('mean_return', 0):+.2%}" for x in trail))
    lines.append(f"[GENOME_REPLAY] gen={d['generation']} improved={d['improved']} train={tr['score']:+.4f} "
                 f"holdout_margin={ho.get('margin', 0):+.4f} spawned={d.get('spawned') or '-'}")
    text = "\n".join(lines) + "\n"
    BRIEF.write_text(text)
    return text


def daily(conf: dict, bank: dict) -> list[str]:
    """Called from genome.cmd_daily with the bank loaded; mutates bank (spawn) and returns event lines."""
    day = run_day(conf, bank, genome.today())
    out = []
    if "spawned" not in day:
        day["spawned"] = maybe_spawn(conf, bank, day)
        st = load_state()
        st["days"][-1] = day
        genome.atomic_write(STATE, st)
        if day["spawned"]:
            out.append(f"replay champion {day['spawned'][:8]} spawned as forward gene (holdout ret/leg "
                       f"{day['champion']['holdout']['mean_return']:+.2%})")
    report()
    tr = day["champion"]["train"]
    out.append(f"replay gen {day['generation']}: champion train {tr['score']:+.3f} on {tr['events']} events"
               + (" ▲ new best" if day["improved"] else ""))
    return out


def burnin(conf: dict, generations: int) -> str:
    """Catch-up: run `generations` replay generations now (labels DATE#bN), then the normal spawn check.
    Same fitness and holdout discipline as the daily step — just more generations on today's data."""
    bank = genome.load_bank()
    date = genome.today()
    for i in range(1, generations + 1):
        day = run_day(conf, bank, date, label=f"{date}#b{i}")
    day["spawned"] = maybe_spawn(conf, bank, day)
    st = load_state()
    st["days"][-1] = day
    genome.atomic_write(STATE, st)
    genome.atomic_write(genome.GENES, bank)
    genome.write_books(bank, conf)
    return report()


def selftest(conf: dict) -> str:
    rows = load_rows()
    lc, rc = conf["lanes"][LANE], conf["replay"]
    clusters = genome.base_book(lc).get("clusters") or {}
    base = genome.normalize(lc, {k: genome.base_book(lc)[k] for k in lc["schema"] if k in genome.base_book(lc)})
    a = evaluate(base, rows, clusters, rc, lc["fitness_weights"])
    b = evaluate(base, rows, clusters, rc, lc["fitness_weights"])
    assert a == b, "replay evaluation must be deterministic"
    t = picks(base, rows, clusters)
    assert all(base["min_no"] <= r["entry"] <= base["max_no"] for r in t), "band filter leaked"
    assert a["train"]["events"] + a["holdout"]["events"] > 0, "founder gene finds no resolved history"
    assert not hasattr(genome, "promote") and "trials" not in globals(), "replay must not touch trials/promotion"
    return (f"selftest OK: {len(rows)} markets ({sum(r['status'] == 'resolved' for r in rows)} resolved), "
            f"founder train {a['train']['events']}ev margin {a['train'].get('margin')} / holdout {a['holdout']['events']}ev "
            f"margin {a['holdout'].get('margin')}")


def main() -> int:
    ap = argparse.ArgumentParser(description="daily replay evolution (prior only) for genome.py")
    ap.add_argument("cmd", choices=("report", "selftest", "burnin"))
    ap.add_argument("--generations", type=int, default=14)
    a = ap.parse_args()
    conf = json.loads(genome.CONFIG.read_text())
    if a.cmd == "burnin":
        print(burnin(conf, a.generations), end="")
    else:
        print(report() if a.cmd == "report" else selftest(conf), end="" if a.cmd == "report" else "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
