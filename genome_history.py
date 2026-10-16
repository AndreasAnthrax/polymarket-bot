#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: One training set for genome_replay.py, merged from every ledger that holds
#   (entry NO price, liquidity, horizon, outcome) for a market:
#     no_carry_ledger.jsonl     — NO-carry forward logger (2026-05-31 →), the original replay source
#     calibration_ledger.jsonl  — tail-band calibration logger (2026-07-15 →), NO = 1 − yes_price
#     pmxt_readonly_ledger.jsonl — themed market surface scans (2026-08-08 →); outcomes fetched read-only
#                                  from Gamma for ended markets and cached in genome/pmxt_outcomes.json
#   Each slug appears once, at its EARLIEST sighting in band (when a gene could first have bought it).
#   Every row carries the MARKET OBSERVER regime of its entry day (observer_intake.py), for the
#   skip_risk_off locus.
# @jarvis-why: Andy 2026-10-16: "use the goldmine of data from months ago to improve the genes".
# @jarvis-warning: brier_ledger is deliberately NOT merged: it has no liquidity, and liquidity is the one
#   filter the losses separate on — rows that can't be filtered would bias every gene toward thin books.
#   Entry = NO mid + 1c cross (same convention as no_carry_logger). Read-only on all source ledgers.
# @jarvis-verify: python3 ~/code/polymarket-bot/genome_history.py

from __future__ import annotations

import bisect
import collections
import datetime as dt
import json
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
NO_CARRY = BOT / "no_carry_ledger.jsonl"
CALIB = BOT / "calibration_ledger.jsonl"
PMXT = BOT / "pmxt_readonly_ledger.jsonl"
OBS = BOT / "market_observer_ledger.jsonl"
PMXT_OUT = BOT / "genome" / "pmxt_outcomes.json"
NO_LO, NO_HI = 0.80, 0.99          # widest band any gene can express (schema min_no.lo … max_no.hi)
CROSS = 0.01


def jsonl(p: Path):
    if p.exists():
        for line in p.read_text().splitlines():
            if line.strip():
                yield json.loads(line)


def days_between(a: str, b: str) -> float:
    try:
        x = dt.datetime.fromisoformat(a.replace("Z", "+00:00"))
        y = dt.datetime.fromisoformat(b.replace("Z", "+00:00"))
        if x.tzinfo is None:
            x = x.replace(tzinfo=dt.timezone.utc)
        if y.tzinfo is None:
            y = y.replace(tzinfo=dt.timezone.utc)
        return round((y - x).total_seconds() / 86400, 1)
    except Exception:
        return -1.0


def row(slug, question, no_mid, snap, captured, end, liq, outcome, source) -> dict | None:
    entry = round(min(no_mid + CROSS, 0.999), 4)
    if not (NO_LO <= entry <= NO_HI) or not end:
        return None
    resolved = outcome in ("yes", "no")
    carry = (1 - entry) / entry
    return {"slug": slug, "question": question or "", "no_price": round(no_mid, 4), "entry": entry,
            "snapshot_date": snap, "end_date": end, "days_at_entry": days_between(captured or snap, end),
            "liquidity": float(liq or 0), "status": "resolved" if resolved else "open",
            "outcome": outcome if resolved else None, "resolved_date": None,
            "realized_return": (round(carry, 4) if outcome == "no" else -1.0) if resolved else None,
            "source": source}


def from_no_carry():
    for r in jsonl(NO_CARRY):
        r = dict(r, source="no_carry")
        yield r


def from_calibration():
    for r in jsonl(CALIB):
        o = r.get("outcome")
        outcome = "yes" if o == 1 else "no" if o == 0 else None
        x = row(r["slug"], r.get("question"), 1 - float(r["yes_price"]), r["snapshot_date"],
                r.get("captured_at"), r.get("end_date"), r.get("liquidity"), outcome, "calibration")
        if x:
            x["resolved_date"] = r.get("resolved_date")
            yield x


