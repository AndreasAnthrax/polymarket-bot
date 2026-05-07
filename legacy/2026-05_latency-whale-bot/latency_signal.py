"""Latency-arb signal loop (read-only, no trading) — RTDS edition.

Pipeline
--------
1. Discover active short-duration up/down markets via Gamma API.
2. Subscribe to Polymarket's RTDS for both Chainlink and Binance prices —
   Chainlink is the actual oracle Polymarket resolves on, Binance is the
   secondary/diagnostic source.
3. For each tracked market with secs_left < MAX_SECS:
     - Resolve a reference price (the candle_open). Best-case: pulled
       from RTDS's initial-dump history at exactly open_ts. Fallback:
       captured on first observation if we caught the market early.
     - Compute fair_prob via Φ(ln(S/K) / (σ√τ))
     - Fetch Polymarket YES midpoint over CLOB HTTP (debounced)
     - If |fair − mid| (in pp) ≥ THRESHOLD_PP, log a signal
4. Every signal is appended to signals.csv + signals.db.

The bot does NOT place orders. v2 is for measuring whether
divergences print frequently enough that the round-trip-from-detection-
to-fill latency would actually pay off.

Why Chainlink not Binance: Polymarket migrated short-duration crypto
markets to Chainlink Data Streams in 2025. Binance is no longer the
resolution oracle, only an upstream input Chainlink may aggregate.
"""
from __future__ import annotations

import asyncio
import os
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional

import httpx
from dotenv import load_dotenv
from rich.console import Console

from bootstrap import bootstrap_history
from discover_markets import discover, TrackedMarket
from fair_prob import fair_prob_for_asset
from polymarket_rtds import RTDSClient
from signal_log import Signal, write as write_signal
from slug_parser import interval_seconds

load_dotenv()

CLOB = os.getenv("POLYMARKET_CLOB", "https://clob.polymarket.com")
THRESHOLD_PP = float(os.getenv("THRESHOLD_PCT", "8"))
MAX_SECS = int(os.getenv("MAX_SECONDS_REMAINING", "30"))
MIDPOINT_REFRESH_S = float(os.getenv("MIDPOINT_REFRESH_S", "1.0"))
TICK_S = float(os.getenv("TICK_S", "0.5"))
REDISCOVER_S = float(os.getenv("REDISCOVER_S", "30"))
# Minimum gap between same-market signals (avoids 60 redundant rows per
# market over a 30s eval window when ticking every 0.5s). Set to 0 to
# disable debouncing and log every tick.
SIGNAL_DEBOUNCE_S = float(os.getenv("SIGNAL_DEBOUNCE_S", "5.0"))

# Reference-price quality thresholds.
# RTDS delivers Chainlink at ~1 Hz with timestamps on whole seconds and the
# market open_ts is on a 5/15/60-minute boundary, so the typical historical
# lookup is an exact-second hit. 5s tolerance is generous.
REFERENCE_DUMP_GAP_S = 5
# Capture-on-first-sight: only valid CLOSE to open. A capture taken 200s
# into a 5m window is nearly the current spot price, so reference_price
# ≈ current_price ≈ pct_change=0 ≈ fair_prob=50% — meaningless against
# any market whose orderbook has already priced in resolution. Keep this
# tight so we don't flood signals.csv with measurement-artifact rows.
REFERENCE_CAPTURE_TOLERANCE_S = 60

console = Console()


# ---------------------------------------------------------------------------
# Polymarket midpoint fetch w/ per-market debounce
# ---------------------------------------------------------------------------


@dataclass
class _MidCache:
    value: float
    fetched_ms: float


class MidpointFetcher:
    """Throttled async fetcher for /midpoint?token_id=..."""

    def __init__(self, client: httpx.AsyncClient, refresh_s: float = MIDPOINT_REFRESH_S):
        self.client = client
        self.refresh_s = refresh_s
        self._cache: dict[str, _MidCache] = {}

    async def get(self, token_id: str) -> Optional[float]:
        now_ms = time.time() * 1000.0
        cached = self._cache.get(token_id)
        if cached and (now_ms - cached.fetched_ms) < self.refresh_s * 1000.0:
            return cached.value
        try:
            r = await self.client.get(
                f"{CLOB}/midpoint", params={"token_id": token_id}, timeout=3.0
            )
            r.raise_for_status()
            data = r.json()
            mid = data.get("mid", data.get("midpoint"))
            if mid is None:
                return None
            value = float(mid)
        except (httpx.HTTPError, ValueError):
            return None
        self._cache[token_id] = _MidCache(value=value, fetched_ms=now_ms)
        return value


