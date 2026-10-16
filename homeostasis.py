#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Self-regulation for the bot. SENSE every pipeline's throughput and integrity →
#   raise EVENTS → AUTHORIZE against a whitelist + budget → ACT (bounded, idempotent) → VERIFY by
#   re-sensing, never by trusting an exit code → REMEMBER in a ledger. Anything not on the whitelist
#   is an ALERT for a human, never an improvised fix. Pattern: Switchy OS L3 Reflex.
# @jarvis-why: All four bugs found on 2026-10-12 were SILENT STALLS that looked healthy: an inverted
#   paper book posting +65%, fetch_active reading 500 of 16,900 markets, a PolyLLM double supervisor
#   crash-looping for 8 days, and 816 forecasts left ungraded for two months — each discovered only
#   by a human reading numbers seven weeks late. Each one is a throughput or integrity signal a
#   sensor can watch daily.
# @jarvis-warning: PAPER bot, but reflexes DO act: they may re-run brier_loop.py score and kickstart
#   the PolyLLM launchd job. Nothing else. Kill switch: touch homeostasis.disabled (sensors still run,
#   reflexes do not). A sensor that cannot read its input reports NOT_SENSED — never 0, never OK.
# @jarvis-verify: python3 ~/code/polymarket-bot/homeostasis.py --no-act && cat ~/code/polymarket-bot/homeostasis_brief.txt

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
CONFIG = BOT / "homeostasis_config.json"
STATE = BOT / "homeostasis_state.json"
LEDGER = BOT / "homeostasis_ledger.jsonl"
BRIEF = BOT / "homeostasis_brief.txt"
KILL_SWITCH = BOT / "homeostasis.disabled"
PY = sys.executable

OK, WARN, FAIL, NOT_SENSED = "OK", "WARN", "FAIL", "NOT_SENSED"


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def ts(s) -> dt.datetime | None:
    try:
        t = dt.datetime.fromisoformat(str(s).replace("Z", "+00:00"))
        return t if t.tzinfo else t.replace(tzinfo=dt.timezone.utc)
    except Exception:
        return None


def jsonl(name: str) -> list[dict] | None:
    p = BOT / name
    if not p.exists():
        return None
    out = []
    for line in p.read_text().splitlines():
        try:
            out.append(json.loads(line))
        except Exception:
            continue
    return out


def reading(name, status, value, detail, reflex=None) -> dict:
    return {"sensor": name, "status": status, "value": value, "detail": detail, "reflex": reflex}


# ── SENSORS ─────────────────────────────────────────────────────────────────────────────────────

def s_brier_backlog(cfg) -> dict:
    """Forecasts past their end date by > grace days and still ungraded (bug 4, 2026-10-12)."""
    rows = jsonl("brier_ledger.jsonl")
    if rows is None:
        return reading("brier_backlog", NOT_SENSED, None, "brier_ledger.jsonl missing")
    cut = now_utc() - dt.timedelta(days=cfg["grace_days"])
    n = sum(1 for r in rows if r.get("outcome") is None and not r.get("score_terminal")
            and (ts(r.get("end_date")) or now_utc()) < cut)
    st = FAIL if n > cfg["fail_above"] else OK
    return reading("brier_backlog", st, n, f"{n} past-end forecasts ungraded >{cfg['grace_days']}d",
                   "brier_catchup" if st == FAIL else None)


def _count_recent(name, key, days, filt=None) -> int | None:
    rows = jsonl(name)
    if rows is None:
        return None
    cut = now_utc() - dt.timedelta(days=days)
    return sum(1 for r in rows if (filt is None or filt(r)) and (ts(r.get(key)) or dt.datetime.min.replace(tzinfo=dt.timezone.utc)) >= cut)


