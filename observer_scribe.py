#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: The ONLY sanctioned write path for OBSERVER forecasts into brier_ledger.jsonl.
#   Root-cause fix for the 2026-07-04 lookahead contamination: the old path (brier_loop snapshot →
#   pending → forecast) let the agent fill forecasts into STALE captured rows — sometimes hours after
#   the market had ended (e.g. 'Morocco 99%' logged 4h post-match), and always showed the agent the
#   crowd price (anchoring). This scribe: (a) serves candidates PRICE-BLIND, (b) re-fetches live
#   market state at write time, (c) refuses contaminated forecasts with explicit O_* codes into
#   observer_refusals.jsonl, (d) writes clean rows with a full capture of market state + provenance
#   + contamination_check=PASS, (e) can quarantine-tag legacy tainted rows (marked correction, never
#   deletion), and (f) validates the ledger (non-zero exit on violation) so the cron can self-check.
# @jarvis-warning: PAPER / forecasts only. No orders. Never deletes ledger rows. brier_loop.py
#   `forecast` is hard-deprecated in favor of this (kept behind --force-legacy for emergencies).
# @jarvis-verify: python3 ~/code/polymarket-bot/observer_scribe.py candidates --limit 3 && python3 ~/code/polymarket-bot/observer_scribe.py validate

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import signal
import sys
import uuid
from pathlib import Path
from zoneinfo import ZoneInfo

import no_carry_scan as S            # reuse get(), GAMMA, parse_iso()
import harvest_quality as HQ         # reuse category_of()

BOT = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT / "brier_ledger.jsonl"
REFUSALS = BOT / "observer_refusals.jsonl"
ET = ZoneInfo("America/New_York")
SOURCE = "observer"
FIX_DATE = "2026-07-04"              # rows forecasted after this date must be new-schema
CANDIDATE_FETCH_TIMEOUT = float(os.environ.get("OBSERVER_CANDIDATE_FETCH_TIMEOUT", "35"))


class CandidateFetchTimeout(TimeoutError):
    pass


def _candidate_timeout(_signum, _frame):
    raise CandidateFetchTimeout(f"gamma candidate fetch exceeded {CANDIDATE_FETCH_TIMEOUT:.0f}s")


def now_utc() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    return [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]


def write_ledger(rows) -> None:
    LEDGER.write_text("".join(json.dumps(r) + "\n" for r in rows))


def append_jsonl(path: Path, row: dict) -> None:
    with path.open("a") as f:
        f.write(json.dumps(row) + "\n")


def fetch_market(slug: str):
    """(state, market): state in open|closed|missing|error. Checks open first, then closed."""
    try:
        g = S.get(S.GAMMA, {"slug": slug})
        if isinstance(g, list) and g:
            return "open", g[0]
        g = S.get(S.GAMMA, {"slug": slug, "closed": "true"})
        if isinstance(g, list) and g:
            return "closed", g[0]
        return "missing", None
    except Exception:
        return "error", None


def yes_price(m) -> float | None:
    try:
        p = [float(x) for x in json.loads(m.get("outcomePrices"))]
        return p[0] if len(p) == 2 else None
    except Exception:
        return None


# ------------------------------------------------------------- contamination checks

def contamination_check(state, m, now) -> tuple[str, str] | None:
    """Return (code, reason) if contaminated, None if clean to forecast."""
    if state in ("missing", "error"):
        return "O_NO_MARKET_STATE", f"gamma lookup returned {state} — cannot capture market state cleanly"
    if state == "closed" or m.get("closed"):
        return "O_CLOSED", "market is closed"
    yp = yes_price(m)
    if yp is None:
        return "O_NO_MARKET_STATE", "outcomePrices unparseable — no clean crowd price"
    if yp in (0.0, 1.0):
        return "O_RESOLVED", f"outcome effectively decided (YES price {yp})"
    end = S.parse_iso(m.get("endDate"))
    if end is None:
        return "O_BAD_TIME_ORDER", "no parseable resolution deadline (endDate)"
    if now >= end:
        return "O_TIMESTAMP_AFTER_RESOLUTION", f"forecast time {now.isoformat(timespec='seconds')} is past endDate {m.get('endDate')}"
    gst = S.parse_iso(m.get("gameStartTime"))
    if gst and now >= gst:
        return "O_EVENT_STARTED", f"event started {m.get('gameStartTime')} — live-action market, outcome info may be public"
    if gst and gst > end:
        return "O_BAD_TIME_ORDER", "gameStartTime after endDate — market timestamps inconsistent"
    return None