# ---------------------------------------------------------------------------
# Reference price cache: per-market candle_open
# ---------------------------------------------------------------------------


@dataclass
class _Reference:
    value: float
    quality: str  # "dump" | "bootstrap" | "capture" | "fallback"


class SignalDebouncer:
    """Per-market debounce + first-observation tracker.

    Two roles:
      - Suppress redundant per-tick fires on the same market (the loop ticks
        at 0.5s; without this a 30s eval window produces ~60 rows for the
        same market — drowns analysis).
      - Mark the first fire for each (slug, side) combo with first_in_window=1.
        Sign flips count as new firsts (BUY YES → BUY NO is a new opportunity).
    """

    def __init__(self, debounce_s: float):
        self.debounce_s = debounce_s
        # slug → {"last_fire": ts, "sides": set[str]}
        self._state: dict[str, dict] = {}

    def should_fire(self, slug: str, side: str, now: float) -> tuple[bool, int]:
        """Returns (allowed, first_in_window). allowed=False means debounced."""
        st = self._state.get(slug)
        if st is None:
            self._state[slug] = {"last_fire": now, "sides": {side}}
            return True, 1
        if self.debounce_s > 0 and (now - st["last_fire"]) < self.debounce_s:
            return False, 0
        first = 0 if side in st["sides"] else 1
        st["sides"].add(side)
        st["last_fire"] = now
        return True, first

    def cleanup(self, active_slugs: set) -> None:
        """Drop state for markets no longer tracked."""
        if not self._state:
            return
        stale = [s for s in self._state if s not in active_slugs]
        for s in stale:
            del self._state[s]


class ReferenceCache:
    """Captures the candle_open price for each market exactly once.

    Resolution order, best to worst:
      1. RTDS history near market.open_ts. Quality is 'bootstrap' if the
         matched Price was REST-injected by bootstrap.py, 'dump' if it
         came from RTDS itself (initial dump or live tick), 'live'
         normalised to 'dump' for backwards-compat.
      2. Latest live price IF we caught the market within ~60s of open
         (quality='capture'). Capture is filtered out of the signal log
         because reference_price ≈ current_price by construction —
         retained only for diagnostics.
      3. Skip — too late to establish a trustworthy reference. The
         tracked market gets a 'fallback' marker on the first attempt
         and is then ignored to avoid logging false signals.
    """

    def __init__(self, rtds: RTDSClient, source: str = "chainlink"):
        self.rtds = rtds
        self.source = source
        self._refs: dict[str, _Reference] = {}
        self._gave_up: set[str] = set()

    def get_or_capture(self, market: TrackedMarket) -> Optional[_Reference]:
        if market.slug in self._gave_up:
            return None
        if market.slug in self._refs:
            return self._refs[market.slug]
        if not market.rtds_symbol:
            self._gave_up.add(market.slug)
            return None

        # 1. Try the historical buffer for a near-exact match at open_ts.
        # Buffer is fed by:
        #   - bootstrap.py at startup (provenance='bootstrap', quality='bootstrap')
        #   - on-subscribe initial dump if filter mode were working (provenance='dump')
        #   - continuous WS ticks (provenance='live', treated as 'dump' quality
        #     since they ARE Chainlink prices at the right timestamp)
        if market.open_ts is not None:
            p = self.rtds.historical_at(
                self.source, market.rtds_symbol, market.open_ts, max_gap_s=REFERENCE_DUMP_GAP_S
            )
            if p is not None:
                quality = "bootstrap" if p.provenance == "bootstrap" else "dump"
                ref = _Reference(value=p.value, quality=quality)
                self._refs[market.slug] = ref
                return ref

        # 2. Capture-on-first-sight, only if we're within 60s of open.
        # Beyond that the captured price has already drifted from
        # candle_open and is useless as a reference.
        latest = self.rtds.latest(self.source, market.rtds_symbol)
        if latest is None:
            return None  # try again next tick — RTDS hasn't reported yet
        if market.open_ts is not None:
            time_since_open = time.time() - market.open_ts
            if time_since_open > REFERENCE_CAPTURE_TOLERANCE_S:
                self._gave_up.add(market.slug)
                return None
        ref = _Reference(value=latest.value, quality="capture")
        self._refs[market.slug] = ref
        return ref


