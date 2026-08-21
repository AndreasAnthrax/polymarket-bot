#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Weather edge for Polymarket daily temperature markets (the PolyWeather idea, one
#   grounded script). Discovers live "highest/lowest temperature in <city> be X°C [or higher/below]
#   on <date>" markets, pulls the Open-Meteo forecast (keyless) for that city+date, calibrates a
#   probability via a Gaussian around the forecast with a lead-time error sigma, and compares to the
#   market price. Logs each as forecast_source="weather" into brier_ledger.jsonl so brier_loop.py
#   `score` grades it with the SAME deflated gate as every other forecaster. Observe-only.
# @jarvis-warning: READ-ONLY. Reads gamma + Open-Meteo. Appends forecasts to brier_ledger.jsonl
#   (a prediction log, not a trade) and writes weather_brief.txt. No orders. The Gaussian sigma is a
#   rough model — these markets resolve DAILY, so brier_loop will prove/kill this edge fast.
# @jarvis-verify: python3 ~/code/polymarket-bot/weather_edge.py --limit 8 --dry-run
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import urllib.parse
import urllib.request
from pathlib import Path

import brier_loop as B   # reuse get(), GAMMA, parse_json_field, LEDGER

from market_data import ipv4_only

GEOCODE = "https://geocoding-api.open-meteo.com/v1/search"
FORECAST = "https://api.open-meteo.com/v1/forecast"
BRIEF = Path(B.LEDGER).parent / "weather_brief.txt"

QRE = re.compile(r"(highest|lowest) temperature in (.+?) be (-?\d+)\s*°?\s*c"
                 r"(\s*or higher|\s*or below)?\s*on\s+([A-Za-z]+ \d+)", re.I)
_MONTHS = {m.lower(): i for i, m in enumerate(
    ["", "January", "February", "March", "April", "May", "June", "July",
     "August", "September", "October", "November", "December"])}
_geo_cache: dict[str, tuple] = {}