def s_throughput(cfg) -> list[dict]:
    """Pipelines that should keep producing rows. Zero for a whole window = stalled (OBSERVER wrote
    0 rows in Sep–Oct while its cron reported 'ok')."""
    out = []
    for p in cfg:
        filt = (lambda r, s=p["source"]: r.get("forecast_source") == s) if p.get("source") else None
        n = _count_recent(p["file"], p["key"], p["days"], filt)
        if n is None:
            out.append(reading(p["name"], NOT_SENSED, None, f"{p['file']} missing"))
            continue
        st = OK if n >= p["min"] else p.get("severity", WARN)
        out.append(reading(p["name"], st, n, f"{n} rows in {p['days']}d (min {p['min']})"))
    return out


def off_window_minutes(window: list[int] | None) -> float:
    """Minutes since an [start_h, end_h) ET duty window last closed; 0 while it is open. Lets a
    sensor for a windowed job (live_pulse runs 08:00–20:59 ET → [8, 21]) add its scheduled off-time to the
    staleness budget instead of crying stale every night (2026-10-13: 3 false WARNs at 07:27 ET)."""
    if not window:
        return 0.0
    from zoneinfo import ZoneInfo
    et = now_utc().astimezone(ZoneInfo("America/New_York"))
    start, end = window
    if start <= et.hour < end:
        # first hour after opening: the first run hasn't landed yet — still owe the overnight gap
        return float((start + 24 - end) * 60) if et.hour == start else 0.0
    closed = et.replace(hour=end, minute=0, second=0, microsecond=0)
    if et < closed:
        closed -= dt.timedelta(days=1)
    return (et - closed).total_seconds() / 60


def s_freshness(cfg) -> list[dict]:
    out = []
    for f in cfg:
        p = BOT / f["file"]
        if not p.exists():
            out.append(reading(f"fresh:{f['file']}", NOT_SENSED, None, "file missing"))
            continue
        age_h = (time.time() - p.stat().st_mtime) / 3600
        off_h = off_window_minutes(f.get("window_et")) / 60
        st = OK if age_h <= f["max_age_hours"] + off_h else WARN
        note = f" + {off_h:.1f}h off-window" if off_h else ""
        out.append(reading(f"fresh:{f['file']}", st, round(age_h, 1), f"{age_h:.1f}h old (max {f['max_age_hours']}h{note})"))
    return out


def _launchctl() -> dict[str, tuple[str, str]] | None:
    try:
        txt = subprocess.run(["launchctl", "list"], capture_output=True, text=True, timeout=10).stdout
    except Exception:
        return None
    jobs = {}
    for line in txt.splitlines()[1:]:
        parts = line.split("\t")
        if len(parts) == 3:
            jobs[parts[2]] = (parts[0], parts[1])
    return jobs


def s_polyllm(cfg) -> list[dict]:
    """One owner for :8765 (bug 3, 2026-10-12): healthy, and the port holder IS launchd's PID."""
    out = []
    try:
        with urllib.request.urlopen(cfg["health_url"], timeout=4) as r:
            healthy = r.status == 200
    except Exception:
        healthy = False
    jobs = _launchctl()
    if jobs is None:
        return [reading("polyllm", NOT_SENSED, None, "launchctl unreadable")]
    pid, _ = jobs.get(cfg["label"], ("-", "?"))
    try:
        lsof = subprocess.run(["lsof", "-t", f"-iTCP:{cfg['port']}", "-sTCP:LISTEN"],
                              capture_output=True, text=True, timeout=10).stdout.split()
    except Exception:
        lsof = None
    out.append(reading("polyllm_health", OK if healthy else FAIL, healthy,
                       "healthz ok" if healthy else "healthz DOWN",
                       None if healthy else "polyllm_kickstart"))
    if lsof is None:
        out.append(reading("polyllm_owner", NOT_SENSED, None, "lsof unreadable"))
    elif healthy and pid != "-" and lsof and pid not in lsof:
        out.append(reading("polyllm_owner", FAIL, {"launchd": pid, "port": lsof},
                           f"port held by {lsof}, launchd job PID {pid} — second supervisor?"))
    elif healthy and pid == "-":
        out.append(reading("polyllm_owner", FAIL, {"launchd": pid, "port": lsof},
                           "healthy but launchd job has no PID — an unsupervised copy owns the port"))
    else:
        out.append(reading("polyllm_owner", OK, pid, f"launchd PID {pid} owns :{cfg['port']}"))
    return out