# ------------------------------------------------------------- candidates (PRICE-BLIND)

def cmd_candidates(a) -> int:
    """Fresh open markets in the uncertain band, printed WITHOUT crowd prices (anti-anchoring).
    The band filter uses the live price server-side; the agent never sees it."""
    now = now_utc()
    old_handler = signal.getsignal(signal.SIGALRM)
    try:
        signal.signal(signal.SIGALRM, _candidate_timeout)
        signal.setitimer(signal.ITIMER_REAL, max(1.0, CANDIDATE_FETCH_TIMEOUT))
        # 2026-10-12: ask gamma for the horizon/volume window server-side. The old unfiltered fetch
        # read 500 of ~17k markets (no_carry_scan pagination bug) and returned 0 candidates every
        # day from Sep 3 to Oct 12 — the OBSERVER "stall" while its cron reported ok.
        ms = S.fetch_active(min_liq=0, max_rows=3000, extra={
            "end_date_min": (now + dt.timedelta(days=a.min_days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "end_date_max": (now + dt.timedelta(days=a.max_days)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "volume_num_min": str(int(a.min_vol))})
    except CandidateFetchTimeout as e:
        print(f"warning: {e}; continuing with 0 candidates", file=sys.stderr)
        ms = []
    except Exception as e:
        print(f"error: gamma fetch failed: {e}", file=sys.stderr)
        return 1
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, old_handler)
    ledger_slugs = {r.get("slug") for r in read_ledger()
                    if r.get("forecast_source") == SOURCE and r.get("outcome") is None}
    out = []
    for m in ms:
        slug = m.get("slug")
        if not slug or slug in ledger_slugs:
            continue
        yp = yes_price(m)
        if yp is None or not (a.min_prob <= yp <= a.max_prob):
            continue
        try:
            vol = float(m.get("volumeNum") or m.get("volume") or 0)
        except Exception:
            vol = 0.0
        if vol < a.min_vol:
            continue
        if contamination_check("open", m, now):
            continue
        end = S.parse_iso(m.get("endDate"))
        days = (end - now).total_seconds() / 86400
        if not (a.min_days <= days <= a.max_days):
            continue
        out.append((days, slug, m))
    # Research can move a forecast on politics, macro, geopolitics; it can't on a live match, an
    # e-sports game or a crypto price threshold. Those still fill leftover slots — just last. One
    # candidate per event so a match and its handicap market don't take two of the slots.
    def researchable(m) -> int:
        cat = HQ.category_of(m.get("question"), m.get("category"))
        return 1 if (m.get("gameStartTime") or cat in ("sports", "crypto")) else 0
    out.sort(key=lambda t: (researchable(t[2]), t[0]))
    seen_events, picked = set(), []
    for days, slug, m in out:
        ev = ((m.get("events") or [{}])[0] or {}).get("slug") or slug
        if ev in seen_events:
            continue
        seen_events.add(ev)
        picked.append((days, slug, m))
    out = picked
    for days, slug, m in out[: a.limit]:
        cat = HQ.category_of(m.get("question"), m.get("category"))
        gst = m.get("gameStartTime") or "-"
        print(f"{slug} | {cat} | ends {m.get('endDate','?')[:16]} ({days:.1f}d) | event_start {str(gst)[:16]} | {(m.get('question') or '')[:80]}")
    print(f"({min(len(out), a.limit)} clean candidates — crowd prices withheld on purpose; "
          f"forecast from research only)")
    return 0


# ------------------------------------------------------------- forecast (the clean write)

def cmd_forecast(a) -> int:
    if not (0.0 <= a.prob <= 1.0):
        print("error: --prob must be in [0,1]", file=sys.stderr)
        return 2
    now = now_utc()
    state, m = fetch_market(a.slug)
    bad = contamination_check(state, m, now)
    if bad:
        code, reason = bad
        ref = {"timestamp_utc": now.isoformat(timespec="seconds"),
               "market_slug": a.slug,
               "market_title": (m.get("question") if m else None),
               "refusal_code": code, "reason": reason,
               "market_status": state if not (m and m.get("closed")) else "closed",
               "event_start_time": (m.get("gameStartTime") if m else None),
               "resolution_time": (m.get("endDate") if m else None),
               "crowd_price_if_available": yes_price(m) if m else None,
               "attempted_prob": round(a.prob, 4), "source": SOURCE}
        append_jsonl(REFUSALS, ref)
        print(f"[REFUSED] {code} — {reason}  (logged to observer_refusals.jsonl; this is a correct outcome)")
        return 0
    yp = yes_price(m)
    end = S.parse_iso(m.get("endDate"))
    try:
        liq = float(m.get("liquidityNum") or m.get("liquidity") or 0)
    except Exception:
        liq = 0.0
    try:
        vol = float(m.get("volumeNum") or m.get("volume") or 0)
    except Exception:
        vol = 0.0

    def fnum(k):
        try:
            return float(m.get(k)) if m.get(k) not in (None, "") else None
        except Exception:
            return None

    row = {
        # legacy schema (brier_loop / scoreboard / strategy_v2 compatibility)
        "captured_at": now.isoformat(timespec="seconds"),
        "forecasted_at": now.isoformat(timespec="seconds"),
        "slug": a.slug,
        "question": (m.get("question") or "")[:120],
        "market_prob": round(yp, 4),
        "forecast_prob": round(a.prob, 4),
        "forecast_source": SOURCE,
        "end_date": m.get("endDate"),
        "outcome": None,
        # clean-schema extensions (2026-07-04 integrity fix)
        "forecast_id": f"obs-{now.strftime('%Y%m%dT%H%M%S')}-{uuid.uuid4().hex[:8]}",
        "timestamp_utc": now.isoformat(timespec="seconds"),
        "timestamp_et": now.astimezone(ET).isoformat(timespec="seconds"),
        "market_slug": a.slug,
        "market_title": (m.get("question") or "")[:120],
        "crowd_price_at_forecast": round(yp, 4),
        "observer_probability": round(a.prob, 4),
        "divergence": round(a.prob - yp, 4),
        "category": HQ.category_of(m.get("question"), m.get("category")),
        "best_bid": fnum("bestBid"), "best_ask": fnum("bestAsk"), "spread": fnum("spread"),
        "liquidity": round(liq, 0), "volume": round(vol, 0),
        "market_status_at_forecast": "open",
        "event_start_time": m.get("gameStartTime"),
        "resolution_deadline": m.get("endDate"),
        "time_to_resolution_days": round((end - now).total_seconds() / 86400, 2),
        "data_sources_used": a.sources or "unspecified",
        "evidence_summary": (a.evidence or "unspecified")[:300],
        "confidence_label": a.confidence,
        "contamination_check": "PASS",
        "reason_code": "O_ACCEPTED",
    }
    append_jsonl(LEDGER, row)
    print(f"[ACCEPTED] {a.slug} P(YES)={a.prob:.2f} vs crowd {yp:.2f} (div {a.prob - yp:+.2f}) "
          f"| {row['category']} | resolves {row['time_to_resolution_days']}d | contamination_check=PASS")
    return 0


# ------------------------------------------------------------- refuse (agent-initiated)

def cmd_refuse(a) -> int:
    now = now_utc()
    state, m = fetch_market(a.slug)
    ref = {"timestamp_utc": now.isoformat(timespec="seconds"),
           "market_slug": a.slug,
           "market_title": (m.get("question") if m else None),
           "refusal_code": a.code, "reason": a.reason,
           "market_status": state,
           "event_start_time": (m.get("gameStartTime") if m else None),
           "resolution_time": (m.get("endDate") if m else None),
           "crowd_price_if_available": yes_price(m) if m else None,
           "source": SOURCE}
    append_jsonl(REFUSALS, ref)
    print(f"[REFUSED] {a.code} — {a.slug}: {a.reason}")
    return 0


# ------------------------------------------------------------- quarantine (marked correction)

def _ts(s):
    try:
        return dt.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except Exception:
        return None


def taint_reason(r) -> str | None:
    if r.get("forecast_prob") is None:
        return None                      # crowd-baseline rows carry no forecast claim
    ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
    if ft and et and ft > et:
        return "post_resolution"
    if ft and ct and (ft - ct).total_seconds() > 2 * 3600:
        return "stale_crowd_gap"
    if r.get("forecast_source") and ft is None:
        return "missing_forecast_timestamp"
    return None


def cmd_quarantine(a) -> int:
    rows = read_ledger()
    counts: dict[str, dict[str, int]] = {}
    n = 0
    for r in rows:
        if r.get("quarantined"):
            continue
        t = taint_reason(r)
        if t:
            r["quarantined"] = t
            r["quarantine_note"] = "lookahead-contamination audit 2026-07-04 (marked correction, row preserved)"
            src = r.get("forecast_source") or "none"
            counts.setdefault(src, {}).setdefault(t, 0)
            counts[src][t] += 1
            n += 1
    if not a.dry_run:
        write_ledger(rows)
    print(f"quarantine{' (dry-run)' if a.dry_run else ''}: {n} row(s) tagged")
    for src in sorted(counts):
        print(f"  {src:<30} " + ", ".join(f"{k}={v}" for k, v in sorted(counts[src].items())))
    already = sum(1 for r in rows if r.get("quarantined"))
    print(f"  total quarantined in ledger: {already}")
    return 0


# ------------------------------------------------------------- validate

def cmd_validate(a) -> int:
    rows = read_ledger()
    obs = [r for r in rows if r.get("forecast_source") == SOURCE and r.get("forecast_prob") is not None]
    problems = []
    for i, r in enumerate(rows):
        if r.get("forecast_source") != SOURCE or r.get("forecast_prob") is None:
            continue
        if r.get("quarantined"):
            continue                    # tagged legacy contamination — excluded from scoring, OK
        ft, ct, et = _ts(r.get("forecasted_at")), _ts(r.get("captured_at")), _ts(r.get("end_date"))
        slug = r.get("slug") or r.get("market_slug") or f"row{i}"
        if ft is None or ct is None:
            problems.append(f"{slug}: missing forecast/capture timestamp")
            continue
        if r.get("market_prob") is None:
            problems.append(f"{slug}: missing crowd price")
        if et and ft > et:
            problems.append(f"{slug}: forecast timestamp after resolution deadline")
        if (ft - ct).total_seconds() > 2 * 3600:
            problems.append(f"{slug}: forecast {((ft-ct).total_seconds()/3600):.1f}h after crowd capture")
        if str(r.get("forecasted_at", "")) > FIX_DATE + "T23:59":
            # new-schema requirements for rows written after the fix
            if r.get("contamination_check") != "PASS":
                problems.append(f"{slug}: post-fix row without contamination_check=PASS")
            if not r.get("category"):
                problems.append(f"{slug}: post-fix row missing category")
            if not r.get("market_status_at_forecast"):
                problems.append(f"{slug}: post-fix row missing market_status_at_forecast")
    q = sum(1 for r in rows if r.get("quarantined"))
    print(f"validate: {len(obs)} observer forecast rows | quarantined {q} | violations {len(problems)}")
    for p in problems[:20]:
        print(f"  ✗ {p}")
    if problems:
        print("VALIDATE: FAIL")
        return 1
    print("VALIDATE: OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="OBSERVER scribe — the only sanctioned forecast write path (paper)")
    sub = ap.add_subparsers(required=True)

    c = sub.add_parser("candidates", help="fresh clean open markets, PRICE-BLIND")
    c.add_argument("--limit", type=int, default=8)
    c.add_argument("--min-prob", type=float, default=0.20)
    c.add_argument("--max-prob", type=float, default=0.80)
    c.add_argument("--min-vol", type=float, default=10000.0)
    c.add_argument("--min-days", type=float, default=0.25)
    c.add_argument("--max-days", type=float, default=21.0)
    c.set_defaults(fn=cmd_candidates)

    f = sub.add_parser("forecast", help="record one forecast (re-checks live state; refuses contamination)")
    f.add_argument("--slug", required=True)
    f.add_argument("--prob", type=float, required=True)
    f.add_argument("--sources", default="")
    f.add_argument("--evidence", default="")
    f.add_argument("--confidence", default="medium", choices=["low", "medium", "high"])
    f.set_defaults(fn=cmd_forecast)

    r = sub.add_parser("refuse", help="log an agent-initiated refusal (e.g. outcome already public)")
    r.add_argument("--slug", required=True)
    r.add_argument("--code", required=True,
                   choices=["O_CLOSED", "O_RESOLVED", "O_EVENT_STARTED", "O_DECISIVE_INFO_PUBLIC",
                            "O_NO_MARKET_STATE", "O_TIMESTAMP_AFTER_RESOLUTION", "O_BAD_TIME_ORDER"])
    r.add_argument("--reason", required=True)
    r.set_defaults(fn=cmd_refuse)

    q = sub.add_parser("quarantine", help="tag legacy timestamp-tainted rows (marked correction, no deletion)")
    q.add_argument("--dry-run", action="store_true")
    q.set_defaults(fn=cmd_quarantine)

    v = sub.add_parser("validate", help="integrity scan of observer rows; exit 1 on violation")
    v.set_defaults(fn=cmd_validate)

    a = ap.parse_args()
    return a.fn(a)


if __name__ == "__main__":
    sys.exit(main())
