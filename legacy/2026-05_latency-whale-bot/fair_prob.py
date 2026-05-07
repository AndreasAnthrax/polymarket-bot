"""Fair probability that a Polymarket up-or-down market resolves YES.

Model
-----
Polymarket short-duration BTC/ETH markets resolve YES iff the Binance
1-candle close >= open for the candle that begins at the market's open
time. Given the spot price S right now, the candle's open price K, the
remaining time tau, and an annualised volatility sigma, we model log-spot
as Brownian motion and compute

    P(YES at expiry) = Phi( ln(S/K) / (sigma * sqrt(tau)) )

Drift is omitted — over windows of a few seconds to an hour it is
negligible compared to noise. Interest-rate / cost-of-carry terms are
absent for the same reason.

Sigma defaults
--------------
We default to BTC=0.70, ETH=0.80 annualised. These are deliberately on
the higher end — under-pricing volatility makes the model over-confident
near the close, which would manufacture phantom edges. Override via env
vars SIGMA_ANNUAL_BTC / SIGMA_ANNUAL_ETH if you want to backtest other
values.

This module is pure (no I/O), so it's easy to unit-test.
"""
from __future__ import annotations

import math
import os

SECONDS_PER_YEAR = 365.0 * 24.0 * 3600.0

# Per-asset annualised vol defaults. Erring high deliberately — under-pricing
# vol manufactures phantom edges near close. These are eyeball estimates;
# tune from realised vol of the underlying Binance feed once we have data.
DEFAULT_SIGMA = {
    "btcusdt": float(os.getenv("SIGMA_ANNUAL_BTC", "0.70")),
    "ethusdt": float(os.getenv("SIGMA_ANNUAL_ETH", "0.80")),
    "solusdt": float(os.getenv("SIGMA_ANNUAL_SOL", "0.85")),
    "bnbusdt": float(os.getenv("SIGMA_ANNUAL_BNB", "0.65")),
    "dogeusdt": float(os.getenv("SIGMA_ANNUAL_DOGE", "1.00")),
    "xrpusdt": float(os.getenv("SIGMA_ANNUAL_XRP", "0.75")),
    "hypeusdt": float(os.getenv("SIGMA_ANNUAL_HYPE", "1.20")),
}


def _phi(z: float) -> float:
    """Standard normal CDF using math.erf."""
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def fair_prob_yes(
    spot: float,
    candle_open: float,
    seconds_remaining: float,
    sigma_annual: float,
) -> float:
    """Return P(close >= open at expiry) under the Brownian model.

    Edge cases:
      * tau <= 0 -> deterministic: 1.0 if spot >= open else 0.0.
      * spot == open -> 0.5.
      * sigma <= 0 -> deterministic same as tau<=0 (treat as no noise).
    """
    if seconds_remaining <= 0 or sigma_annual <= 0:
        return 1.0 if spot >= candle_open else 0.0
    if spot == candle_open:
        return 0.5
    if candle_open <= 0 or spot <= 0:
        # nonsense input — fail closed at 0.5
        return 0.5

    tau = seconds_remaining / SECONDS_PER_YEAR
    z = math.log(spot / candle_open) / (sigma_annual * math.sqrt(tau))
    return _phi(z)


def fair_prob_for_asset(
    spot: float,
    candle_open: float,
    seconds_remaining: float,
    asset: str,
) -> float:
    """Convenience wrapper that picks the configured sigma for the asset."""
    sigma = DEFAULT_SIGMA.get(asset, 0.70)
    return fair_prob_yes(spot, candle_open, seconds_remaining, sigma)


# Quick self-check when run directly.
if __name__ == "__main__":
    cases = [
        # spot, open, secs, sigma, label, expected_range
        (100.0, 100.0, 30, 0.7, "flat with 30s left", (0.49, 0.51)),
        (100.10, 100.0, 30, 0.7, "+0.10% up with 30s left -> very high", (0.85, 1.0)),
        (99.90, 100.0, 30, 0.7, "-0.10% down with 30s left -> very low", (0.0, 0.15)),
        (100.0, 100.0, 0, 0.7, "tau=0 flat -> 1.0 (close==open is YES)", (1.0, 1.0)),
        (100.10, 100.0, 600, 0.7, "+0.10% with 10min left -> mild edge", (0.55, 0.75)),
    ]
    for spot, k, secs, sigma, label, (lo, hi) in cases:
        p = fair_prob_yes(spot, k, secs, sigma)
        ok = lo <= p <= hi
        print(f"  {'OK' if ok else 'FAIL'}: {label} -> {p:.4f} (expected in [{lo}, {hi}])")
