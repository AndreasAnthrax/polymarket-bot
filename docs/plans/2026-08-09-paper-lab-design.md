# Paper Lab Multi-Book Design

## Goal

Unfreeze paper experimentation without erasing the old arb-book evidence.

## Shape

The frozen `paper_sim.py` remains the historical arb memorial. A new `paper_lab.py`
runner owns fresh experiments. It reads existing desk outputs and maintains one
state file per paper book under `paper_books/`.

Books:

- `arb_live`: current optimizer opportunities from `trades.json`.
- `tail_risk_5_25`: liquid YES prices between 5c and 25c from PMXT rows.
- `macro_guarded`: liquid macro/geopolitical PMXT rows with world-intel context.
- `no_carry_watch`: high-YES markets tested from the NO side.
- `observer_divergence`: Strategy v2 WATCH/ENTER rows, separate from the core book.

## Outputs

- `paper_lab_summary.json`: structured app snapshot.
- `paper_lab_summary.txt`: scan-summary friendly text.
- `paper_lab_ledger.jsonl`: append-only run ledger.
- `paper_books/<book_id>_state.json`: isolated bankroll/open/closed state per book.

## UI

PolyDesk adds a `Paper Lab` lane under Paper Books. It shows a dense comparison
surface: bankroll, open/settled counts, realized P&L, drawdown, verdict, and
chart bars by book. The UI stays read-only.

## Safety

No wallet, no private key, no orders. All entries are paper records. Realized P&L
is only booked after Gamma reports a closed market.
