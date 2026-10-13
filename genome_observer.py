#!/usr/bin/env python3
"""genome_observer.py — the bot learns its own engineering patterns (Switchy OS Genome Observer, ported).

genome.py evolves TRADING genes (NO-carry filters). This module harvests what the bot already
recorded about its own WORK and failures, and normalises it into inert candidate genes:

    lessons_ledger + fix commits + homeostasis transitions  →  HARVEST (episodes)
      → candidate gene (shape, not prose)  →  deterministic REPLAY  →  operator PROMOTE  →  versioned bank

Gene families
  failure   a silent-failure SHAPE (genome_observer_config.json signatures) across every incident that
            showed it, the commits that repaired it (file scopes as globs), and which sensor/guard would
            catch it next time. Recurring + uncovered = a GAP: the organism keeps getting hurt there.
  loss      paper-loss cause × lane: how often and how much a cause costs.
  fossil    a strategy family tested NO_EDGE; genome.py / humans should not re-propose it unchanged.

  python3 genome_observer.py harvest          # rebuild candidates + genome_observer_brief.txt (+ alert on new gaps)
  python3 genome_observer.py replay  <gene>   # re-derive from sources; must reproduce gene_id + sources exist
  python3 genome_observer.py promote <gene> --by <name>   # bank it as genome/bank/<gene>/v<N>.json
  python3 genome_observer.py dna     <gene>   # render a PROMOTED gene as the 8-stage reflex template
  python3 genome_observer.py selftest

Switchy's four rules, kept here:
  1. A gene is data. Nothing in a gene is executed; no eval/exec/importlib (selftest walks the AST).
     The only process started is read-only `git log|cat-file` through _git(), argument-allowlisted.
  2. The pattern, not the prose. Genes hold signature ids, step kinds, file-scope globs, dates, shas,
     counts and dollar amounts — never lesson text. _scrub drops anything key-shaped.
  3. A candidate grants nothing. Only `promote` writes the bank, only after a passing replay, only with
     an operator name, only at recurrence ≥ min_recurrence_to_promote. Never automatic.
  4. Writes only under genome/observer/ and its own brief/alert files.
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import re
import subprocess
import sys
from collections import defaultdict
from pathlib import Path

BOT = Path(__file__).resolve().parent
CFG = BOT / "genome_observer_config.json"
LESSONS = BOT / "lessons_ledger.jsonl"
HOMEO = BOT / "homeostasis_ledger.jsonl"
HOMEO_CFG = BOT / "homeostasis_config.json"
HOME = BOT / "genome" / "observer"
CAND = HOME / "candidates"
BANK = HOME / "bank"
BRIEF = BOT / "genome_observer_brief.txt"
ALERT = BOT / "genome_observer_alert.txt"
GAPS_STATE = HOME / "gaps_state.json"

STEP_KINDS = ("inspect", "edit", "test", "verify", "harvest")
_KEYLIKE = re.compile(r"(\d{8,10}:[A-Za-z0-9_-]{30,}|sk-[A-Za-z0-9]{20,}|0x[a-fA-F0-9]{64}|[A-Za-z0-9+/]{40,})")
_SHA = re.compile(r"[0-9a-f]{40}")           # a git sha is evidence, not a secret
_KEYNAME = re.compile(r"token|secret|password|api_?key|private", re.I)


# ── plumbing ──────────────────────────────────────────────────────────────────
def _git(*args: str) -> str:
    """Read-only git. Only `log` and `cat-file -e` are allowed."""
    if not args or args[0] not in ("log", "cat-file") or (args[0] == "cat-file" and args[1] != "-e"):
        raise ValueError(f"git {args[:1]} not allowlisted")
    r = subprocess.run(["git", "-C", str(BOT), *args], capture_output=True, text=True, timeout=30)
    if args[0] == "cat-file":
        return "ok" if r.returncode == 0 else ""
    return r.stdout


def _scrub(obj):
    if isinstance(obj, dict):
        return {k: _scrub(v) for k, v in obj.items() if not _KEYNAME.search(str(k))}
    if isinstance(obj, list):
        return [_scrub(v) for v in obj]
    if isinstance(obj, str) and _KEYLIKE.search(obj) and not _SHA.fullmatch(obj):
        return "<scrubbed>"
    return obj


def _hash(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:12]


def _glob(path: str) -> str:
    """core/x.py → core/*.py; top-level files keep the extension only."""
    p = Path(path)
    return str(p.parent / f"*{p.suffix}") if p.suffix else str(p.parent / "*")


def _jsonl(path: Path) -> list[dict]:
    if not path.exists():
        return []
    out = []
    for line in path.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


# ── harvest ───────────────────────────────────────────────────────────────────
def harvest_commits(since: str) -> list[dict]:
    raw = _git("log", f"--since={since}", "--numstat", "--date=short", "--format=@@%H|%ad|%s")
    commits, cur = [], None
    for line in raw.splitlines():
        if line.startswith("@@"):
            sha, date, subj = line[2:].split("|", 2)
            cur = {"sha": sha, "date": date, "subject": subj, "files": [], "added": 0, "deleted": 0}
            commits.append(cur)
        elif line.strip() and cur is not None:
            a, d, f = line.split("\t", 2)
            cur["files"].append(f)
            cur["added"] += int(a) if a.isdigit() else 0
            cur["deleted"] += int(d) if d.isdigit() else 0
    return commits


def homeo_sensors() -> set[str]:
    """Sensor families + named throughput sensors currently configured."""
    cfg = json.loads(HOMEO_CFG.read_text()) if HOMEO_CFG.exists() else {}
    names = {k for k in cfg if not k.startswith("_") and k != "reflexes"}
    names |= {f"throughput:{t['name']}" for t in cfg.get("throughput", [])}
    return names


def homeo_transitions() -> dict[str, list[dict]]:
    """sensor → [{ts, from, to}] for every status change in the homeostasis ledger."""
    last, out = {}, defaultdict(list)
    for row in _jsonl(HOMEO):
        for r in row.get("readings", []):
            s, st = r.get("sensor"), r.get("status")
            if s in last and last[s] != st:
                out[s].append({"ts": row.get("ts"), "from": last[s], "to": st})
            last[s] = st
    return out


def build_genes(cfg: dict) -> list[dict]:
    lessons = _jsonl(LESSONS)
    commits = harvest_commits(cfg["since"])
    sensors = homeo_sensors()
    trans = homeo_transitions()
    sigs = {k: (re.compile(v["match"]), v) for k, v in cfg["signatures"].items()}
    genes = []

    # failure genes: one per signature, episodes = matching notes
    episodes = defaultdict(list)
    for n in (x for x in lessons if x.get("kind") == "note"):
        text = n.get("text", "").lower()
        for sid, (rx, _) in sigs.items():
            if rx.search(text):
                episodes[sid].append({"date": n.get("date"), "lesson_key": n.get("key"), "cause": n.get("cause")})
    for sid, eps in episodes.items():
        spec = sigs[sid][1]
        dates = {e["date"] for e in eps}
        # repair commits: same day, a fix/guard/rebuild subject
        fixes = [c for c in commits if c["date"] in dates
                 and re.search(r"\bfix|guard|rebuild|auto-roll|harden", c["subject"], re.I)]
        scopes = sorted({_glob(f) for c in fixes for f in c["files"]})
        covered = [c for c in spec["covered_by"]
                   if c.startswith("guard:") or c in sensors or c.split(":")[0] in sensors]
        recovered = sorted({s for c in covered for s in trans
                            if (s == c.split(":")[-1] or s.startswith(c.split(":")[0]))
                            and any(t["to"] == "OK" and t["from"] in ("WARN", "FAIL") for t in trans[s])})
        pattern = [{"step": "inspect", "signature": sid},
                   {"step": "edit", "scopes": scopes},
                   {"step": "verify", "by": covered or ["<none>"]},
                   {"step": "harvest", "into": "lessons_ledger.jsonl"}]
        genes.append({
            "family": "failure", "signature": sid,
            "gene_id": "f_" + _hash({"family": "failure", "signature": sid, "pattern": pattern}),
            "pattern": pattern,
            "dna_rule": spec["dna"],
            "evidence": {"recurrence": len(eps), "first": min(dates), "last": max(dates),
                         "causes": sorted({e["cause"] for e in eps}),
                         "repair_commits": [{"sha": c["sha"][:10], "date": c["date"],
                                             "diffstat": f"+{c['added']}/-{c['deleted']}"} for c in fixes],
                         "coverage": ("PARTIAL" if spec.get("partial") else "covered") if covered else "GAP",
                         "partial": spec.get("partial"),
                         "covered_by": covered, "sensor_recoveries_seen": recovered},
            "sources": {"lessons": [e["lesson_key"] for e in eps], "commits": [c["sha"] for c in fixes]},
        })

    # loss genes: cause × lane
    loss = defaultdict(list)
    for n in (x for x in lessons if x.get("kind") == "paper_loss"):
        t = n.get("text", "")
        m = re.search(r" on ([A-Za-z0-9_:\-]+)", t)
        lane = m.group(1) if m else ("day_trade" if "day trades" in t else "?")
        loss[(n.get("cause"), lane)].append(n)
    for (cause, lane), rows in loss.items():
        pattern = [{"step": "harvest", "cause": cause, "lane": lane}]
        genes.append({
            "family": "loss", "signature": f"{cause}|{lane}",
            "gene_id": "l_" + _hash({"family": "loss", "pattern": pattern}), "pattern": pattern,
            "evidence": {"recurrence": len(rows), "total_usd": round(sum(r.get("amount") or 0 for r in rows), 2),
                         "first": min(r["date"] for r in rows), "last": max(r["date"] for r in rows)},
            "sources": {"lessons": [r["key"] for r in rows], "commits": []},
        })

    # fossil genes: lane family tested NO_EDGE
    fossils = defaultdict(list)
    for n in (x for x in lessons if x.get("kind") == "verdict"):
        m = re.match(r"Tested (\S+) \((.*?)\) → (\w+)", n.get("text", ""))
        if m and m.group(3) == "NO_EDGE":
            fossils[m.group(1)].append({"config_hash": _hash(m.group(2)), "date": n["date"], "key": n["key"]})
    for lane, rows in fossils.items():
        pattern = [{"step": "test", "lane": lane, "verdict": "NO_EDGE"}]
        genes.append({
            "family": "fossil", "signature": lane,
            "gene_id": "x_" + _hash({"family": "fossil", "pattern": pattern}), "pattern": pattern,
            "evidence": {"recurrence": len(rows), "configs": sorted({r["config_hash"] for r in rows}),
                         "first": min(r["date"] for r in rows), "last": max(r["date"] for r in rows)},
            "sources": {"lessons": [r["key"] for r in rows], "commits": []},
        })
    return [_scrub(g) for g in genes]


# ── stages ────────────────────────────────────────────────────────────────────
def _load_cand(gid: str) -> dict:
    p = CAND / f"{gid}.json"
    if not p.exists():
        raise SystemExit(f"no candidate {gid}")
    return json.loads(p.read_text())


def cmd_harvest(_a) -> int:
    cfg = json.loads(CFG.read_text())
    genes = build_genes(cfg)
    CAND.mkdir(parents=True, exist_ok=True)
    for g in genes:
        p = CAND / f"{g['gene_id']}.json"
        prev = json.loads(p.read_text()) if p.exists() else {}
        g["stage"] = prev.get("stage", "candidate") if prev.get("evidence") == g["evidence"] else "candidate"
        g["replay"], g["promotion"] = prev.get("replay"), prev.get("promotion")
        if g["stage"] == "candidate":
            g["replay"] = None
        g["harvested_at"] = _now()
        p.write_text(json.dumps(g, indent=1))
    write_brief(genes, cfg)
    return 0


def write_brief(genes: list[dict], cfg: dict) -> None:
    fam = defaultdict(list)
    for g in genes:
        fam[g["family"]].append(g)
    banked = {p.name for p in BANK.iterdir()} if BANK.exists() else set()
    L = [f"🧬 GENOME OBSERVER — {dt.date.today()}  ({len(genes)} genes: "
         f"{len(fam['failure'])} failure · {len(fam['loss'])} loss · {len(fam['fossil'])} fossil · {len(banked)} banked)", ""]
    gaps = sorted((g for g in fam["failure"] if g["evidence"]["coverage"] in ("GAP", "PARTIAL")),
                  key=lambda g: -g["evidence"]["recurrence"])
    L.append("FAILURE SHAPES (what keeps hurting the organism)")
    for g in sorted(fam["failure"], key=lambda g: -g["evidence"]["recurrence"]):
        e = g["evidence"]
        cov = {"GAP": "⚠️ GAP — nothing would catch this",
               "PARTIAL": "🟡 PARTIAL — " + str(e.get("partial"))}.get(e["coverage"], "✅ " + ", ".join(e["covered_by"]))
        L.append(f"  {g['signature']:<24} ×{e['recurrence']}  {e['first']}→{e['last']}  fixes {len(e['repair_commits'])}  {cov}")
    L.append("")
    L.append("LOSS GENES (cause × lane)")
    for g in sorted(fam["loss"], key=lambda g: g["evidence"]["total_usd"])[:8]:
        L.append(f"  {g['signature']:<40} ×{g['evidence']['recurrence']}  ${g['evidence']['total_usd']}")
    L.append("")
    L.append("FOSSILS (tested NO_EDGE — don't re-propose unchanged)")
    for g in fam["fossil"]:
        L.append(f"  {g['signature']:<20} {len(g['evidence']['configs'])} configs dead  ({g['evidence']['first']}→{g['evidence']['last']})")
    L.append("")
    need = cfg["min_recurrence_to_promote"]
    ready = [g for g in fam["failure"] if g["evidence"]["recurrence"] >= need and g["gene_id"] not in banked]
    if ready:
        L.append(f"PROMOTABLE (recurrence ≥{need}, operator only): " + ", ".join(f"{g['gene_id']}={g['signature']}" for g in ready))
    BRIEF.write_text("\n".join(L) + "\n")

    # alert only when the GAP set changes (a quiet brief nobody reads is the silent-stall lesson)
    now_gaps = sorted(g["signature"] for g in gaps)
    old = json.loads(GAPS_STATE.read_text()).get("gaps", []) if GAPS_STATE.exists() else None
    if old is None or now_gaps != old:
        new = [s for s in now_gaps if s not in (old or [])]
        if new:
            ALERT.write_text("🧬 Genome Observer: new uncovered failure shape(s) — no sensor or guard would catch these next time:\n"
                             + "\n".join(f"  • {s}: {cfg['signatures'][s]['dna']}" for s in new) + "\n")
        GAPS_STATE.write_text(json.dumps({"at": _now(), "gaps": now_gaps}))
    elif ALERT.exists():
        ALERT.unlink()
    print(BRIEF.read_text())


def cmd_replay(a) -> int:
    g = _load_cand(a.gene)
    cfg = json.loads(CFG.read_text())
    again = {x["gene_id"]: x for x in build_genes(cfg)}
    checks = {
        "reproduces_gene_id": a.gene in again,
        "evidence_identical": a.gene in again and again[a.gene]["evidence"] == g["evidence"],
        "commits_exist": all(_git("cat-file", "-e", s) for s in g["sources"]["commits"]),
        "lessons_exist": set(g["sources"]["lessons"]) <= {x.get("key") for x in _jsonl(LESSONS)},
    }
    ok = all(checks.values())
    g["replay"] = {"at": _now(), "ok": ok, "checks": checks}
    g["stage"] = "replayed" if ok else "candidate"
    (CAND / f"{a.gene}.json").write_text(json.dumps(g, indent=1))
    print(f"replay {a.gene}: {'PASS' if ok else 'FAIL'} {checks}")
    return 0 if ok else 1


def cmd_promote(a) -> int:
    g = _load_cand(a.gene)
    need = json.loads(CFG.read_text())["min_recurrence_to_promote"]
    if g.get("stage") != "replayed" or not (g.get("replay") or {}).get("ok"):
        raise SystemExit(f"refused: {a.gene} stage={g.get('stage')} — run replay first")
    if g["evidence"]["recurrence"] < need:
        raise SystemExit(f"refused: recurrence {g['evidence']['recurrence']} < {need}")
    d = BANK / a.gene
    d.mkdir(parents=True, exist_ok=True)
    v = len(list(d.glob("v*.json"))) + 1
    g["stage"], g["promotion"] = "promoted", {"at": _now(), "by": a.by, "version": v}
    (d / f"v{v}.json").write_text(json.dumps(g, indent=1))
    (CAND / f"{a.gene}.json").write_text(json.dumps(g, indent=1))
    print(f"promoted {a.gene} → {d}/v{v}.json")
    return 0


def cmd_dna(a) -> int:
    d = BANK / a.gene
    vs = sorted(d.glob("v*.json"), key=lambda p: int(p.stem[1:])) if d.exists() else []
    if not vs:
        raise SystemExit(f"refused: {a.gene} is not promoted")
    g = json.loads(vs[-1].read_text())
    sig = g["signature"]
    by = next((s["by"] for s in g["pattern"] if s["step"] == "verify"), ["<none>"])
    scopes = next((s["scopes"] for s in g["pattern"] if s["step"] == "edit"), [])
    print(f"REFLEX DNA — {a.gene} ({sig}) v{g['promotion']['version']}  [template, not code]\n"
          f"  SENSE     detect the '{sig}' shape: {g.get('dna_rule', '')}\n"
          f"  SYNAPSE   append the reading to homeostasis_ledger.jsonl\n"
          f"  DECIDE    FAIL if the shape is present; never act on NOT_SENSED\n"
          f"  ACT       bounded, idempotent repair inside {scopes or ['<operator>']}\n"
          f"  VERIFY    re-sense with {by}\n"
          f"  ROLLBACK  restore the .bak written before ACT\n"
          f"  REMEMBER  note → lessons_ledger.jsonl (never the rendered lessons.md)\n"
          f"  DISAPPEAR exit; no daemon, no residue")
    return 0


def cmd_selftest(_a) -> int:
    tree = ast.parse(Path(__file__).read_text())
    banned = {"eval", "exec", "compile", "__import__"}
    calls = {n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
    imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
               for a in n.names} | {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and n.module}
    sub_calls = [n for n in ast.walk(tree) if isinstance(n, ast.Attribute) and n.attr == "run"
                 and isinstance(n.value, ast.Name) and n.value.id == "subprocess"]
    fake = {"note": "x", "token": "1234567890:AAFakeFakeFakeFakeFakeFakeFakeFake12", "s": "sk-" + "A" * 30}
    results = {
        "no_eval_exec": not (calls & banned),
        "no_importlib": "importlib" not in imports,
        "one_subprocess_site": len(sub_calls) == 1,
        "git_allowlist": _raises(lambda: _git("push")) and _raises(lambda: _git("cat-file", "-p", "HEAD")),
        "scrub_drops_keys": "token" not in _scrub(fake) and _scrub(fake)["s"] == "<scrubbed>",
        "sha_survives_scrub": _scrub("a" * 40) == "a" * 40,
        "gene_id_deterministic": _hash({"a": 1, "b": [2]}) == _hash({"b": [2], "a": 1}),
    }
    for k, v in results.items():
        print(f"  {'✅' if v else '❌'} {k}")
    return 0 if all(results.values()) else 1


def _raises(fn) -> bool:
    try:
        fn()
    except ValueError:
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("harvest")
    sub.add_parser("selftest")
    for c in ("replay", "dna"):
        sub.add_parser(c).add_argument("gene")
    p = sub.add_parser("promote")
    p.add_argument("gene")
    p.add_argument("--by", required=True)
    a = ap.parse_args()
    return {"harvest": cmd_harvest, "replay": cmd_replay, "promote": cmd_promote,
            "dna": cmd_dna, "selftest": cmd_selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
