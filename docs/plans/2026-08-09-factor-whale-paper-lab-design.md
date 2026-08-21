# Factor + Whale Paper Lab Design

Goal: make Paper Lab less noisy by compressing all paper books into a small force map, while quarantining high-frequency crypto traders as watch evidence only.

Design:
- Add five summary-level forces to `paper_lab_summary.json`: macro/rates, liquidity/arb, crowd/whale, volatility/tail risk, and risk veto/staleness.
- Add a `crypto_micro_whale` paper-only book sourced from a local watchlist entry for `0xAAAAA`. It opens only watch evidence, not a trade recommendation.
- Keep Decision Layer separate. The new lane may inform Paper Lab research, but it does not promote live Polymarket signals.
- Show the force map and whale-watch details in PolyDesk under Paper Lab, above the per-book cards.

Testing:
- Python compile and runner execution must pass.
- Swift fixture decode must prove the new JSON fields are optional-compatible and renderable.
- Full `swift test` and release app rebuild/install must pass before closeout.
