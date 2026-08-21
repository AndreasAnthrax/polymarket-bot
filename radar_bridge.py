#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Bridge external agent-layer state into the bot. RADAR already ingests SEC
#   EDGAR 8-Ks (#sec-filings) and computes a sector-ETF trend pulse (#market-trends), and
#   PolyLLM already tracks free-tier token burn — the bot read none of it. This banks all
#   three so the desk can show what the scans knew and what the LLM budget looks like.
# @jarvis-warning: READ-ONLY BRIDGE. Reads ~/.openclaw archives only, never writes there,
#   never posts to Discord (RADAR already does). Deliberately does NOT feed the macro gate:
#   the day-trade universe is broad ETFs, a single-name 8-K is context, and there is no
#   evidence filing density predicts anything. The ledger accrues so that becomes testable.
# @jarvis-verify: python3 ~/code/polymarket-bot/radar_bridge.py && tail -2 ~/code/polymarket-bot/sec_filings_ledger.jsonl

from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from paper_lab import atomic_write, read_json, read_jsonl

BOT = Path(os.environ.get("BOT_DIR", Path.home() / "code" / "polymarket-bot"))
SEC_ARCHIVE = Path.home() / ".openclaw/memory/reflex-brain/reflex/sec-filings"
TREND_PULSE = Path.home() / ".openclaw/radar/state/trend_pulse/latest.json"
POLYLLM_CAPACITY = os.environ.get("POLYLLM_CAPACITY_URL", "http://127.0.0.1:8765/capacity")
NEWSFLOW = Path.home() / ".openclaw/reflexes/newsflow/pilot/artifacts"

# Which lane each watch prefix belongs to — mirrors newsflow/radar/lanes.yaml match_watches.
_NEWSFLOW_BUCKET = (("geo_", "geo"), ("geopolitical_", "geo"), ("mkt_", "market"),
                    ("cb_", "official"), ("data_", "official"), ("energy_", "official"))

SEC_LEDGER = BOT / "sec_filings_ledger.jsonl"
OUT_JSON = BOT / "radar_bridge_snapshot.json"
OUT_TXT = BOT / "radar_bridge_brief.txt"

# "📄 **SEC 8-K filed** — ADVANCED MICRO DEVICES INC (**$AMD**) · 2026-08-17"
TICKER_RE = re.compile(r"\*\*\$([A-Z.\-]{1,6})\*\*")
ITEM_RE = re.compile(r"^- (Item [\d.]+) — (.+)$", re.M)
LINK_RE = re.compile(r"(https://www\.sec\.gov/Archives/edgar/\S+)")


def parse_frontmatter(text: str) -> dict[str, str]:
    """The archive files are YAML-fronted markdown. Only flat scalars are needed here, so a
    tiny parser beats adding a yaml dependency to a stdlib-only lane."""
    if not text.startswith("---"):
        return {}
    end = text.find("\n---", 3)
    if end == -1:
        return {}
    out: dict[str, str] = {}
    for line in text[3:end].splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        out[k.strip()] = v.strip().strip('"')
    return out


def harvest_sec() -> tuple[list[dict[str, Any]], int]:
    """Append new 8-K cards to the ledger, deduped on the RADAR accession dedupe_key."""
    existing = read_jsonl(SEC_LEDGER)
    seen = {r.get("dedupe_key") for r in existing}
    added: list[dict[str, Any]] = []
    if not SEC_ARCHIVE.exists():
        return existing, 0
    for f in sorted(SEC_ARCHIVE.glob("*.md")):
        try:
            text = f.read_text()
        except OSError:
            continue
        fm = parse_frontmatter(text)
        key = fm.get("dedupe_key")
        if not key or key in seen:
            continue
        title = fm.get("title", "")
        ticker = TICKER_RE.search(title)
        link = LINK_RE.search(text)
        added.append({
            "dedupe_key": key,
            "accession": key.replace("sec-8k-", ""),
            "ts": fm.get("ts"),
            "filed_date": (fm.get("ts") or "")[:10],
            "ticker": ticker.group(1) if ticker else None,
            "title": title,
            "items": [f"{c} — {d}" for c, d in ITEM_RE.findall(text)],
            "link": link.group(1) if link else None,
            "source": "radar:sec-filings",
        })
        seen.add(key)
    if added:
        with open(SEC_LEDGER, "a") as fh:
            for r in sorted(added, key=lambda r: str(r.get("ts"))):
                fh.write(json.dumps(r, sort_keys=True) + "\n")
    return existing + added, len(added)


