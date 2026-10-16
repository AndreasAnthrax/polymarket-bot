#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Self-evolving strategy genes for paper books. A GENE is a typed parameter set for a
#   lane (today: NO-carry filters). Each living gene runs as its own paper_lab book; fitness comes ONLY
#   from that book's FORWARD settled positions; selection is a seeded tournament with elitism; offspring
#   are seeded mutations inside typed ranges. Pattern: Switchy OS L10 Evolution Foundry (parameter mode).
# @jarvis-why: The bot already learned which filters matter by hand (liquidity floor, NO band, primaries,
#   one leg per event). Evolution keeps testing neighbours of the current best instead of waiting for a
#   human to notice — but under the same multiple-testing discipline as every other verdict.
# @jarvis-warning: PAPER ONLY, and deliberately has NO promote/trade/execute path. Rules that keep a
#   self-evolving search from becoming a false-positive factory:
#     1. Forward-only fitness for SELECTION and VERDICTS. genome_replay.py (2026-10-16) evolves a separate
#        replay population on resolved history daily, but only as a prior: its holdout-cleared champion
#        is spawned here as an ordinary gene and must earn its own forward evidence.
#     2. Gates outrank fitness, and an UNMEASURED gate FAILS. A gene with too few settled events cannot
#        be selected OR retired — selecting on noise is exactly the trap.
#     3. Every gene that reaches a verdict is a trials.py family, so N (and the deflated bar) rises with
#        every hypothesis the search tries. That is the honest price of searching.
#     4. A gene that clears the deflated bar becomes a PROMOTION CANDIDATE and alerts a human. Nothing
#        is promoted automatically; real money is a separate, human decision.
#     5. Seeded RNG (seed, generation, index, purpose) → any generation is reproducible.
#   The generation clock is the resolution clock: NO-carry legs take weeks–months to settle, so the
#   first real selection is expected around Dec 2026–Jan 2027. Until then genes accumulate evidence.
# @jarvis-verify: python3 ~/code/polymarket-bot/genome.py selftest && python3 ~/code/polymarket-bot/genome.py report

from __future__ import annotations

import argparse
import collections
import datetime as dt
import hashlib
import json
import math
import random
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
CONFIG = BOT / "genome_config.json"
HOME = BOT / "genome"
GENES = HOME / "genes.json"          # gene_id → gene record (the bank)
BOOKS = HOME / "books.json"          # generated: paper_lab book configs for living genes
BRIEF = BOT / "genome_brief.txt"
LAB_CONFIG = BOT / "paper_lab_config.json"
BOOK_DIR = BOT / "paper_books"

ALIVE, RETIRED, CANDIDATE = "alive", "retired", "promotion_candidate"


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def today() -> str:
    return now_utc().strftime("%Y-%m-%d")