def pmxt_first_sightings() -> dict[str, dict]:
    first: dict[str, dict] = {}
    for d in jsonl(PMXT):
        for ms in (d.get("themes") or {}).values():
            for m in ms:
                slug, yes = m.get("slug"), m.get("yes")
                if not slug or yes is None or slug in first:
                    continue
                if NO_LO <= (1 - float(yes)) + CROSS <= NO_HI:
                    first[slug] = dict(m, _date=d["date"], _at=d.get("generated_at"))
    return first


def resolve_pmxt(first: dict[str, dict], today: str) -> dict:
    """Read-only Gamma lookups for ended markets only; cached so each slug is asked about once resolved."""
    cache = json.loads(PMXT_OUT.read_text()) if PMXT_OUT.exists() else {}
    import no_carry_scan as S
    asked = 0
    for slug, m in first.items():
        if slug in cache and cache[slug] in ("yes", "no"):
            continue
        if (m.get("end_date") or "9999") >= today:
            continue
        try:
            g = S.get(S.GAMMA, {"slug": slug, "closed": "true"})
            mk = g[0] if isinstance(g, list) and g else None
            asked += 1
            prices = [float(x) for x in json.loads(mk.get("outcomePrices"))] if mk and mk.get("closed") else []
        except Exception:
            prices = []
        if set(prices) == {0.0, 1.0}:
            cache[slug] = "no" if prices[1] == 1.0 else "yes"
        else:
            cache[slug] = "pending"
    PMXT_OUT.parent.mkdir(parents=True, exist_ok=True)
    PMXT_OUT.write_text(json.dumps(cache, indent=1, sort_keys=True) + "\n")
    return cache


def from_pmxt(fetch: bool):
    first = pmxt_first_sightings()
    today = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")
    cache = resolve_pmxt(first, today) if fetch else (json.loads(PMXT_OUT.read_text()) if PMXT_OUT.exists() else {})
    for slug, m in first.items():
        x = row(slug, m.get("question"), 1 - float(m["yes"]), m["_date"], m.get("_at"), m.get("end_date"),
                m.get("liquidity"), cache.get(slug), "pmxt")
        if x:
            yield x


def regimes() -> tuple[list[str], list[str]]:
    by_day = {}
    for r in jsonl(OBS):
        by_day[r["date"]] = r["regime"]
    days = sorted(by_day)
    return days, [by_day[d] for d in days]


def build(fetch: bool = False) -> list[dict]:
    """Earliest in-band sighting per slug across sources; a resolved outcome from any source wins."""
    best: dict[str, dict] = {}
    for src in (from_no_carry(), from_calibration(), from_pmxt(fetch)):
        for r in src:
            cur = best.get(r["slug"])
            if cur is None or r["snapshot_date"] < cur["snapshot_date"]:
                if cur and cur["status"] == "resolved" and r["status"] != "resolved":
                    r = dict(r, status="resolved", outcome=cur["outcome"],
                             realized_return=((1 - r["entry"]) / r["entry"]) if cur["outcome"] == "no" else -1.0)
                best[r["slug"]] = r
            elif cur["status"] != "resolved" and r["status"] == "resolved":
                cur.update(status="resolved", outcome=r["outcome"],
                           realized_return=((1 - cur["entry"]) / cur["entry"]) if r["outcome"] == "no" else -1.0)
    days, regs = regimes()
    for r in best.values():
        i = bisect.bisect_right(days, r["snapshot_date"]) - 1
        r["regime"] = regs[i] if i >= 0 else "unknown"
    return sorted(best.values(), key=lambda r: (r["snapshot_date"], r["slug"]))


def main() -> int:
    rows = build(fetch=True)
    res = [r for r in rows if r["status"] == "resolved"]
    by = collections.Counter(r["source"] for r in res)
    print(f"genome history: {len(rows)} markets in NO band {NO_LO}-{NO_HI}, {len(res)} resolved "
          f"({', '.join(f'{k} {v}' for k, v in by.most_common())}); "
          f"{min(r['snapshot_date'] for r in rows)} → {max(r['snapshot_date'] for r in rows)}")
    print("regime of resolved rows:", dict(collections.Counter(r["regime"] for r in res)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
