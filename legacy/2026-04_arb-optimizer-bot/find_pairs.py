#!/usr/bin/env python3
"""
Polymarket Candidate Pair Finder — no API key needed
======================================================
Embeds all market questions locally, finds semantically similar pairs,
prints them for manual review, and writes constraints.json from your input.

Usage:
  /opt/homebrew/bin/python3.11 ~/Documents/polymarket-bot/find_pairs.py

You'll be shown each candidate pair and asked:
  - Are these logically linked? (y/n)
  - If yes: which outcome combos are impossible?
    e.g. "YES/NO" means (Market A = YES, Market B = NO) is impossible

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
SIM_THRESHOLD    = 0.85   # high threshold — only obvious logical siblings


def load_questions(db_path: Path):
    conn = safe_connect(db_path)
    rows = conn.execute(
        "SELECT DISTINCT market_id, question FROM ws_snapshots WHERE question != ''"
    ).fetchall()
    conn.close()
    return rows


def find_candidate_pairs(questions):
    from sentence_transformers import SentenceTransformer
    from sklearn.metrics.pairwise import cosine_similarity

    print(f"\nEmbedding {len(questions)} market questions locally (first run downloads ~90MB model)...")
    model      = SentenceTransformer("all-MiniLM-L6-v2")
    texts      = [q for _, q in questions]
    embeddings = model.encode(texts, show_progress_bar=True)
    sim_matrix = cosine_similarity(embeddings)

    pairs = []
    ids   = [mid for mid, _ in questions]
    for i, j in combinations(range(len(questions)), 2):
        sim = float(sim_matrix[i][j])
        if sim >= SIM_THRESHOLD:
            pairs.append((ids[i], texts[i], ids[j], texts[j], sim))

    pairs.sort(key=lambda x: x[4], reverse=True)
    print(f"Found {len(pairs)} candidate pairs above {SIM_THRESHOLD:.0%} similarity\n")
    return pairs


def manual_review(pairs):
    constraints = []
    print("=" * 70)
    print("MANUAL REVIEW — for each pair, say if they're logically linked.")
    print("=" * 70)
    print()

    for i, (mid_a, q_a, mid_b, q_b, sim) in enumerate(pairs):
        print(f"Pair {i+1}/{len(pairs)}  (similarity: {sim:.2f})")
        print(f"  A: {q_a}")
        print(f"  B: {q_b}")

        answer = input("  Logically linked? (y/n/skip) ").strip().lower()
        if answer == "skip" or answer == "s":
            print()
            continue
        if answer != "y":
            print()
            continue

        print("  Which outcome combos are IMPOSSIBLE? Enter one per line.")
        print("  Format: YES/NO  (A=YES, B=NO is impossible)")
        print("  Options: YES/NO  NO/YES  YES/YES  NO/NO")
        print("  Type 'done' when finished.")

        impossible = []
        reasons    = []
        while True:
            combo = input("  Impossible combo (or 'done'): ").strip().upper()
            if combo == "DONE" or combo == "":
                break
            parts = combo.split("/")
            if len(parts) == 2 and parts[0] in ("YES","NO") and parts[1] in ("YES","NO"):
                reason = input(f"  Why is {combo} impossible? ").strip()
                impossible.append(parts)
                reasons.append(reason)
            else:
                print("  Invalid format — use YES/NO, NO/YES, YES/YES, or NO/NO")

        if impossible:
            constraints.append({
                "market_id_a": mid_a,
                "market_id_b": mid_b,
                "question_a":  q_a,
                "question_b":  q_b,
                "similarity":  round(sim, 4),
                "impossible":  impossible,
                "reasons":     reasons,
            })
            print(f"  ✅ Saved {len(impossible)} constraint(s)")
        print()

    return constraints


def main():
    print("Polymarket Dependency Detector — no API key edition")
    print("=" * 50)

    if not DB_PATH.exists():
        print(f"No DB at {DB_PATH} — run collector_ws.py first.")
        return

    questions = load_questions(DB_PATH)
    print(f"Loaded {len(questions)} unique markets from DB")

    if len(questions) < 2:
        print("Need at least 2 markets.")
        return

    pairs = find_candidate_pairs(questions)
    if not pairs:
        print("No similar pairs found. Try lowering SIM_THRESHOLD.")
        return

    constraints = manual_review(pairs)

    if constraints:
        with open(CONSTRAINTS_PATH, "w") as f:
            json.dump(constraints, f, indent=2)
        print(f"\n✅ Saved {len(constraints)} constraints to {CONSTRAINTS_PATH}")
        print(f"Next step: build optimizer.py (Month 4) — it reads {CONSTRAINTS_PATH}")
    else:
        print("\nNo constraints saved.")
        print("Tip: if no pairs looked linked, collect more markets by raising")
        print("MARKET_LIMIT in collector_ws.py from 30 → 200 and running overnight.")


if __name__ == "__main__":
    main()