def s_launchd(cfg) -> list[dict]:
    jobs = _launchctl()
    if jobs is None:
        return [reading("launchd", NOT_SENSED, None, "launchctl unreadable")]
    bad = {lbl: st for lbl, (pid, st) in jobs.items()
           if any(lbl.startswith(p) for p in cfg["prefixes"]) and st not in ("0", "-15") and pid == "-"}
    return [reading("launchd_exits", WARN if bad else OK, bad or len(jobs),
                    ("last exit nonzero: " + ", ".join(f"{k}={v}" for k, v in bad.items())) if bad else "all watched jobs exited 0")]


RESTARTS_STATE = BOT / "homeostasis_restarts.json"


def s_restarts(cfg) -> list[dict]:
    """restart_loop gene (10-13 Telegram bot: KeepAlive every 10s for days, last-exit looked fine
    between checks). Count launchd `runs` per watched job; WARN when it climbs faster than allowed."""
    jobs = _launchctl()
    if jobs is None:
        return [reading("restarts", NOT_SENSED, None, "launchctl unreadable")]
    prev = json.loads(RESTARTS_STATE.read_text()) if RESTARTS_STATE.exists() else {}
    t, cur, hot = now_utc(), {}, {}
    for lbl in (l for l in jobs if any(l.startswith(p) for p in cfg["prefixes"])):
        txt = subprocess.run(["launchctl", "print", f"gui/{os.getuid()}/{lbl}"],
                             capture_output=True, text=True, timeout=10).stdout
        m = re.search(r"^\s*runs = (\d+)", txt, re.M)
        if not m:
            continue
        cur[lbl] = int(m.group(1))
        p = prev.get("runs", {}).get(lbl)
        hours = (t - ts(prev["at"])).total_seconds() / 3600 if prev.get("at") else 0
        # 2026-10-16: a StartInterval timer is SUPPOSED to run 3600/interval times an hour (release-tape
        # at 300s = 12/h was flagged as a 15.7/h "restart loop"). Allow 1.5× the schedule, then flag.
        iv = re.search(r"^\s*run interval = (\d+) seconds", txt, re.M)
        allowed = max(cfg["max_runs_per_hour"], 1.5 * 3600 / int(iv.group(1))) if iv else cfg["max_runs_per_hour"]
        if p is not None and hours > 0 and cur[lbl] >= p and (cur[lbl] - p) / hours > allowed:
            hot[lbl] = round((cur[lbl] - p) / hours, 1)
    RESTARTS_STATE.write_text(json.dumps({"at": t.isoformat(), "runs": cur}))
    if not prev:
        return [reading("restarts", OK, len(cur), f"baselined {len(cur)} jobs")]
    return [reading("restarts", WARN if hot else OK, hot or len(cur),
                    ("restart loop: " + ", ".join(f"{k} {v}/h" for k, v in hot.items())) if hot
                    else f"{len(cur)} jobs ≤{cfg['max_runs_per_hour']} runs/h")]


_SECRET_RE = re.compile(rb"\d{8,10}:[A-Za-z0-9_-]{35}|sk-[A-Za-z0-9]{32,}|xox[bp]-[A-Za-z0-9-]{20,}|"
                        rb"[MN][A-Za-z\d]{23,25}\.[\w-]{6}\.[\w-]{27,}")   # telegram, openai, slack, discord