# ---------------------------------------------------------------------------
# Per-tick evaluation
# ---------------------------------------------------------------------------


async def _evaluate(
    market: TrackedMarket,
    rtds: RTDSClient,
    refs: ReferenceCache,
    fetcher: MidpointFetcher,
    debouncer: SignalDebouncer,
) -> None:
    if not market.is_rtds_trackable:
        return  # asset has no Chainlink RTDS feed — currently never fires for any of the 7 live assets
    secs_left = market.secs_left
    if secs_left <= 0 or secs_left > MAX_SECS:
        return

    chainlink_now = rtds.latest("chainlink", market.rtds_symbol)
    if chainlink_now is None:
        return

    ref = refs.get_or_capture(market)
    if ref is None:
        return

    spot = chainlink_now.value
    fair = fair_prob_for_asset(
        spot=spot,
        candle_open=ref.value,
        seconds_remaining=secs_left,
        asset=market.asset,
    )

    mid = await fetcher.get(market.yes_token_id)
    if mid is None:
        return

    fair_pp = fair * 100.0
    mid_pp = mid * 100.0
    edge_pp = fair_pp - mid_pp
    if abs(edge_pp) < THRESHOLD_PP:
        return
    # Capture-quality refs are taken at a moment when the bot first observed
    # the market, NOT at candle_open. So reference_price ≈ current_price ≈
    # pct_change=0 ≈ fair=50% — the "edge" is purely a measurement artifact
    # from the gap between fair=50 and a market that's already priced its
    # resolution. Skip these to keep signals.csv meaningful.
    # 'dump' = matched from RTDS history at open_ts (real Chainlink price).
    # 'bootstrap' = REST-injected from Binance at open_ts (Chainlink proxy,
    #               within ~0.5% of true Chainlink on short windows).
    if ref.quality not in ("dump", "bootstrap"):
        return

    side = "BUY YES" if edge_pp > 0 else "BUY NO"
    allowed, first_in_window = debouncer.should_fire(market.slug, side, time.time())
    if not allowed:
        return  # silently debounced; same market+side fired within SIGNAL_DEBOUNCE_S
    pct_change = ((spot - ref.value) / ref.value * 100.0) if ref.value else 0.0
    sig = Signal(
        ts_iso=datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z"),
        ts_unix=time.time(),
        slug=market.slug,
        asset=market.asset,
        interval=market.interval,
        open_ts=market.open_ts,
        polymarket_yes_mid=mid,
        reference_price=ref.value,
        current_price=spot,
        pct_change=pct_change,
        secs_left=secs_left,
        fair_prob_yes=fair,
        edge_pp=edge_pp,
        side=side,
        feed_msg_age_ms=rtds.last_msg_age_ms,
        reference_quality=ref.quality,
        first_in_window=first_in_window,
    )
    write_signal(sig)
    if first_in_window:
        console.print(
            f"[bold green]SIGNAL[/bold green] {market.slug}  "
            f"left={int(secs_left)}s  "
            f"chainlink={pct_change:+.3f}%  "
            f"mid={mid_pp:.1f}  fair={fair_pp:.1f}  "
            f"edge={edge_pp:+.1f}pp  -> {side}  ({ref.quality})"
        )


# ---------------------------------------------------------------------------
# Rediscovery
# ---------------------------------------------------------------------------


async def _rediscover_loop(state: dict) -> None:
    """Refresh the tracked set + bootstrap any newly-seen markets."""
    rtds: RTDSClient = state["rtds"]
    seen: set = state["bootstrapped_slugs"]
    while not state["stop"].is_set():
        try:
            new = discover()
        except Exception as e:  # noqa: BLE001
            console.print(f"[yellow]rediscover failed:[/yellow] {e}")
            await asyncio.sleep(REDISCOVER_S)
            continue
        # Merge: keep existing references (in ReferenceCache) but refresh tracked set.
        state["markets"] = new
        # Bootstrap any markets we haven't bootstrapped yet.
        unseen = [m for m in new if m.slug not in seen]
        if unseen:
            try:
                summary = await bootstrap_history(rtds, unseen)
                for m in unseen:
                    seen.add(m.slug)
                if summary["succeeded"]:
                    console.print(
                        f"[cyan]rediscover bootstrap[/cyan]: "
                        f"{summary['succeeded']}/{summary['requested']} new markets seeded"
                    )
            except Exception as e:  # noqa: BLE001
                console.print(f"[yellow]rediscover bootstrap failed:[/yellow] {e}")
        await asyncio.sleep(REDISCOVER_S)


