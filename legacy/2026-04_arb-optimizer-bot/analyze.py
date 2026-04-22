#!/usr/bin/env python3
"""
Polymarket Arbitrage Analyzer
Reads from snapshots.db and shows:
  - Best single-market arb opportunities seen so far
  - Markets with consistent mispricing
  - CSV export
"""
import csv
import sqlite3
from db_utils import safe_connect
from datetime import datetime, timezone
from pathlib import Path

from rich.console import Console
from rich.table import Table

DB_PATH = Path.home() / "Documents" / "polymarket-bot" / "snapshots.db"
EXPORT_PATH = Path.home() / "Documents" / "polymarket-bot" / "opportunities.csv"


def best_opportunities(conn: sqlite3.Connection, limit: int = 20):
    """Markets with lowest YES+NO sum (biggest edge) ever seen."""
    rows = conn.execute(
        """
        SELECT
            question,
            MIN(total)              AS best_edge,
            AVG(total)              AS avg_total,
            COUNT(*)                AS seen_count,
            MAX(captured_at)        AS last_seen
        FROM snapshots
        WHERE total IS NOT NULL
        GROUP BY market_id
        ORDER BY best_edge ASC
        LIMIT ?
        """,
        (limit,),
    ).fetchall()
    return rows


def consistent_mispricing(conn: sqlite3.Connection, threshold: float = 0.97, limit: int = 20):
    """Markets where YES+NO was below threshold in >50% of snapshots."""
    rows = conn.execute(
        """
        SELECT
            question,
            AVG(total)                                          AS avg_total,
            SUM(CASE WHEN total < ? THEN 1 ELSE 0 END) * 1.0
                / COUNT(*)                                      AS hit_rate,
            COUNT(*)                                            AS snapshots,
            MIN(total)                                          AS best_edge
        FROM snapshots
        WHERE total IS NOT NULL
        GROUP BY market_id
        HAVING hit_rate > 0.5
        ORDER BY avg_total ASC
        LIMIT ?
        """,
        (threshold, limit),
    ).fetchall()
    return rows


def export_csv(conn: sqlite3.Connection):
    rows = conn.execute(
        """
        SELECT captured_at, question, yes_price, no_price, total
        FROM snapshots
        WHERE total IS NOT NULL
        ORDER BY total ASC, captured_at DESC
        """
    ).fetchall()
    with open(EXPORT_PATH, "w", newline="") as f:
        writer = csv.writer(f)
        writer.writerow(["captured_at", "question", "yes_price", "no_price", "yes_plus_no"])
        writer.writerows(rows)
    return len(rows), EXPORT_PATH


def main():
    console = Console()

    if not DB_PATH.exists():
        console.print(f"[red]No database found at {DB_PATH}. Run collector.py first.[/red]")
        return

    conn = safe_connect(DB_PATH)
    total_rows = conn.execute("SELECT COUNT(*) FROM snapshots").fetchone()[0]
    console.print(f"\n[bold]Polymarket Arbitrage Analyzer[/bold] — {total_rows} snapshots in DB\n")

    # Best opportunities ever seen
    console.print("[bold yellow]Top 20 — Lowest YES+NO ever seen (biggest edge)[/bold yellow]")
    t1 = Table()
    t1.add_column("Question", style="cyan", overflow="fold")
    t1.add_column("Best Edge", justify="right")
    t1.add_column("Avg Total", justify="right")
    t1.add_column("Times Seen", justify="right")
    t1.add_column("Last Seen", justify="right")
    for q, best, avg, count, last in best_opportunities(conn):
        style = "bold red" if best < 0.97 else ""
        t1.add_row(
            q[:60], f"{best:.4f}", f"{avg:.4f}", str(count), last[:16],
            style=style
        )
    console.print(t1)

    # Consistent mispricers
    console.print("\n[bold yellow]Consistently Mispriced — below 0.97 in >50% of snapshots[/bold yellow]")
    consistent = consistent_mispricing(conn)
    if consistent:
        t2 = Table()
        t2.add_column("Question", style="cyan", overflow="fold")
        t2.add_column("Avg Total", justify="right")
        t2.add_column("Hit Rate", justify="right")
        t2.add_column("Snapshots", justify="right")
        t2.add_column("Best Edge", justify="right")
        for q, avg, rate, snaps, best in consistent:
            t2.add_row(q[:60], f"{avg:.4f}", f"{rate:.1%}", str(snaps), f"{best:.4f}")
        console.print(t2)
    else:
        console.print("[dim]None yet — keep collecting data[/dim]")

    # CSV export
    count, path = export_csv(conn)
    console.print(f"\n[green]Exported {count} rows to {path}[/green]\n")


if __name__ == "__main__":
    main()
