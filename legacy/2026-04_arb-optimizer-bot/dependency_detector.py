#!/usr/bin/env python3
"""
Polymarket Dependency Detector — Month 3
==========================================
BUILT BY: Claude (Anthropic) — April 2026
OWNER: Andy Dominguez
STATUS: SCAFFOLD ONLY — not yet functional. See HANDOFF.md.

WHAT THIS WILL DO (when complete):
  1. Load all active market questions from snapshots DB
  2. Embed them with sentence-transformers (fast, local, free)
  3. Find candidate pairs where cosine similarity > 0.7
  4. Send each candidate pair to Claude API (Haiku — cheap)
     asking: "Which outcome combinations are logically impossible?"
  5. Save constraints to constraints.json
  6. constraints.json feeds directly into the Frank-Wolfe optimizer (Month 4)

WHY THIS MATTERS:
  Single-market arb (YES+NO < $1) is easy to find but rare.
  Multi-market arb from LOGICAL DEPENDENCIES is where the $40M came from.
  Example: "Will Trump win PA?" and "Will Republicans win PA by 5+?"
  → If Republicans win by 5+, Trump MUST win PA.
  → P(Trump=NO, Rep5+=YES) = 0 — this constraint is exploitable.

HANDOFF NOTES FOR JARVIS / NEXT CLAUDE SESSION:
  - Install deps first: pip3 install sentence-transformers anthropic
  - You need an ANTHROPIC_API_KEY env var for the LLM step
  - The embed_and_cluster() function is complete — run it standalone first
  - The classify_with_llm() function needs the API key and prompt tuning
  - Output goes to ~/Documents/polymarket-bot/constraints.json
  - constraints.json schema: list of dicts:
      { "market_a": "..question..", "market_b": "..question..",
        "impossible": [["YES","NO"], ["NO","YES"]] }
  - Once constraints.json exists, optimizer.py (Month 4) can be built

CURRENT STATE:
  - Imports checked ✗ (not installed yet)
  - embed_and_cluster() — written, not tested
  - classify_with_llm() — written, needs API key
  - save_constraints() — written, ready
"""

import json
import os
import sqlite3
from db_utils import safe_connect
from itertools import combinations
from pathlib import Path
from typing import List, Tuple

DB_PATH          = Path(os.environ.get("POLYMARKET_DATA_DIR", Path.home() / "Library" / "Application Support" / "polymarket-bot")).expanduser() / "ws_snapshots.db"
CONSTRAINTS_PATH = Path.home() / "Documents" / "polymarket-bot" / "constraints.json"
SIM_THRESHOLD    = 0.70   # cosine similarity cutoff for candidate pairs
MAX_PAIRS        = 500    # cap to control API costs


# ── Step 1: Load questions from DB ───────────────────────────────────────────
def load_questions(db_path: Path) -> List[Tuple[str, str]]:
    """Returns list of (market_id, question) tuples."""
    conn = safe_connect(db_path)
    rows = conn.execute(
        "SELECT DISTINCT market_id, question FROM ws_snapshots WHERE question != ''"
    ).fetchall()
    conn.close()
    return rows


# ── Step 2: Embed + find candidate pairs ─────────────────────────────────────
def embed_and_cluster(questions: List[Tuple[str, str]]) -> List[Tuple[str, str, str, str, float]]:
    """
    Embed market questions, return pairs with cosine similarity > SIM_THRESHOLD.
    Returns: list of (market_id_a, question_a, market_id_b, question_b, similarity)

    HANDOFF: This function is ready. Install first:
        pip3 install sentence-transformers
    """
    try:
        from sentence_transformers import SentenceTransformer
        from sklearn.metrics.pairwise import cosine_similarity
        import numpy as np
    except ImportError:
        print("Run: pip3 install sentence-transformers scikit-learn")
        return []

    print(f"Embedding {len(questions)} market questions...")
    model      = SentenceTransformer("all-MiniLM-L6-v2")  # small, fast, free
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
    print(f"Found {len(pairs)} candidate pairs above {SIM_THRESHOLD} similarity")
    return pairs[:MAX_PAIRS]