def s_log_hygiene(cfg) -> list[dict]:
    """secret_in_log gene (10-13: a 1.9 GB bot.log printing the rejected token). Reads only the TAIL of
    each log; reports file names, never the matched text."""
    files = sorted({p for g in cfg["globs"] for p in Path.home().glob(g) if p.is_file()})
    leaky, huge = [], []
    for p in files:
        size = p.stat().st_size
        if size > cfg["max_mb"] * 1_048_576:
            huge.append(f"{p.name} {size // 1_048_576}MB")
        with p.open("rb") as f:
            f.seek(max(0, size - cfg["tail_bytes"]))
            if _SECRET_RE.search(f.read()):
                leaky.append(str(p).replace(str(Path.home()), "~"))
    return [reading("log_secrets", FAIL if leaky else OK, leaky or len(files),
                    ("token-shaped string in " + ", ".join(leaky)) if leaky else f"{len(files)} logs clean"),
            reading("log_size", WARN if huge else OK, huge or len(files),
                    ("oversized: " + ", ".join(huge)) if huge else f"all ≤{cfg['max_mb']}MB")]


def _etime_s(pid: str) -> int | None:
    """Elapsed seconds of a pid from `ps -o etime=` ([[dd-]hh:]mm:ss — macOS has no etimes)."""
    try:
        e = subprocess.run(["ps", "-o", "etime=", "-p", pid], capture_output=True, text=True, timeout=5).stdout.strip()
    except Exception:
        return None
    if not e:
        return None
    days, _, hms = e.rpartition("-")
    parts = [int(x) for x in hms.split(":")]
    while len(parts) < 3:
        parts.insert(0, 0)
    return (int(days) if days else 0) * 86400 + parts[0] * 3600 + parts[1] * 60 + parts[2]


def s_hangs(cfg) -> list[dict]:
    """interactive_hang gene (10-13: a job sat on a TCC/privacy prompt with nobody to click). A
    scheduled (non-KeepAlive) job that is STILL running long after it should have exited is hung —
    launchd shows it as merely 'running', and last-exit/restart sensors never fire because it never
    exits. Daemons (plist has KeepAlive) are exempt; they are supposed to run forever."""
    jobs = _launchctl()
    if jobs is None:
        return [reading("hangs", NOT_SENSED, None, "launchctl unreadable")]
    la = Path.home() / "Library" / "LaunchAgents"
    hung, checked = {}, 0
    for lbl, (pid, _st) in jobs.items():
        if pid == "-" or not any(lbl.startswith(p) for p in cfg["prefixes"]):
            continue
        plist = la / f"{lbl}.plist"
        ka = subprocess.run(["plutil", "-extract", "KeepAlive", "raw", "-o", "-", str(plist)],
                            capture_output=True, text=True, timeout=5)
        if ka.returncode == 0 or lbl in cfg.get("exempt", []):
            continue
        checked += 1
        age = _etime_s(pid)
        limit = cfg.get("max_minutes_by_job", {}).get(lbl, cfg["max_minutes"])
        if age is not None and age > limit * 60:
            hung[lbl] = age // 60
    worst = max(hung.values(), default=0)
    status = FAIL if worst > 3 * cfg["max_minutes"] else WARN if hung else OK
    return [reading("hangs", status, hung or checked,
                    ("still running (hung?): " + ", ".join(f"{k} {v}min" for k, v in hung.items())) if hung
                    else f"{checked} scheduled job(s) running, none past {cfg['max_minutes']}min")]


def s_generated(cfg) -> list[dict]:
    """generated_overwrite gene (10-13: a lesson hand-written into lessons.md was silently erased
    when lessons.py re-rendered it from lessons_ledger.jsonl). Every bullet in a rendered view must
    trace to a row in its source ledger; a bullet that doesn't is a hand edit the next render deletes."""
    out = []
    for g in cfg["views"]:
        view, ledger = BOT / g["view"], BOT / g["ledger"]
        if not view.exists() or not ledger.exists():
            out.append(reading(f"generated:{g['view']}", NOT_SENSED, None, "view or ledger missing"))
            continue
        src = set()
        for line in ledger.read_text().splitlines():
            try:
                src.add(" ".join(str(json.loads(line).get(g["field"], "")).split()))
            except Exception:
                pass
        rx = re.compile(g["line_re"])
        orphans = [m.group(1) for m in map(rx.match, view.read_text().splitlines())
                   if m and " ".join(m.group(1).split()) not in src]
        out.append(reading(f"generated:{g['view']}", WARN if orphans else OK, len(orphans) or len(src),
                           (f"{len(orphans)} line(s) not in {g['ledger']} — hand edit, next render erases it: "
                            + orphans[0][:80]) if orphans else f"every line traces to {g['ledger']}"))
    return out


