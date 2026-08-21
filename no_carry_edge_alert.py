#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: Deterministic tripwire for the NO-carry lane's EDGE FLIP. Recomputes the
#   liquidity-filtered calibration read (resolved positions with liquidity >= $10k: Wilson-95 lower
#   bound of realized NO-rate vs mean implied price) straight from no_carry_ledger.jsonl, writes
#   no_carry_edge.txt (QUIET first line normally → poly_alert_post.sh stays silent), and fires an
#   ALERT line ONLY when the read TRANSITIONS into or out of "edge" (state in
#   no_carry_edge_state.json). Also always emits a machine-parsable [SPLIT] line for the digest.
# @jarvis-why: 2026-07-16 decision: real money on NO-carry is gated on the >=$10k split's Wilson
#   lower bound clearing the implied price (~22 more consecutive wins as of today). Andy's Claude
#   Code access ends today — the flip watch must be fully deterministic (no LLM, no agent), same
#   pattern as crypto_taker_tripwire.sh → poly_alert_post.sh.
# @jarvis-warning: PAPER-DERIVED SIGNAL ONLY — an edge flip is a "run the pilot decision" alert, not
#   an order. It never trades. Alerts once per transition, never re-spams while the state holds.
# @jarvis-verify: python3 ~/code/polymarket-bot/no_carry_edge_alert.py && head -3 ~/code/polymarket-bot/no_carry_edge.txt

from __future__ import annotations

import datetime as dt
import json
import re
from collections import defaultdict
from pathlib import Path

from crypto_taker_sim import wilson_lower   # same bound as no_carry_logger.py report

BOT_DIR = Path.home() / "code" / "polymarket-bot"
LEDGER = BOT_DIR / "no_carry_ledger.jsonl"
OUT = BOT_DIR / "no_carry_edge.txt"
STATE = BOT_DIR / "no_carry_edge_state.json"
LIQ_FLOOR = 10_000.0

# 2026-08-16: legs are NOT independent trials. 72 resolved rows collapse to 44 underlying
# events; the World Cup alone contributed 22 legs (one tournament, one outcome). Counting
# legs is the same mistake the win-quality work already named as "one wallet = one source",
# and it inflates both the win rate and the Wilson bound. Cluster first, then count.
_EVENT_PATTERNS = (
    r"(20\d\d [A-Z][a-zA-Z ]+?(?:Governor|Senate|Mayor)[a-zA-Z ]*?(?:Republican|Democratic)? ?primary)",
    r"(nominee for (?:senate in )?[A-Za-z]+(?:-\d+)?)",
    r"(FIFA World Cup)",
)
# Primaries/nominations carry resolution risk a 0.95 NO price does not reflect: 3 of the 5
# losses ever sit here, and the subset's mean return is negative while non-primary is positive.
# TAGGED, NOT FILTERED — the hypothesis keeps accruing evidence on both sides (n=3 losses is
# far too thin to justify going blind on the category).
_PRIMARY_RE = re.compile(r"primary|nominee|nomination|caucus", re.I)


def event_key(row: dict) -> str:
    q = row.get("question") or ""
    for pat in _EVENT_PATTERNS:
        m = re.search(pat, q, re.I)
        if m:
            return m.group(1).lower()
    return (row.get("slug") or q)[:28]


def is_primary(row: dict) -> bool:
    return bool(_PRIMARY_RE.search(row.get("question") or ""))


def cluster(rows: list[dict]) -> list[list[dict]]:
    """Group resolved legs into underlying events, largest first."""
    groups: dict[str, list[dict]] = defaultdict(list)
    for r in rows:
        groups[event_key(r)].append(r)
    return sorted(groups.values(), key=len, reverse=True)


def wins_to_cross(n: int, k: int, implied: float, cap: int = 500) -> int | None:
    """Smallest m so that after m MORE consecutive wins the Wilson-95 lower bound clears implied."""
    for m in range(0, cap):
        if wilson_lower((k + m) / (n + m), n + m) > implied:
            return m
    return None


