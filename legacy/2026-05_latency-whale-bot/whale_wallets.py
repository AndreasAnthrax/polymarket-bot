"""Seed list of wallets to mirror.

Curation principles:
  - Public, on-chain identity (any anon wallet posting trades on Polygon).
  - Sustained PnL over a meaningful window (not a single lucky trade).
  - Strategy interpretable enough that we have a hypothesis about what
    they're trading on. "Whale that wins on crypto markets" is fine.
    "Whale that wins on randomly-selected politics markets" is not —
    can't generalise without knowing why.

Add wallets sparingly. Each one we mirror multiplies the slippage we
inflict on ourselves if the wallet's trades cluster temporally.

Schema is intentionally minimal — extend as needed.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Wallet:
    handle: str        # human-readable handle from polymarket.com profile
    address: str       # 0x... (lowercase, 42 chars including prefix)
    notes: str         # what they appear to do, why we care
    added_iso: str     # date we added them, ISO format


# Hand-curated. Verified address by querying polymarket.com/profile/{address}
# and confirming the handle on the rendered page (May 2026).
WHALE_SEED: list[Wallet] = [
    Wallet(
        handle="coinman2",
        address="0x55be7aa03ecfbe37aa5460db791205f7ac9ddca3",
        notes=(
            "Joined Nov 2024. ~3,167 predictions tracked. Biggest single win $113.8K. "
            "Active on short-duration crypto up/down markets — the article that "
            "prompted this build claimed coinman2 hit ~$1M PnL via Binance latency arb, "
            "though the article got the resolution-source mechanic wrong (Chainlink, "
            "not Binance). The wallet's PnL is real per public on-chain data; the "
            "stated mechanism may not be."
        ),
        added_iso="2026-05-07",
    ),
]


def by_handle(handle: str) -> Wallet | None:
    for w in WHALE_SEED:
        if w.handle == handle:
            return w
    return None


def by_address(address: str) -> Wallet | None:
    addr = address.lower()
    for w in WHALE_SEED:
        if w.address == addr:
            return w
    return None


if __name__ == "__main__":
    for w in WHALE_SEED:
        print(f"  {w.handle:>12}  {w.address}  added={w.added_iso}")
        print(f"               {w.notes}")