def atomic_write(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    tmp.replace(path)


def load_bank() -> dict:
    return json.loads(GENES.read_text()) if GENES.exists() else {"genes": {}, "generations": []}


def gene_id(lane: str, params: dict) -> str:
    """Content hash — the same parameters always give the same gene, whoever proposes them."""
    canon = json.dumps({"lane": lane, "params": params}, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(canon.encode()).hexdigest()[:12]


def rng_for(seed: int, gen: int, idx: int, purpose: str) -> random.Random:
    h = hashlib.sha256(f"{seed}|{gen}|{idx}|{purpose}".encode()).hexdigest()
    return random.Random(int(h[:16], 16))


# ── GENOTYPE: typed ranges, mutation, constraints ───────────────────────────────────────────────

def clamp(spec: dict, v):
    t = spec["type"]
    if t == "bool":
        return bool(v)
    v = min(max(v, spec["lo"]), spec["hi"])
    if t == "int":
        return int(round(v))
    step = spec.get("step")
    v = round(round(v / step) * step, 6) if step else v
    return round(v, 6) if t == "float" else round(v, -2)   # log-scaled $ amounts → nearest $100


def mutate_value(spec: dict, v, rng: random.Random, max_distance: float):
    t = spec["type"]
    if t == "bool":
        return not v
    if t == "log":
        lo, hi = math.log(spec["lo"]), math.log(spec["hi"])
        x = math.log(max(v, spec["lo"])) + rng.uniform(-1, 1) * max_distance * (hi - lo)
        return clamp(spec, math.exp(x))
    span = spec["hi"] - spec["lo"]
    nv = clamp(spec, v + rng.uniform(-1, 1) * max_distance * span)
    if nv == v and t == "int":       # an int mutation that rounds back to itself isn't a mutation
        nv = clamp(spec, v + rng.choice((-1, 1)))
    return nv


def satisfies(params: dict, constraints: list[list]) -> bool:
    for a, op, b in constraints:
        x, y = params[a], params[b]
        if op == "<" and not x < y:
            return False
    return True


def normalize(lane_cfg: dict, params: dict) -> dict:
    """Loci added after a gene was born default to False (bool). Done on copies only: a stored gene's
    params are never rewritten, because its gene_id (and paper_lab book id) hash them."""
    return {**{k: False for k, s in lane_cfg["schema"].items() if s["type"] == "bool" and k not in params}, **params}


def mutate(lane_cfg: dict, parent: dict, rng: random.Random) -> dict:
    schema, mut = lane_cfg["schema"], lane_cfg["mutation"]
    parent = normalize(lane_cfg, parent)
    for _ in range(50):
        child = dict(parent)
        changed = False
        for k, spec in schema.items():
            if rng.random() < mut["probability"]:
                child[k] = mutate_value(spec, child[k], rng, mut["max_distance"])
                changed = changed or child[k] != parent[k]
        if not changed:                      # force at least one locus to move
            k = rng.choice(sorted(schema))
            child[k] = mutate_value(schema[k], child[k], rng, mut["max_distance"])
        if child != parent and satisfies(child, lane_cfg.get("constraints", [])):
            return child
    raise RuntimeError("could not produce a valid mutant in 50 draws — check schema/constraints")


# ── PHENOTYPE: each living gene is a paper_lab book ─────────────────────────────────────────────

def book_id_of(g: dict) -> str:
    return f"gene_{g['gene_id'][:8]}"


def base_book(lane_cfg: dict) -> dict:
    return json.loads(LAB_CONFIG.read_text())["books"][lane_cfg["base_book"]]


def book_config(lane_cfg: dict, g: dict) -> dict:
    cfg = {k: v for k, v in base_book(lane_cfg).items() if k not in ("label", "_comment")}
    cfg.update(g["params"])
    cfg.update({"label": f"🧬 {g['lane']} g{g['generation']} {g['gene_id'][:6]}", "lane_group": "genome",
                "starting_bankroll": lane_cfg["bankroll"],
                # sample the gene's own eligible set; liquidity order made every gene hold the same markets
                "pick_order": "seeded", "pick_seed": g["gene_id"]})
    return cfg


def write_books(bank: dict, conf: dict) -> None:
    books = {book_id_of(g): book_config(conf["lanes"][g["lane"]], g)
             for g in bank["genes"].values() if g["status"] in (ALIVE, CANDIDATE)}
    atomic_write(BOOKS, books)


# ── FITNESS: forward settled evidence only ──────────────────────────────────────────────────────

def evaluate(g: dict, lane_cfg: dict) -> dict:
    """Event-level fitness from the gene's own settled paper positions. Legs in one event are one
    trial (World Cup lesson). Every gate is explicit; a gate that cannot be measured fails."""
    import trials
    p = BOOK_DIR / f"{book_id_of(g)}_state.json"
    if not p.exists():
        return {"measured": False, "gates": {"book_exists": False}, "why": "book not started yet"}
    st = json.loads(p.read_text())
    closed = [x for x in st.get("closed_positions", []) if x.get("realized_pnl") is not None]
    ev = collections.defaultdict(list)
    for x in closed:
        ev[x.get("event") or x.get("slug")].append(x)
    n = len(ev)
    wins = sum(all(float(x["realized_pnl"]) >= 0 for x in legs) for legs in ev.values())
    implied = (sum(sum(float(x["entry_price"]) for x in legs) / len(legs) for legs in ev.values()) / n) if n else None
    mean_ret = (sum(float(x.get("realized_return") or 0) for x in closed) / len(closed)) if closed else None
    N = max(trials.distinct_count(), 1)
    wl = trials.wilson_lower_deflated(wins / n, n, N) if n else None
    lo = float(g["params"].get("min_no", 0)) - 0.005
    gates = {
        "book_exists": True,
        # selection may start on fewer events than a verdict needs (verdicts still require min_settled_events)
        "enough_evidence": n >= lane_cfg.get("min_settled_events_selection", lane_cfg["min_settled_events"]),
        "drawdown_ok": float(st.get("max_drawdown") or 0) <= lane_cfg["max_drawdown"],
        "band_respected": all(float(x["entry_price"]) >= lo for x in st.get("open_positions", []) + closed),
    }
    margin = (wl - implied) if (wl is not None and implied is not None) else None
    return {"measured": True, "events": n, "wins": wins, "implied": implied, "wilson_deflated": wl,
            "N": N, "edge_margin": margin, "mean_return": mean_ret, "open": len(st.get("open_positions", [])),
            "bankroll": st.get("bankroll"), "gates": gates, "passes": all(gates.values())}


def fitness_key(g: dict, lane_cfg: dict) -> tuple:
    """Weighted fitness, ties broken by gene hash (deterministic)."""
    e = g.get("eval") or {}
    w = lane_cfg["fitness_weights"]
    score = w["edge_margin"] * (e.get("edge_margin") or -1) + w["mean_return"] * (e.get("mean_return") or -1)
    return (score, g["gene_id"])


# ── SELECTION ───────────────────────────────────────────────────────────────────────────────────

def tournament(pool: list[dict], k: int, rng: random.Random, lane_cfg: dict) -> dict:
    picks = [pool[rng.randrange(len(pool))] for _ in range(k)]
    return max(picks, key=lambda g: fitness_key(g, lane_cfg))


def new_gene(lane: str, params: dict, generation: int, parent: str | None, origin: str) -> dict:
    gid = gene_id(lane, params)
    return {"gene_id": gid, "lane": lane, "params": params, "generation": generation, "parent": parent,
            "origin": origin, "born": today(), "status": ALIVE, "eval": None, "history": []}


def seed(conf: dict, bank: dict, lane: str) -> list[str]:
    lc = conf["lanes"][lane]
    base = normalize(lc, {k: base_book(lc)[k] for k in lc["schema"] if k in base_book(lc)})
    born = []
    founder = new_gene(lane, base, 0, None, "founder: hand-built book " + lc["base_book"])
    if founder["gene_id"] not in bank["genes"]:
        bank["genes"][founder["gene_id"]] = founder
        born.append(founder["gene_id"])
    i = 0
    while sum(1 for g in bank["genes"].values() if g["lane"] == lane and g["status"] == ALIVE) < lc["population"]:
        child = new_gene(lane, mutate(lc, base, rng_for(conf["seed"], 0, i, "seed")), 0, founder["gene_id"], "seed mutant")
        i += 1
        if child["gene_id"] not in bank["genes"]:
            bank["genes"][child["gene_id"]] = child
            born.append(child["gene_id"])
    return born


def generation_step(conf: dict, bank: dict, lane: str, force: bool) -> dict:
    lc = conf["lanes"][lane]
    gens = [x for x in bank["generations"] if x["lane"] == lane]
    gen_no = (gens[-1]["generation"] + 1) if gens else 1
    if gens and not force:
        age = (now_utc() - dt.datetime.fromisoformat(gens[-1]["at"])).days
        if age < lc["generation_days"]:
            return {"lane": lane, "ran": False, "why": f"next generation in {lc['generation_days'] - age}d"}
    alive = [g for g in bank["genes"].values() if g["lane"] == lane and g["status"] == ALIVE]
    eligible = [g for g in alive if (g.get("eval") or {}).get("passes")]
    rec = {"lane": lane, "generation": gen_no, "at": now_utc().isoformat(), "alive": len(alive),
           "eligible": len(eligible), "retired": [], "born": []}
    if len(eligible) < 2:
        rec.update(ran=False, why=f"only {len(eligible)} gene(s) have enough settled evidence — no selection on noise")
        bank["generations"].append(rec)
        return rec
    ranked = sorted(eligible, key=lambda g: fitness_key(g, lc), reverse=True)
    elites = {g["gene_id"] for g in ranked[: lc["selection"]["elites"]]}
    # Retire the weakest EVIDENCED genes to make room; never a gene still gathering evidence.
    n_children = min(lc["offspring_per_generation"], len(ranked) - len(elites))
    for g in ranked[::-1][:n_children]:
        if g["gene_id"] not in elites:
            g["status"] = RETIRED
            g["retired"] = {"at": today(), "generation": gen_no, "fitness": fitness_key(g, lc)[0]}
            rec["retired"].append(g["gene_id"])
    for i in range(len(rec["retired"])):
        rng = rng_for(conf["seed"], gen_no, i, "offspring")
        parent = tournament(eligible, lc["selection"]["k"], rng, lc)
        child = new_gene(lane, mutate(lc, parent["params"], rng), gen_no, parent["gene_id"], "tournament offspring")
        if child["gene_id"] in bank["genes"]:
            continue                       # already tried this exact genotype — don't re-test a hypothesis
        bank["genes"][child["gene_id"]] = child
        rec["born"].append(child["gene_id"])
    rec["ran"] = True
    bank["generations"].append(rec)
    return rec


# ── COMMANDS ────────────────────────────────────────────────────────────────────────────────────

def cmd_daily(conf: dict, force_generation: bool = False) -> str:
    import trials
    bank = load_bank()
    events = []
    for lane, lc in conf["lanes"].items():
        if not any(g["lane"] == lane for g in bank["genes"].values()):
            events.append(f"seeded {lane}: {len(seed(conf, bank, lane))} genes")
        for g in bank["genes"].values():
            if g["lane"] != lane or g["status"] not in (ALIVE, CANDIDATE):
                continue
            e = evaluate(g, lc)
            g["eval"] = e
            g["history"] = (g.get("history", []) + [{"date": today(), "events": e.get("events"),
                                                      "margin": e.get("edge_margin")}])[-60:]
            if e.get("gates", {}).get("enough_evidence") and e["events"] >= lc["min_settled_events"]:
                verdict = "EDGE" if (e["edge_margin"] or -1) > 0 and e["passes"] else "NO_EDGE"
                trials.record("genome", f"{lane}|{g['gene_id']}", n=e["events"], stat=e["edge_margin"],
                              verdict=verdict, note=json.dumps(g["params"], sort_keys=True))
                if verdict == "EDGE" and g["status"] == ALIVE:
                    g["status"] = CANDIDATE
                    events.append(f"PROMOTION CANDIDATE {g['gene_id']} ({lane}) — human review required")
        if lane == "no_carry" and "replay" in conf:
            try:
                import genome_replay
                events += genome_replay.daily(conf, bank)
            except Exception as exc:      # replay is a prior — never block the forward genome
                events.append(f"replay failed: {exc!r}")
        r = generation_step(conf, bank, lane, force_generation)
        if r.get("ran") or "generation" in r:
            events.append(f"{lane} generation {r.get('generation')}: {r.get('why') or 'born ' + str(len(r['born'])) + ', retired ' + str(len(r['retired']))}")
    atomic_write(GENES, bank)
    write_books(bank, conf)
    return report(conf, bank, events)


def report(conf: dict, bank: dict, events: list[str] | None = None) -> str:
    events = events or []
    alert = any(e.startswith("PROMOTION") for e in events)
    lines = [(f"ALERT 🧬 genome — {'; '.join(e for e in events if e.startswith('PROMOTION'))}" if alert
              else f"QUIET 🧬 genome — {today()}"),
             "PAPER ONLY. Fitness = forward settled events; replay history is a prior only; no auto-promotion.", ""]
    for lane, lc in conf["lanes"].items():
        genes = sorted((g for g in bank["genes"].values() if g["lane"] == lane),
                       key=lambda g: ({CANDIDATE: 0, ALIVE: 1, RETIRED: 2}[g["status"]], -fitness_key(g, lc)[0]))
        gens = [x for x in bank["generations"] if x["lane"] == lane]
        lines.append(f"── {lane}: {sum(g['status'] == ALIVE for g in genes)} alive / {len(genes)} ever "
                     f"| generations run {sum(1 for x in gens if x.get('ran'))} "
                     f"| selection at {lc.get('min_settled_events_selection', lc['min_settled_events'])} settled events, verdict at {lc['min_settled_events']}")
        for g in genes[:12]:
            e = evaluate(g, lc) if g["status"] != RETIRED else (g.get("eval") or {})   # live, not the daily cache
            p = g["params"]
            m = e.get("edge_margin")
            lines.append(
                f"  {g['status'][:5]:5} {g['gene_id'][:8]} g{g['generation']} | NO {p['min_no']:.2f}-{p['max_no']:.3f} "
                f"liq≥${p['min_liquidity']:,.0f} {p['min_days']}-{p['max_days']}d prim={'skip' if p['skip_primaries'] else 'keep'} "
                f"clus≤{p['max_per_cluster']}{' ro=skip' if p.get('skip_risk_off') else ''} | events {e.get('events', 0)}/{lc.get('min_settled_events_selection', lc['min_settled_events'])} open {e.get('open', 0)} "
                f"| margin {'n/a' if m is None else f'{m:+.3f}'}")
    rb = BOT / "genome_replay_brief.txt"
    if rb.exists():
        lines += [""] + rb.read_text().strip().splitlines()[:-1]
    if events:
        lines += [""] + [f"• {e}" for e in events]
    alive = sum(g["status"] == ALIVE for g in bank["genes"].values())
    lines += ["", f"[GENOME] alive={alive} candidates={sum(g['status'] == CANDIDATE for g in bank['genes'].values())} "
                  f"generations={sum(1 for x in bank['generations'] if x.get('ran'))}"]
    text = "\n".join(lines) + "\n"
    BRIEF.write_text(text)
    return text


def selftest(conf: dict) -> str:
    lane, lc = next(iter(conf["lanes"].items()))
    base = normalize(lc, {k: base_book(lc)[k] for k in lc["schema"] if k in base_book(lc)})
    a = mutate(lc, base, rng_for(1, 2, 3, "t"))
    b = mutate(lc, base, rng_for(1, 2, 3, "t"))
    assert a == b, "mutation must be deterministic for a given (seed, gen, idx, purpose)"
    assert a != base, "a mutant must differ from its parent"
    for i in range(500):
        m = mutate(lc, base, rng_for(7, 1, i, "range"))
        for k, spec in lc["schema"].items():
            if spec["type"] != "bool":
                assert spec["lo"] <= m[k] <= spec["hi"], (k, m[k])
        assert satisfies(m, lc.get("constraints", [])), m
    assert gene_id(lane, a) == gene_id(lane, dict(reversed(list(a.items())))), "gene_id must ignore key order"
    for forbidden in ("promote", "execute", "trade", "place_order"):
        assert forbidden not in globals(), f"genome must not define {forbidden}()"
    return "selftest OK: deterministic mutation, ranges + constraints hold over 500 draws, stable ids, no promote/trade path"


def main() -> int:
    ap = argparse.ArgumentParser(description="self-evolving paper strategy genes")
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("daily", help="evaluate genes → generation if due → write paper_lab books + brief")
    d.add_argument("--force-generation", action="store_true")
    sub.add_parser("report")
    sub.add_parser("selftest")
    a = ap.parse_args()
    conf = json.loads(CONFIG.read_text())
    if a.cmd == "daily":
        print(cmd_daily(conf, a.force_generation), end="")
    elif a.cmd == "report":
        print(report(conf, load_bank()), end="")
    else:
        print(selftest(conf))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