def _get_json(url, params, timeout=15):
    u = url + "?" + urllib.parse.urlencode(params)
    # 2026-08-18: pinned to IPv4 — this host's IPv6 route to the upstream blackholes and
    # urllib has no happy-eyeballs fallback, so every call stalled ~60s and hung the
    # 14:15 digest (poly_digest.sh calls these with no timeout wrapper). See market_data.ipv4_only.
    with ipv4_only(), urllib.request.urlopen(
            urllib.request.Request(u, headers={"User-Agent": "polymarket-observer/1.0"}),
                                timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def geocode(city: str):
    key = city.strip().lower()
    if key in _geo_cache:
        return _geo_cache[key]
    try:
        d = _get_json(GEOCODE, {"name": city, "count": 1})
        res = (d.get("results") or [None])[0]
        out = (res["latitude"], res["longitude"]) if res else None
    except Exception:
        out = None
    _geo_cache[key] = out
    return out


def normal_cdf(x, mu, sigma):
    if sigma <= 0:
        return 1.0 if x >= mu else 0.0
    return 0.5 * (1 + math.erf((x - mu) / (sigma * math.sqrt(2))))


def model_prob(op, threshold, mu, sigma):
    """P(outcome YES) given forecast mean mu and sigma. op: higher|below|exact."""
    if op == "higher":          # high >= threshold
        return 1 - normal_cdf(threshold, mu, sigma)
    if op == "below":           # high <= threshold
        return normal_cdf(threshold, mu, sigma)
    # exact "be X°C" → resolves YES if rounded forecast == X → P(X-0.5 <= T < X+0.5)
    return max(0.0, normal_cdf(threshold + 0.5, mu, sigma) - normal_cdf(threshold - 0.5, mu, sigma))


def parse_question(q: str):
    m = QRE.search(q or "")
    if not m:
        return None
    metric = "max" if m.group(1).lower() == "highest" else "min"
    city = m.group(2).strip()
    threshold = int(m.group(3))
    op = (m.group(4) or "").strip().lower()
    op = "higher" if "higher" in op else "below" if "below" in op else "exact"
    return {"metric": metric, "city": city, "threshold": threshold, "op": op, "date_str": m.group(5)}


def forecast_temp(lat, lon, target_date, metric):
    var = "temperature_2m_max" if metric == "max" else "temperature_2m_min"
    try:
        d = _get_json(FORECAST, {"latitude": lat, "longitude": lon, "daily": var,
                                 "start_date": target_date, "end_date": target_date, "timezone": "auto"})
        vals = (d.get("daily") or {}).get(var) or []
        return float(vals[0]) if vals else None
    except Exception:
        return None


def existing_weather_slugs():
    out = set()
    try:
        for line in open(B.LEDGER, encoding="utf-8"):
            if not line.strip():
                continue
            r = json.loads(line)
            if r.get("forecast_source") == "weather" and r.get("slug"):
                out.add(r["slug"])
    except FileNotFoundError:
        pass
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Weather edge for Polymarket temperature markets")
    ap.add_argument("--limit", type=int, default=12)
    ap.add_argument("--min-div", type=float, default=0.12, help="flag |model-market| above this")
    ap.add_argument("--dry-run", action="store_true", help="compute + print, no ledger writes")
    a = ap.parse_args()

    # 2026-08-21: was a single call with limit=400, which gamma silently truncates to 100 —
    # this lane scans the pool for TEMPERATURE markets, which are rare, so a 4x smaller pool
    # meant proportionally fewer weather forecasts logged. See brier_loop.get_paged.
    ms = B.get_paged(B.GAMMA, {"active": "true", "closed": "false",
                               "order": "volume", "ascending": "false"}, want=400)
    today = dt.date.today()
    seen = existing_weather_slugs()
    rows, flagged, considered = [], [], 0

    for m in ms:
        q = m.get("question") or ""
        if "temperature" not in q.lower():
            continue
        p = parse_question(q)
        if not p or m.get("slug") in seen:
            continue
        geo = geocode(p["city"])
        if not geo:
            continue
        # target date: month/day from the question, year from end_date (handles year roll)
        try:
            mon, day = p["date_str"].split()
            year = int((m.get("endDate") or f"{today.year}")[:4])
            target = dt.date(year, _MONTHS[mon.lower()], int(day)).isoformat()
        except Exception:
            continue
        mu = forecast_temp(geo[0], geo[1], target, p["metric"])
        if mu is None:
            continue
        lead = max(0, (dt.date.fromisoformat(target) - today).days)
        sigma = 1.2 + 0.6 * lead            # forecast error grows with lead time
        mp = model_prob(p["op"], p["threshold"], mu, sigma)
        mp = min(max(mp, 0.01), 0.99)
        op = B.parse_json_field(m.get("outcomePrices")) or []
        try:
            crowd = float(op[0]) if op else None
        except Exception:
            crowd = None
        if crowd is None:
            continue
        considered += 1
        div = mp - crowd
        rec = {"captured_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "forecasted_at": dt.datetime.now(dt.timezone.utc).isoformat(),
               "slug": m.get("slug"), "question": q, "market_prob": round(crowd, 4),
               "forecast_prob": round(mp, 4), "forecast_source": "weather",
               "end_date": m.get("endDate"), "outcome": None,
               "_wx": {"city": p["city"], "metric": p["metric"], "threshold": p["threshold"],
                       "op": p["op"], "forecast_temp": round(mu, 1), "sigma": round(sigma, 1)}}
        rows.append(rec)
        if abs(div) >= a.min_div:
            flagged.append((div, crowd, mp, p, mu, q))
        if len(rows) >= a.limit:
            break

    # write forecasts (strip the _wx debug field from the ledger to keep brier_loop's schema clean)
    written = 0
    if rows and not a.dry_run:
        with open(B.LEDGER, "a", encoding="utf-8") as f:
            for r in rows:
                r2 = {k: v for k, v in r.items() if k != "_wx"}
                f.write(json.dumps(r2) + "\n")
                written += 1

    flagged.sort(key=lambda x: -abs(x[0]))
    out = [f"🌡️ **Weather edge — {today.isoformat()}**  ({considered} temp markets modeled)",
           "_Open-Meteo forecast vs market. Logged to brier_ledger (source=weather) — graded by "
           "brier_loop. Observe-only, not a trade._", ""]
    if not flagged:
        out.append(f"_QUIET: no model-vs-market gap ≥{int(a.min_div*100)}pt._")
    else:
        for div, crowd, mp, p, mu, q in flagged[:10]:
            out.append(f"**{q[:64]}**")
            out.append(f"   forecast {p['metric']} {mu:.1f}°C → model {mp*100:.0f}% vs market "
                       f"{crowd*100:.0f}%  (Δ{div*100:+.0f}pt)")
    BRIEF.write_text("\n".join(out) + "\n")
    print("\n".join(out))
    print(f"\n{'[dry-run] ' if a.dry_run else ''}modeled {considered}, logged {written} → {B.LEDGER}",
          file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