# ---------------------------------------------------------------------------
# Main loop
# ---------------------------------------------------------------------------


async def signal_loop():
    console.print(
        f"[cyan]starting[/cyan]  threshold={THRESHOLD_PP}pp  "
        f"window<={MAX_SECS}s  midpoint_refresh={MIDPOINT_REFRESH_S}s  "
        f"reference: dump (≤{REFERENCE_DUMP_GAP_S}s) or capture (within market interval)"
    )
    markets = discover()
    if not markets:
        console.print(
            "[yellow]No tracked markets at startup.[/yellow] "
            "Will keep looking — run discover_markets.py separately to inspect."
        )
    else:
        n_rtds = sum(1 for m in markets if m.is_rtds_trackable)
        n_off = len(markets) - n_rtds
        console.print(
            f"  {len(markets)} tracked, {n_rtds} RTDS-trackable"
            + (f", [yellow]{n_off} off-feed[/yellow]" if n_off else "")
        )
        for m in markets[:10]:
            tag = "" if m.is_rtds_trackable else " [red](no RTDS)[/red]"
            console.print(
                f"  [bold]{m.slug}[/bold] "
                f"({m.asset} {m.interval}, {int(m.secs_left)}s left){tag}"
            )

    # Build the RTDS client but DON'T start it yet — we want bootstrap-injected
    # history to land before any live ticks, so historical_at() lookups have
    # candle_open prices ready for every market on the very first tick.
    rtds = RTDSClient()

    # REST bootstrap — fetch each tracked market's candle_open from Binance
    # and inject it into the RTDS history buffer with provenance='bootstrap'.
    # Binance and Chainlink track within ~0.5% on short windows, so this
    # is good enough as a reference-price proxy. Refs derived from these
    # will get tagged quality='bootstrap' in signals.csv for later analysis.
    bootstrapped_slugs: set = set()
    if markets:
        try:
            summary = await bootstrap_history(rtds, markets)
            for m in markets:
                bootstrapped_slugs.add(m.slug)
            console.print(
                f"[cyan]bootstrap[/cyan]: {summary['succeeded']}/{summary['requested']} "
                f"refs seeded "
                f"(skipped: {summary['skipped_hype']} hype + {summary['skipped_other']} other; "
                f"{summary['errors']} errors)"
            )
        except Exception as e:  # noqa: BLE001
            console.print(f"[yellow]bootstrap failed at startup:[/yellow] {e}")

    await rtds.start()
    refs = ReferenceCache(rtds, source="chainlink")
    debouncer = SignalDebouncer(debounce_s=SIGNAL_DEBOUNCE_S)

    state: dict = {
        "markets": markets,
        "stop": asyncio.Event(),
        "rtds": rtds,
        "bootstrapped_slugs": bootstrapped_slugs,
    }
    rediscover_task = asyncio.create_task(_rediscover_loop(state), name="rediscover")

    async with httpx.AsyncClient() as http:
        fetcher = MidpointFetcher(http)
        try:
            while True:
                tick_start = time.time()
                current = state["markets"]
                state["markets"] = [m for m in current if m.secs_left > 0]
                if state["markets"]:
                    debouncer.cleanup({m.slug for m in state["markets"]})
                    await asyncio.gather(
                        *(_evaluate(m, rtds, refs, fetcher, debouncer) for m in state["markets"]),
                        return_exceptions=True,
                    )
                elapsed = time.time() - tick_start
                if elapsed < TICK_S:
                    await asyncio.sleep(TICK_S - elapsed)
        except asyncio.CancelledError:
            pass
        finally:
            state["stop"].set()
            rediscover_task.cancel()
            await rtds.stop()


if __name__ == "__main__":
    try:
        asyncio.run(signal_loop())
    except KeyboardInterrupt:
        console.print("\n[cyan]stopped[/cyan]")