def s_scoreboard(_cfg) -> dict:
    rows = jsonl("scoreboard.jsonl")
    if not rows:
        return reading("scoreboard_integrity", NOT_SENSED, None, "no scoreboard rows")
    last = rows[-1]
    ok = bool(last.get("lanes"))
    return reading("scoreboard_integrity", OK if ok else FAIL, last.get("date"),
                   "latest row has lane verdicts" if ok else f"latest row {last.get('date')} has EMPTY verdicts (trials.db unreadable when it ran?)")


def s_trials_chain(_cfg) -> dict:
    try:
        import trials
        ok, bad = trials.verify_chain()
    except Exception as e:
        return reading("trials_chain", NOT_SENSED, None, f"{type(e).__name__}: {e}")
    return reading("trials_chain", OK if ok else FAIL, bad, "hash chain intact" if ok else f"chain BROKEN at row {bad}")


def s_paper_books(cfg) -> list[dict]:
    """Guard against a book doing the opposite of its label (bug 1, 2026-10-12): a NO-carry book
    must never hold NO below its own min_no."""
    out = []
    try:
        lab = json.loads((BOT / "paper_lab_config.json").read_text())["books"]
    except Exception as e:
        return [reading("paper_books", NOT_SENSED, None, f"config unreadable: {e}")]
    try:
        genome = json.loads((BOT / "genome" / "books.json").read_text())
    except Exception:
        genome = {}
    for book_id, bcfg in {**lab, **genome}.items():
        if bcfg.get("source") != "live_no_carry":
            continue
        p = BOT / "paper_books" / f"{book_id}_state.json"
        if not p.exists():
            continue
        lo = float(bcfg.get("min_no", 0.88)) - cfg["entry_tolerance"]
        st = json.loads(p.read_text())
        wrong = [x for x in st.get("open_positions", []) if x.get("side") != "NO" or float(x.get("entry_price", 0)) < lo]
        out.append(reading(f"book:{book_id}", FAIL if wrong else OK, len(wrong),
                           f"{len(wrong)} position(s) outside the book's own NO band" if wrong else
                           f"{len(st.get('open_positions', []))} open, all inside band"))
    return out


def s_lp_forward(cfg) -> list[dict]:
    p = BOT / "lp_forward_state.json"
    if not p.exists():
        return []
    out = []
    for slug, bk in json.loads(p.read_text()).get("books", {}).items():
        if bk.get("status") != "quoting":
            continue
        age_m = (time.time() - (bk.get("last_ts") or 0)) / 60
        off_m = off_window_minutes(cfg.get("window_et"))
        note = f" (off-window {off_m:.0f} min)" if off_m else ""
        out.append(reading(f"lp:{slug[:30]}", OK if age_m <= cfg["max_stale_minutes"] + off_m else WARN,
                           round(age_m), f"last step {age_m:.0f} min ago{note}"))
    return out