def main() -> int:
    today = dt.date.today().isoformat()
    rows = [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]
    res = [r for r in rows if r.get("status") == "resolved" and r.get("outcome")
           and (r.get("liquidity") or 0) >= LIQ_FLOOR]
    n = len(res)
    k = sum(1 for r in res if r["outcome"] == "no")
    if n == 0:
        OUT.write_text(f"QUIET no-carry edge watch — {today}: nothing resolved above the floor yet\n")
        return 0
    implied = sum(r["no_price"] for r in res) / n
    realized = k / n

    # ── event-clustered read (authoritative) ──────────────────────────────────
    # An event counts as a win only if EVERY leg inside it won: one tournament that
    # goes the wrong way is one loss, not twenty-two.
    events = cluster(res)
    n_ev = len(events)
    k_ev = sum(1 for g in events if all(r["outcome"] == "no" for r in g))
    realized_ev = k_ev / n_ev
    # Equal-weight per event so a 22-leg event cannot dominate the hurdle either.
    implied_ev = sum(sum(r["no_price"] for r in g) / len(g) for g in events) / n_ev
    wl = wilson_lower(realized_ev, n_ev)
    read = "edge" if wl > implied_ev else ("noisy+" if realized_ev > implied_ev else "no edge")
    m = wins_to_cross(n_ev, k_ev, implied_ev)
    eta = f"~{m} more consecutive winning EVENTS to cross" if (m and read != "edge") else \
          ("crossed" if read == "edge" else "needs a win streak; any loss extends it")

    prim = [r for r in res if is_primary(r)]
    nonprim = [r for r in res if not is_primary(r)]
    def _leg_win(rows):
        return (sum(1 for r in rows if r["outcome"] == "no") / len(rows)) if rows else 0.0
    biggest = len(events[0]) if events else 0

    split = (f"[SPLIT] events={n_ev} ev_win={realized_ev*100:.1f}% w95lo={wl*100:.1f}% "
             f"implied={implied_ev*100:.1f}% read={read} eta={eta} "
             f"| legs={n} leg_win={realized*100:.1f}% biggest_event={biggest}legs "
             f"| primary={_leg_win(prim)*100:.0f}%/{len(prim)} "
             f"nonprimary={_leg_win(nonprim)*100:.0f}%/{len(nonprim)}")

    prev = {}
    if STATE.exists():
        try:
            prev = json.loads(STATE.read_text())
        except Exception:
            prev = {}
    last = prev.get("last_read")

    if read == "edge" and last != "edge":
        head = (f"🚨 **NO-CARRY EDGE FLIP** — {today}\n"
                f"The >=$10k-liquidity book's Wilson-95 lower bound ({wl*100:.1f}%) now CLEARS the "
                f"implied price ({implied_ev*100:.1f}%): {k_ev}/{n_ev} EVENTS resolved NO "
                f"({k}/{n} legs), mean carry positive.\n"
                f"{split}\n"
                f"Next step per plan: PILOT ONLY — $100-150 total, $5/position, liq>=10k, "
                f"NO 0.88-0.97, one position per event cluster, pre-registered kill rule. "
                f"Human decision required; nothing trades automatically.")
    elif last == "edge" and read != "edge":
        head = (f"⚠️ **NO-CARRY EDGE LOST** — {today}\n"
                f"The >=$10k split dropped back to '{read}' (W95lo {wl*100:.1f}% vs implied "
                f"{implied_ev*100:.1f}%, {k_ev}/{n_ev} events). If a pilot is live, pause it "
                f"and re-run the math.\n{split}")
    else:
        head = (f"QUIET no-carry edge watch — {today} read={read} "
                f"({k_ev}/{n_ev} events above floor)\n{split}")

    OUT.write_text(head + "\n")
    STATE.write_text(json.dumps({"last_read": read, "date": today,
                                 "events": n_ev, "event_wins": k_ev,
                                 "w95lo": round(wl, 4), "implied": round(implied_ev, 4),
                                 "legs": n, "leg_wins": k,
                                 "leg_implied": round(implied, 4)}, indent=2) + "\n")
    print(head.splitlines()[0])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