def read_trend_pulse() -> dict[str, Any]:
    """Sector-ETF regime read already computed by the RADAR trend-pulse lane."""
    d = read_json(TREND_PULSE, {}) or {}
    rows = d.get("rows") or []
    states: dict[str, int] = {}
    for r in rows:
        s = r.get("state", "?")
        states[s] = states.get(s, 0) + 1
    return {
        "generated_at": d.get("generated_at"),
        "status": d.get("status"),
        "counts": states,
        "rows": [{k: r.get(k) for k in
                  ("ticker", "sector", "state", "combined_score", "day_change_pct")}
                 for r in sorted(rows, key=lambda r: -(r.get("combined_score") or 0))],
    }


def read_newsflow(limit: int = 40) -> dict[str, Any]:
    """Recent headlines from the newsflow REFLEX variant.

    Reads the pilot's artifact cards directly rather than the Discord posts, so the desk sees
    everything the variant DETECTED — including items the RADAR lane gates suppressed. That
    distinction matters: a gated item is evidence the watch is alive, and counting only posted
    cards would make a healthy-but-quiet lane look dead.

    Artifacts prune at 14 days (run_reflex.sh), which is why the counts are banked daily by
    the day-trade gate rather than recomputed from history.
    """
    out: dict[str, Any] = {"total": 0, "counts": {"geo": 0, "market": 0, "official": 0},
                           "recent": [], "available": NEWSFLOW.exists()}
    if not NEWSFLOW.exists():
        return out
    field = lambda t, k: (re.search(rf"^- \*\*{k}:\*\* (.+)$", t, re.M) or [None, None])[1]
    rows = []
    for f in NEWSFLOW.glob("*.md"):
        try:
            txt = f.read_text()
            mtime = f.stat().st_mtime
        except OSError:
            continue
        watch = field(txt, "watch") or f.name.split("_20")[0]
        bucket = next((b for pre, b in _NEWSFLOW_BUCKET if watch.startswith(pre)), "other")
        rows.append({
            "watch": watch,
            "bucket": bucket,
            "title": (field(txt, "title") or "").strip(),
            "link": (field(txt, "link") or field(txt, "locator") or "").strip(),
            "detected": (field(txt, "detected") or "").strip(),
            "_mtime": mtime,
        })
        out["counts"][bucket] = out["counts"].get(bucket, 0) + 1
    rows.sort(key=lambda r: -r["_mtime"])
    for r in rows[:limit]:
        r.pop("_mtime", None)
    out["recent"] = rows[:limit]
    out["total"] = sum(out["counts"].values())
    return out