def s_guardians(cfg) -> list[dict]:
    """Every reflex-variant Polymarket guardian points at a LIVE market (2026-10-13: three macro
    guardians sat on settled markets 26–42d and the analyst read a pinned 1.00 as 'Fed hike
    certain'). guardian_roll.py rolls the ones with a roll spec hourly; what it cannot roll lands here."""
    out = []
    for d in cfg["pilot_dirs"]:
        base = Path(d).expanduser()
        variant = base.parent.name
        p = base / "guardian_state.json"
        if not p.exists():
            out.append(reading(f"guardians:{variant}", NOT_SENSED, None, "guardian_state.json missing — guardian_roll.py not running?"))
            continue
        state = json.loads(p.read_text())
        age_h = (now_utc() - (ts(state.get("checked_at")) or now_utc())).total_seconds() / 3600
        rows = state.get("guardians", [])
        dead = [r["name"] for r in rows if r.get("status") == "CLOSED_NO_ROLL"]
        stuck = [r["name"] for r in rows if r.get("status") in ("CLOSED_NO_SUCCESSOR", "NOT_SENSED")]
        if dead:
            st, det = FAIL, f"settled, no roll spec — retire or re-point: {', '.join(dead)}"
        elif stuck or age_h > cfg["max_age_hours"]:
            st = WARN
            det = (f"no successor yet: {', '.join(stuck)}" if stuck else "") + \
                  (f"{'; ' if stuck else ''}state {age_h:.1f}h old (max {cfg['max_age_hours']}h)" if age_h > cfg["max_age_hours"] else "")
        else:
            st, det = OK, f"{len(rows)} live, {len(state.get('rolled', []))} rolled last check"
        out.append(reading(f"guardians:{variant}", st, len(rows) - len(dead) - len(stuck), det))
    return out


def sense(cfg) -> list[dict]:
    rs: list[dict] = []
    for fn, key in ((s_brier_backlog, "brier_backlog"), (s_scoreboard, None), (s_trials_chain, None)):
        try:
            rs.append(fn(cfg.get(key) if key else None))
        except Exception as e:
            rs.append(reading(fn.__name__[2:], NOT_SENSED, None, f"{type(e).__name__}: {e}"))
    for fn, key in ((s_throughput, "throughput"), (s_freshness, "freshness"), (s_polyllm, "polyllm"),
                    (s_launchd, "launchd"), (s_paper_books, "paper_books"), (s_lp_forward, "lp_forward"),
                    (s_guardians, "guardians"), (s_restarts, "restarts"), (s_log_hygiene, "log_hygiene"),
                    (s_hangs, "hangs"), (s_generated, "generated")):
        try:
            rs.extend(fn(cfg[key]))
        except Exception as e:
            rs.append(reading(fn.__name__[2:], NOT_SENSED, None, f"{type(e).__name__}: {e}"))
    return rs


# ── REFLEXES (whitelist) ────────────────────────────────────────────────────────────────────────

def r_brier_catchup(cfg) -> str:
    p = subprocess.run([PY, str(BOT / "brier_loop.py"), "score", "--max-checks", "2000",
                        "--budget-seconds", str(cfg["budget_seconds"])],
                       capture_output=True, text=True, timeout=cfg["budget_seconds"] + 60, cwd=BOT)
    line = next((l for l in p.stdout.splitlines() if "score resolver" in l or l.startswith("score:")), "")
    return f"exit {p.returncode}: {line.strip()[:160]}"


def r_polyllm_kickstart(cfg) -> str:
    target = f"gui/{os.getuid()}/{cfg['label']}"
    p = subprocess.run(["launchctl", "kickstart", "-k", target], capture_output=True, text=True, timeout=120)
    time.sleep(cfg.get("settle_seconds", 20))
    return f"kickstart {target} exit {p.returncode}"


REFLEXES = {"brier_catchup": r_brier_catchup, "polyllm_kickstart": r_polyllm_kickstart}


def authorize(name: str, rcfg: dict, state: dict) -> tuple[bool, str]:
    if name not in REFLEXES or name not in rcfg:
        return False, "not on whitelist"
    if KILL_SWITCH.exists():
        return False, "kill switch homeostasis.disabled present"
    hist = [ts(t) for t in state.get("reflex_runs", {}).get(name, [])]
    hist = [t for t in hist if t and t > now_utc() - dt.timedelta(hours=24)]
    if len(hist) >= rcfg[name]["max_per_day"]:
        return False, f"budget spent ({len(hist)}/{rcfg[name]['max_per_day']} in 24h)"
    if hist and now_utc() - max(hist) < dt.timedelta(minutes=rcfg[name]["cooldown_minutes"]):
        return False, f"cooling down ({rcfg[name]['cooldown_minutes']} min)"
    return True, "authorized"


