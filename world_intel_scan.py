#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: World-intel sensor for the Polymarket decision layer. Inspired by world-intel-mcp,
#   but implemented locally with keyless public reads so the bot gets macro/commodity risk context
#   without adding a live MCP dependency yet.
# @jarvis-warning: READ-ONLY. Fetches public market charts only. Writes world_intel_brief.txt/json/jsonl.
#   No orders, no wallet, no private keys.
# @jarvis-verify: python3 ~/code/polymarket-bot/world_intel_scan.py && cat ~/code/polymarket-bot/world_intel_brief.txt
from __future__ import annotations

import datetime as dt
import json
import math
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from market_data import ipv4_only

BOT = Path.home() / "code" / "polymarket-bot"
OUT = BOT / "world_intel_brief.txt"
OUT_JSON = BOT / "world_intel_snapshot.json"
LEDGER = BOT / "world_intel_ledger.jsonl"

UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json"}
YCHART = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"

WATCHES = [
    ("spx", "^GSPC", "S&P 500"),
    ("nasdaq", "^IXIC", "Nasdaq"),
    ("vix", "^VIX", "VIX"),
    ("dxy", "DX-Y.NYB", "DXY dollar index"),
    ("tnx", "^TNX", "US 10Y yield"),
    ("gold", "GC=F", "Gold futures"),
    ("silver", "SI=F", "Silver futures"),
    ("wti", "CL=F", "WTI crude"),
    ("natgas", "NG=F", "Natural gas"),
    ("btc", "BTC-USD", "Bitcoin"),
]


def get_json(url: str, timeout: int = 12) -> Any:
    # 2026-08-18: this hung the 14:15 digest. Yahoo publishes AAAA records for
    # query1.finance.yahoo.com but this host's IPv6 route to them blackholes, and urllib
    # has no happy-eyeballs fallback — each of the 10 quotes stalled ~60s while curl to
    # the same URL returned in 0.3s. poly_digest.sh:21 calls this with no timeout wrapper,
    # so the whole digest blocked behind it. ipv4_only() pins resolution to A records.
    req = urllib.request.Request(url, headers=UA)
    with ipv4_only(), urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def pct(now: float | None, prev: float | None) -> float | None:
    if now is None or prev in (None, 0) or not math.isfinite(now) or not math.isfinite(prev):
        return None
    return (now - prev) / prev * 100.0


def fmt_pct(v: float | None) -> str:
    return "n/a" if v is None else f"{v:+.2f}%"


def fmt_price(v: float | None) -> str:
    if v is None:
        return "n/a"
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    return f"{v:.2f}"


def fetch_quote(key: str, symbol: str, label: str) -> dict[str, Any]:
    enc = urllib.parse.quote(symbol, safe="")
    url = YCHART.format(symbol=enc) + "?range=5d&interval=1d"
    row = {"key": key, "symbol": symbol, "label": label, "ok": False}
    try:
        data = get_json(url)
        res = (data.get("chart", {}).get("result") or [None])[0]
        if not res:
            row["error"] = data.get("chart", {}).get("error") or "no chart result"
            return row
        closes = [x for x in (res.get("indicators", {}).get("quote", [{}])[0].get("close") or []) if x is not None]
        if not closes:
            row["error"] = "no closes"
            return row
        now = float(res.get("meta", {}).get("regularMarketPrice") or closes[-1])
        prev = float(closes[-2]) if len(closes) >= 2 else None
        row.update({"ok": True, "price": now, "prev_close": prev, "change_pct": pct(now, prev)})
    except Exception as e:
        row["error"] = str(e)
    return row


def risk_tags(quotes: dict[str, dict[str, Any]]) -> list[str]:
    tags: list[str] = []
    spx = quotes.get("spx", {}).get("change_pct")
    ndq = quotes.get("nasdaq", {}).get("change_pct")
    vix = quotes.get("vix", {}).get("price")
    dxy = quotes.get("dxy", {}).get("change_pct")
    gold = quotes.get("gold", {}).get("change_pct")
    wti = quotes.get("wti", {}).get("change_pct")
    tnx = quotes.get("tnx", {}).get("price")
    btc = quotes.get("btc", {}).get("change_pct")

    if vix is not None and vix >= 25:
        tags.append(f"risk-off: VIX elevated at {vix:.1f}")
    if spx is not None and spx <= -1.25:
        tags.append(f"equity stress: S&P {spx:.2f}%")
    if ndq is not None and ndq <= -1.75:
        tags.append(f"growth stress: Nasdaq {ndq:.2f}%")
    if dxy is not None and abs(dxy) >= 0.60:
        tags.append(f"dollar move: DXY {dxy:+.2f}%")
    if gold is not None and gold >= 1.25:
        tags.append(f"safe-haven bid: gold {gold:+.2f}%")
    if wti is not None and abs(wti) >= 2.0:
        tags.append(f"energy shock watch: WTI {wti:+.2f}%")
    if tnx is not None and tnx >= 5.0:
        tags.append(f"rates pressure: 10Y near {tnx:.2f}%")
    if btc is not None and abs(btc) >= 4.0:
        tags.append(f"crypto volatility: BTC {btc:+.2f}%")
    return tags


def main() -> int:
    today = dt.date.today().isoformat()
    rows = [fetch_quote(*w) for w in WATCHES]
    quotes = {r["key"]: r for r in rows}
    tags = risk_tags(quotes)
    payload = {
        "date": today,
        "generated_at": dt.datetime.now(dt.timezone.utc).replace(microsecond=0).isoformat(),
        "mode": "world_intel_read_only",
        "source_note": "Keyless Yahoo chart reads; local world-intel-mcp-inspired sensor.",
        "quotes": rows,
        "risk_tags": tags,
    }
    OUT_JSON.write_text(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    with LEDGER.open("a") as f:
        f.write(json.dumps(payload, sort_keys=True) + "\n")

    ok_rows = [r for r in rows if r.get("ok")]
    bad = [r for r in rows if not r.get("ok")]
    lines = [
        f"WORLD INTEL SCAN - {today}",
        "READ ONLY - macro/commodity context for Polymarket decision vetoes, not signals.",
        "",
        "Market context:",
    ]
    for key in ("spx", "nasdaq", "vix", "dxy", "tnx", "gold", "wti", "natgas", "btc"):
        r = quotes.get(key) or {}
        if r.get("ok"):
            lines.append(f"  - {r['label']}: {fmt_price(r.get('price'))} ({fmt_pct(r.get('change_pct'))})")
    lines += ["", "Risk tags:"]
    if tags:
        for t in tags:
            lines.append(f"  ! {t}")
    else:
        lines.append("  - calm: no broad macro/commodity stress tag tripped")
    if bad:
        lines += ["", "Fetch gaps:"]
        for r in bad[:4]:
            lines.append(f"  - {r['label']}: {r.get('error', 'unavailable')}")
    lines.append("")
    lines.append(f"[WORLD_INTEL] priced={len(ok_rows)} tags={len(tags)} gaps={len(bad)}")
    OUT.write_text("\n".join(lines) + "\n")
    print(OUT.read_text())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