def read_llm_capacity() -> dict[str, Any]:
    """Free-tier token budget vs. usage, from the PolyLLM shim.

    Loopback and cheap, but never fatal: a shim that is down must not break the bridge, so
    the failure is recorded as a field rather than raised. Reported honestly as `ok: False`
    instead of a zeroed budget, which would read as "plenty of headroom".
    """
    import urllib.request
    try:
        req = urllib.request.Request(POLYLLM_CAPACITY, headers={"Accept": "application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "error": str(e)[:160]}
    totals = d.get("totals") or {}
    provs = d.get("providers") or {}
    budget = int(totals.get("daily_token_budget") or 0)
    # `totals.daily_tokens_used` only aggregates providers that declare a provider-level tpd
    # cap. Gemini and groq are capped per-MODEL, so their burn is excluded and the total
    # reads 0 while they are plainly being used. Sum the per-provider figures instead, and
    # keep the capped subtotal separate so the percentage stays meaningful.
    used_all = sum(int(v.get("tokens_today") or 0) for v in provs.values())
    used_capped = int(totals.get("daily_tokens_used") or 0)
    return {
        "ok": True,
        "daily_token_budget": budget,
        "daily_tokens_used": used_all,
        "daily_tokens_used_capped": used_capped,
        # percentage is capped-usage over capped-budget — mixing uncapped burn into the
        # numerator would understate nothing but overstate the ratio against a partial cap
        "daily_pct": round(used_capped / budget, 4) if budget else None,
        "lifetime_budget": int(totals.get("lifetime_budget") or 0),
        "lifetime_used": int(totals.get("lifetime_used") or 0),
        "calls_today": sum(int(v.get("calls_today") or 0) for v in provs.values()),
        "providers": {k: {"accounts": v.get("accounts"), "calls_today": v.get("calls_today"),
                          "tokens_today": v.get("tokens_today"),
                          "daily_token_pct": v.get("daily_token_pct")}
                      for k, v in provs.items()},
    }


def main() -> int:
    filings, new = harvest_sec()
    pulse = read_trend_pulse()
    llm = read_llm_capacity()
    news = read_newsflow()
    recent = sorted(filings, key=lambda r: str(r.get("ts")), reverse=True)[:10]

    snapshot = {
        "generated_at": __import__("datetime").datetime.now(
            __import__("datetime").timezone.utc).replace(microsecond=0).isoformat(),
        "mode": "radar_bridge_read_only",
        "source_note": ("Mirrors RADAR lanes the bot did not read: handlers/sec.py "
                        "(#sec-filings) and handlers/trend_pulse.py (#market-trends). "
                        "Context only — not wired into the macro gate."),
        "sec": {"total": len(filings), "new_this_run": new, "recent": recent},
        "trend_pulse": pulse,
        "llm_capacity": llm,
        "newsflow": news,
    }
    atomic_write(OUT_JSON, json.dumps(snapshot, indent=2, sort_keys=True) + "\n")

    L = ["🛰️ RADAR BRIDGE — read-only context", ""]
    L.append(f"── SEC 8-K FILINGS ── ({len(filings)} banked, {new} new this run)")
    for r in recent[:5]:
        L.append(f"   {r.get('filed_date')}  ${r.get('ticker') or '?':<6} "
                 f"{len(r.get('items') or [])} item(s)")
    L.append("")
    L.append(f"── SECTOR TREND PULSE ── ({pulse.get('status')}, {pulse.get('counts')})")
    for r in (pulse.get("rows") or [])[:5]:
        L.append(f"   {r['ticker']:<6} {str(r['state']):<7} score={r.get('combined_score')} "
                 f"({r.get('day_change_pct')}%)  {r.get('sector')}")
    L.append("")
    if news.get("available"):
        L.append(f"── NEWSFLOW ── ({news['total']} cards: "
                 + " · ".join(f"{k} {v}" for k, v in sorted(news["counts"].items())) + ")")
        for r in news["recent"][:5]:
            L.append(f"   [{r['bucket']:<8}] {r['title'][:74]}")
        L.append("")

    if llm.get("ok"):
        L.append(f"── LLM TOKEN BUDGET ── ({llm['calls_today']} calls today)")
        L.append(f"   {llm['daily_tokens_used']:,} tokens today across all providers; "
                 f"{llm['daily_tokens_used_capped']:,} of {llm['daily_token_budget']:,} "
                 f"against declared caps"
                 + (f" ({llm['daily_pct']*100:.2f}%)" if llm.get("daily_pct") is not None else ""))
        hot = sorted(llm["providers"].items(),
                     key=lambda kv: -(kv[1].get("tokens_today") or 0))[:4]
        for k, v in hot:
            L.append(f"   {k:<16} {v.get('calls_today', 0):>4} calls  "
                     f"{v.get('tokens_today', 0):>9,} tok")
    else:
        L.append(f"── LLM TOKEN BUDGET ── \u26a0\ufe0f unavailable: {llm.get('error')}")
    L.append("")
    L.append(f"[RADARBRIDGE] sec_total={len(filings)} sec_new={new} "
             f"pulse_rows={len(pulse.get('rows') or [])} "
             f"pulse_active={(pulse.get('counts') or {}).get('active', 0)} "
             f"llm_ok={int(bool(llm.get('ok')))} "
             f"llm_calls={llm.get('calls_today', 0)} "
             f"llm_pct={(llm.get('daily_pct') or 0) * 100:.2f} "
             f"news_cards={news.get('total', 0)}")
    text = "\n".join(L)
    atomic_write(OUT_TXT, text + "\n")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