def act(readings: list[dict], cfg: dict, state: dict, allow: bool) -> list[dict]:
    actions = []
    for r in readings:
        name = r.get("reflex")
        if not name:
            continue
        ok, why = authorize(name, cfg["reflexes"], state) if allow else (False, "--no-act")
        rec = {"reflex": name, "sensor": r["sensor"], "authorized": ok, "why": why}
        if ok:
            state.setdefault("reflex_runs", {}).setdefault(name, []).append(now_utc().isoformat())
            try:
                rec["result"] = REFLEXES[name](cfg["reflexes"][name])
            except Exception as e:
                rec["result"] = f"{type(e).__name__}: {e}"
            # VERIFY by re-sensing — an exit code is not evidence the body is healthy.
            after = [x for x in sense(cfg) if x["sensor"] == r["sensor"]]
            rec["verified"] = bool(after) and after[0]["status"] == OK
            rec["after"] = after[0]["detail"] if after else "sensor vanished"
        actions.append(rec)
    return actions


# ── REMEMBER + REPORT ───────────────────────────────────────────────────────────────────────────

def main() -> int:
    ap = argparse.ArgumentParser(description="sense → act (whitelist) → verify → remember")
    ap.add_argument("--no-act", action="store_true", help="sense and report only")
    a = ap.parse_args()
    cfg = json.loads(CONFIG.read_text())
    state = json.loads(STATE.read_text()) if STATE.exists() else {}
    readings = sense(cfg)
    actions = act(readings, cfg, state, allow=not a.no_act)
    if any(x.get("authorized") for x in actions):
        readings = sense(cfg)

    bad_now = {r["sensor"] for r in readings if r["status"] in (FAIL, NOT_SENSED)}
    bad_before = set(state.get("failing", []))
    new_bad = sorted(bad_now - bad_before)
    healed = sorted(bad_before - bad_now)
    failed_reflex = [x for x in actions if x.get("authorized") and not x.get("verified")]
    alert = bool(new_bad or failed_reflex)
    if not a.no_act:
        state["failing"] = sorted(bad_now)
        state["last_run"] = now_utc().isoformat()
        STATE.write_text(json.dumps(state, indent=2) + "\n")
        with LEDGER.open("a") as f:
            f.write(json.dumps({"ts": now_utc().isoformat(), "readings": readings, "actions": actions}) + "\n")

    icon = {OK: "✅", WARN: "🟡", FAIL: "🔴", NOT_SENSED: "⚪"}
    head = (f"ALERT 🩺 homeostasis — new: {', '.join(new_bad) or '-'}"
            f"{' | reflex failed verify: ' + ', '.join(x['reflex'] for x in failed_reflex) if failed_reflex else ''}"
            if alert else f"QUIET 🩺 homeostasis — {now_utc():%Y-%m-%d %H:%M}Z")
    lines = [head, ""]
    for r in sorted(readings, key=lambda r: [FAIL, NOT_SENSED, WARN, OK].index(r["status"])):
        lines.append(f"{icon[r['status']]} {r['sensor']}: {r['detail']}")
    for x in actions:
        lines.append(f"⚙ reflex {x['reflex']} ← {x['sensor']}: {x['why']}"
                     + (f" → {x.get('result')} | verified={x.get('verified')} ({x.get('after')})" if x.get("authorized") else ""))
    if healed:
        lines.append(f"💚 healed since last run: {', '.join(healed)}")
    if KILL_SWITCH.exists():
        lines.append("⛔ kill switch present — reflexes disabled")
    counts = {s: sum(r["status"] == s for r in readings) for s in (OK, WARN, FAIL, NOT_SENSED)}
    lines += ["", f"[HOMEOSTASIS] ok={counts[OK]} warn={counts[WARN]} fail={counts[FAIL]} "
                  f"not_sensed={counts[NOT_SENSED]} acted={sum(1 for x in actions if x.get('authorized'))}"]
    BRIEF.write_text("\n".join(lines) + "\n")
    print(BRIEF.read_text(), end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