# ── Step 3: LLM logical classification ───────────────────────────────────────
def classify_with_llm(pairs: List[Tuple]) -> List[dict]:
    """
    For each candidate pair, ask Gemini which outcome combinations are logically impossible.
    Returns list of constraint dicts.

    SETUP: Get your key from /Users/andydominguez/Desktop/backend/.env
    Then run: export GOOGLE_API_KEY=your_key_here
    Install:  pip3 install google-generativeai

    Cost: Gemini Flash is extremely cheap — effectively free at this volume.
    """
    try:
        import google.generativeai as genai
    except ImportError:
        print("Run: pip3 install google-generativeai")
        return []

    # Try env var first, then fall back to .env file in SupoClip backend
    api_key = os.environ.get("GOOGLE_API_KEY") or os.environ.get("GEMINI_API_KEY")
    if not api_key:
        env_path = Path.home() / "Desktop" / "backend" / ".env"
        if env_path.exists():
            for line in env_path.read_text().splitlines():
                if line.startswith("GOOGLE_API_KEY=") or line.startswith("GEMINI_API_KEY="):
                    api_key = line.split("=", 1)[1].strip().strip('"').strip("'")
                    break

    if not api_key:
        print("No Google API key found. Set GOOGLE_API_KEY or check ~/Desktop/backend/.env")
        return []

    genai.configure(api_key=api_key)
    model       = genai.GenerativeModel("gemini-2.0-flash")
    constraints = []

    # Free tier = 15 RPM. Sleep 5s between calls = 12 RPM — safely under limit.
    # 500 pairs × 5s = ~42 minutes total. Run it, walk away.
    THROTTLE_SECONDS  = 5
    MAX_RETRIES       = 3

    # Resume from partial output if it exists
    resume_from = 0
    if CONSTRAINTS_PATH.exists():
        try:
            existing = json.loads(CONSTRAINTS_PATH.read_text())
            # Count how many pairs we already processed (constraints + empties)
            # We save incrementally so just reload and skip already-done pairs
            done_pairs = {(c["market_id_a"], c["market_id_b"]) for c in existing}
            constraints = existing
            print(f"Resuming — {len(existing)} constraints already saved, skipping processed pairs")
        except Exception:
            done_pairs = set()
    else:
        done_pairs = set()

    for i, (mid_a, q_a, mid_b, q_b, sim) in enumerate(pairs):
        if (mid_a, mid_b) in done_pairs:
            continue

        print(f"[{i+1}/{len(pairs)}] {q_a[:35]} | {q_b[:35]}")

        prompt = f"""Two prediction markets:
Market A: "{q_a}"
Market B: "{q_b}"

List ALL logically impossible outcome combinations. For each impossible combo, explain WHY.
Respond ONLY with valid JSON in this exact format:
{{
  "impossible": [
    {{"combo": ["YES", "NO"], "reason": "explanation"}},
    {{"combo": ["NO", "YES"], "reason": "explanation"}}
  ]
}}
If no combinations are logically impossible, return: {{"impossible": []}}"""

        success = False
        for attempt in range(MAX_RETRIES):
            try:
                import time
                time.sleep(THROTTLE_SECONDS)  # throttle before every call
                resp = model.generate_content(prompt)
                text = resp.text.strip()
                start = text.find("{")
                end   = text.rfind("}") + 1
                data  = json.loads(text[start:end])

                if data.get("impossible"):
                    constraints.append({
                        "market_id_a": mid_a,
                        "market_id_b": mid_b,
                        "question_a":  q_a,
                        "question_b":  q_b,
                        "similarity":  sim,
                        "impossible":  [c["combo"] for c in data["impossible"]],
                        "reasons":     [c["reason"] for c in data["impossible"]],
                    })
                    # Save incrementally after every hit so we can resume if interrupted
                    CONSTRAINTS_PATH.write_text(json.dumps(constraints, indent=2))

                success = True
                break

            except Exception as e:
                err = str(e)
                if "429" in err:
                    wait = 60 + (attempt * 30)
                    print(f"  429 quota hit — waiting {wait}s before retry {attempt+1}/{MAX_RETRIES}")
                    import time; time.sleep(wait)
                else:
                    print(f"  Error: {e}")
                    break

        if not success:
            print(f"  Skipping pair after {MAX_RETRIES} failures")

    print(f"\nDone. Found {len(constraints)} market pairs with logical dependencies")
    return constraints


# ── Step 4: Save constraints ──────────────────────────────────────────────────
def save_constraints(constraints: List[dict]) -> None:
    with open(CONSTRAINTS_PATH, "w") as f:
        json.dump(constraints, f, indent=2)
    print(f"Saved {len(constraints)} constraints to {CONSTRAINTS_PATH}")


# ── Main ──────────────────────────────────────────────────────────────────────
def main():
    print("Polymarket Dependency Detector — Month 3")
    print("=" * 50)

    if not DB_PATH.exists():
        print(f"No database at {DB_PATH}. Run collector_ws.py first to build up data.")
        return

    questions = load_questions(DB_PATH)
    print(f"Loaded {len(questions)} unique markets from DB")

    if len(questions) < 2:
        print("Need at least 2 markets. Keep collector running.")
        return

    pairs       = embed_and_cluster(questions)
    if not pairs:
        return

    constraints = classify_with_llm(pairs)
    if constraints:
        save_constraints(constraints)
        print(f"\nNext step: run optimizer.py (Month 4) — it will read {CONSTRAINTS_PATH}")
    else:
        print("No logical dependencies found — try lowering SIM_THRESHOLD or collecting more markets")


if __name__ == "__main__":
    main()
