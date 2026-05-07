"""Unit tests for fair_prob and slug_parser.

Run: python -m unittest test_fair_prob
"""
from __future__ import annotations

import unittest

from fair_prob import fair_prob_yes
from slug_parser import parse, interval_seconds


class TestFairProb(unittest.TestCase):
    def test_flat_is_half(self):
        self.assertAlmostEqual(fair_prob_yes(100.0, 100.0, 30, 0.7), 0.5, places=6)

    def test_zero_tau_collapses_to_indicator(self):
        # tau=0 means the candle has already closed — deterministic.
        self.assertEqual(fair_prob_yes(101.0, 100.0, 0, 0.7), 1.0)
        self.assertEqual(fair_prob_yes(99.0, 100.0, 0, 0.7), 0.0)
        # spot==open at tau=0 resolves YES per Polymarket rules (close >= open).
        self.assertEqual(fair_prob_yes(100.0, 100.0, 0, 0.7), 1.0)

    def test_up_move_increases_prob(self):
        p_flat = fair_prob_yes(100.0, 100.0, 30, 0.7)
        p_up = fair_prob_yes(100.05, 100.0, 30, 0.7)
        p_more_up = fair_prob_yes(100.20, 100.0, 30, 0.7)
        self.assertGreater(p_up, p_flat)
        self.assertGreater(p_more_up, p_up)
        self.assertGreater(p_more_up, 0.95)  # +0.20% over 30s ~ several sigma

    def test_down_move_decreases_prob(self):
        p_down = fair_prob_yes(99.95, 100.0, 30, 0.7)
        p_more_down = fair_prob_yes(99.80, 100.0, 30, 0.7)
        self.assertLess(p_down, 0.5)
        self.assertLess(p_more_down, p_down)
        self.assertLess(p_more_down, 0.05)

    def test_longer_tau_softens_edge(self):
        # Same +0.10% move: should be more confident with 30s left than with 1h left.
        p_30s = fair_prob_yes(100.10, 100.0, 30, 0.7)
        p_1h = fair_prob_yes(100.10, 100.0, 3600, 0.7)
        self.assertGreater(p_30s, p_1h)
        self.assertGreater(p_30s, 0.85)
        self.assertLess(p_1h, 0.65)

    def test_nonsense_inputs_dont_explode(self):
        # Negative or zero prices fail closed at 0.5.
        self.assertEqual(fair_prob_yes(0, 100, 30, 0.7), 0.5)
        self.assertEqual(fair_prob_yes(100, 0, 30, 0.7), 0.5)
        # Negative sigma -> deterministic.
        self.assertEqual(fair_prob_yes(101, 100, 30, -1), 1.0)


class TestSlugParser(unittest.TestCase):
    def test_btc_5m(self):
        info = parse("btc-updown-5m-1777885200")
        self.assertIsNotNone(info)
        self.assertEqual(info.asset, "btcusdt")
        self.assertEqual(info.interval, "5m")
        self.assertEqual(info.open_ts, 1777885200)

    def test_eth_15m(self):
        info = parse("eth-updown-15m-1768188600")
        self.assertIsNotNone(info)
        self.assertEqual(info.asset, "ethusdt")
        self.assertEqual(info.interval, "15m")

    def test_btc_1h(self):
        info = parse("btc-updown-1h-1773561600")
        self.assertIsNotNone(info)
        self.assertEqual(info.interval, "1h")

    def test_legacy_hourly(self):
        # Old format: bitcoin-up-or-down-april-27-2026-8pm-et
        info = parse("bitcoin-up-or-down-april-27-2026-8pm-et")
        self.assertIsNotNone(info)
        self.assertEqual(info.asset, "btcusdt")
        self.assertEqual(info.interval, "1h")
        self.assertIsNone(info.open_ts)

    def test_legacy_daily_is_skipped(self):
        # Daily candles aren't a latency-arb target.
        self.assertIsNone(parse("bitcoin-up-or-down-on-may-4-2026"))

    def test_modern_extended_assets(self):
        """The live universe is not just BTC/ETH — it includes SOL/BNB/DOGE/XRP/HYPE."""
        for asset_slug, expected_binance in [
            ("sol", "solusdt"),
            ("bnb", "bnbusdt"),
            ("doge", "dogeusdt"),
            ("xrp", "xrpusdt"),
            ("hype", "hypeusdt"),
        ]:
            with self.subTest(asset=asset_slug):
                info = parse(f"{asset_slug}-updown-5m-1778000000")
                self.assertIsNotNone(info, f"failed to parse {asset_slug}")
                self.assertEqual(info.asset, expected_binance)
                self.assertEqual(info.interval, "5m")

    def test_unrelated_slug(self):
        self.assertIsNone(parse("trump-vs-biden-2024"))
        self.assertIsNone(parse(""))
        self.assertIsNone(parse("btc-something-else-1234"))

    def test_interval_seconds(self):
        self.assertEqual(interval_seconds("5m"), 300)
        self.assertEqual(interval_seconds("15m"), 900)
        self.assertEqual(interval_seconds("1h"), 3600)


if __name__ == "__main__":
    unittest.main()
