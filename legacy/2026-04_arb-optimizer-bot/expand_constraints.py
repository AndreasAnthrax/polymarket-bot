#!/usr/bin/env python3
"""
Expand constraints.json with full mutex clusters for:
  - All Stanley Cup teams (16 in DB)
  - All FIFA World Cup teams (48 in DB)
  - All NBA Finals teams (16 in DB)

Uses pairwise format (optimizer.py union-find handles the rest).
Run once, then re-run optimizer.py.

Usage:
  /opt/homebrew/bin/python3.11 ~/Documents/polymarket-bot/expand_constraints.py
"""

import json
import os
import sqlite3
from db_utils import safe_connect
from itertools import combinations
from pathlib import Path

DB_PATH          = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser() / "ws_snapshots.db"
CONSTRAINTS_PATH = Path.home() / "Documents" / "polymarket-bot" / "constraints.json"


def load_existing(path):
    with open(path) as f:
        return json.load(f)


def load_market_groups(db_path):
    conn = safe_connect(db_path)
    rows = conn.execute(
        "SELECT DISTINCT market_id, question FROM ws_snapshots WHERE question != ''"
    ).fetchall()
    conn.close()

    groups = {"stanley_cup": [], "world_cup": [], "nba": []}
    for mid, q in rows:
        ql = q.lower()
        if "stanley cup" in ql:
            groups["stanley_cup"].append((mid, q))
        elif "fifa world cup" in ql or ("world cup" in ql and "2026" in ql):
            groups["world_cup"].append((mid, q))
        elif "nba" in ql and ("finals" in ql or "championship" in ql):
            groups["nba"].append((mid, q))

    return groups


def make_pairs(group_name, members, existing_ids):
    """Generate all pairwise mutex constraints for a group, skipping duplicates."""
    new_pairs = []
    for (mid_a, q_a), (mid_b, q_b) in combinations(members, 2):
        key = tuple(sorted([mid_a, mid_b]))
        if key in existing_ids:
            continue
        new_pairs.append({
            "market_id_a": mid_a,
            "market_id_b": mid_b,
            "question_a":  q_a,
            "question_b":  q_b,
            "similarity":  1.0,
            "impossible":  [["YES", "YES"]],
            "reasons":     [f"Mutually exclusive — only one {group_name.replace('_', ' ')} winner"],
        })
        existing_ids.add(key)
    return new_pairs


def main():
    print("Expanding constraints.json with full mutex clusters")
    print("=" * 50)

    existing    = load_existing(CONSTRAINTS_PATH)
    existing_ids = {
        tuple(sorted([c["market_id_a"], c["market_id_b"]]))
        for c in existing
    }
    print(f"Existing constraints: {len(existing)}")

    groups = load_market_groups(DB_PATH)
    all_new = []

    for group_name, members in groups.items():
        print(f"\n{group_name}: {len(members)} markets → {len(members)*(len(members)-1)//2} pairs")
        new = make_pairs(group_name, members, existing_ids)
        print(f"  Added {len(new)} new constraints (skipped duplicates)")
        all_new.extend(new)

    combined = existing + all_new
    with open(CONSTRAINTS_PATH, "w") as f:
        json.dump(combined, f, indent=2)

    print(f"\n✅ constraints.json: {len(existing)} → {len(combined)} total constraints")
    print("Re-run optimizer.py to scan with expanded clusters.")


if __name__ == "__main__":
    main()
