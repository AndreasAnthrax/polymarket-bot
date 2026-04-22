#!/usr/bin/env python3
"""
Polymarket Auto Constraint Builder — no API key, no manual input
=================================================================
Finds mutually exclusive market pairs automatically using:
  1. High semantic similarity (>= 0.88) — they're about the same topic
  2. Pattern detection — sentencing buckets, championship winners, etc.
  3. Any two markets in the same cluster = YES/YES is impossible

Usage:
  /opt/homebrew/bin/python3.11 ~/Documents/polymarket-bot/build_constraints.py

Output: ~/Documents/polymarket-bot/constraints.json
"""

import json
import os
import sqlite3
from db_utils import safe_connect
from itertools import combinations
from pathlib import Path

DB_PATH          = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser() / "ws_snapshots.db"
CONSTRAINTS_PATH = Path.home() / "Documents" / "polymarket-bot" / "constraints.json"
SIM_THRESHOLD    = 0.88   # only very tight pairs — almost certainly the same topic


# ── Mutual exclusivity patterns ───────────────────────────────────────────────
# If both questions match any of these patterns, YES/YES is impossible.
MUTEX_PATTERNS = [
    # Sentencing ranges: "sentenced to between X and Y"
    lambda a, b: "sentenced to" in a.lower() and "sentenced to" in b.lower(),
    # Championship winners: "win the [X] Cup/Championship/title"
    lambda a, b: any(w in a.lower() for w in ["stanley cup", "win the championship", "win the title", "nba championship", "super bowl"])
                 and any(w in b.lower() for w in ["stanley cup", "win the championship", "win the title", "nba championship", "super bowl"]),
    # Election winners for same office: "win [state]" / "win the [election]"
    lambda a, b: "win the" in a.lower() and "win the" in b.lower(),
    # "more than X" vs "less than X" or "between X and Y" numeric buckets
    lambda a, b: any(w in a.lower() for w in ["more than", "less than", "between", "under", "over", "above", "below"])
                 and any(w in b.lower() for w in ["more than", "less than", "between", "under", "over", "above", "below"]),
]


def load_questions(db_path: Path):
    conn = safe_connect(db_path)
    rows = conn.execute(
        "SELECT DISTINCT market_id, question FROM ws_snapshots WHERE question != ''"
    ).fetchall()
    conn.close()
    return rows


def is_mutex(q_a: str, q_b: str) -> bool:
    return any(fn(q_a, q_b) for fn in MUTEX_PATTERNS)


def build_constraints(questions):
    from sentence_transformers import SentenceTransformer
    from sklearn.metrics.pairwise import cosine_similarity

    print(f"Embedding {len(questions)} market questions...")
    model      = SentenceTransformer("all-MiniLM-L6-v2")
    texts      = [q for _, q in questions]
    embeddings = model.encode(texts, show_progress_bar=True)
    sim_matrix = cosine_similarity(embeddings)

    ids         = [mid for mid, _ in questions]
    constraints = []
    checked     = 0
    skipped     = 0

    for i, j in combinations(range(len(questions)), 2):
        sim = float(sim_matrix[i][j])
        if sim < SIM_THRESHOLD:
            continue

        q_a, q_b = texts[i], texts[j]
        checked += 1

        if is_mutex(q_a, q_b):
            constraints.append({
                "market_id_a": ids[i],
                "market_id_b": ids[j],
                "question_a":  q_a,
                "question_b":  q_b,
                "similarity":  round(sim, 4),
                "impossible":  [["YES", "YES"]],
                "reasons":     [f"Mutually exclusive outcomes — only one can be true (sim={sim:.2f})"],
            })
            print(f"  ✅ MUTEX  [{sim:.2f}]  {q_a[:45]}  |  {q_b[:45]}")
        else:
            skipped += 1
            print(f"  ⏭  SKIP   [{sim:.2f}]  {q_a[:45]}  |  {q_b[:45]}")

    print(f"\nChecked {checked} high-similarity pairs")
    print(f"  Constraints found : {len(constraints)}")
    print(f"  Skipped (unclear) : {skipped}")
    return constraints


def main():
    print("Polymarket Auto Constraint Builder")
    print("=" * 50)

    if not DB_PATH.exists():
        print(f"No DB at {DB_PATH} — run collector_ws.py first.")
        return

    questions = load_questions(DB_PATH)
    print(f"Loaded {len(questions)} unique markets\n")

    constraints = build_constraints(questions)

    if constraints:
        with open(CONSTRAINTS_PATH, "w") as f:
            json.dump(constraints, f, indent=2)
        print(f"\n✅ Saved {len(constraints)} constraints → {CONSTRAINTS_PATH}")
        print("Next step: build optimizer.py (Month 4)")
    else:
        print("\nNo constraints found. Try lowering SIM_THRESHOLD.")


if __name__ == "__main__":
    main()
