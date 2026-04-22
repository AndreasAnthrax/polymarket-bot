#!/usr/bin/env python3
import json
import sqlite3
from db_utils import safe_connect
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from rich.console import Console
from rich.live import Live
from rich.table import Table
from rich.text import Text
from urllib3.util.retry import Retry

GAMMA_URL = "https://gamma-api.polymarket.com/markets"
CLOB_URL = "https://clob.polymarket.com/price"
MARKET_LIMIT = 20
REFRESH_SECONDS = 5
ARBITRAGE_THRESHOLD = 0.97
DB_PATH = Path.home() / "Documents" / "polymarket-bot" / "snapshots.db"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
    "Accept": "application/json",
}


def make_session() -> requests.Session:
    session = requests.Session()
    retry = Retry(
        total=3,
        connect=3,
        read=3,
        backoff_factor=0.5,
        status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=("GET",),
    )
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)
    session.headers.update(HEADERS)
    return session


def init_db(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS snapshots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            captured_at TEXT NOT NULL,
            market_id TEXT NOT NULL,
            question TEXT NOT NULL,
            yes_token_id TEXT,
            no_token_id TEXT,
            yes_price REAL,
            no_price REAL,
            total REAL
        )
        """
    )
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_snapshots_time ON snapshots(captured_at)"
    )
    conn.commit()


def fetch_markets(session: requests.Session) -> List[Dict]:
    resp = session.get(
        GAMMA_URL,
        params={"active": "true", "limit": str(MARKET_LIMIT)},
        timeout=20,
    )
    resp.raise_for_status()
    markets = resp.json()
    if not isinstance(markets, list):
        raise RuntimeError(f"Unexpected market payload: {type(markets).__name__}")
    return markets


def parse_token_ids(market: Dict) -> Tuple[Optional[str], Optional[str]]:
    raw = market.get("clobTokenIds")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except json.JSONDecodeError:
            raw = [raw]
    if not isinstance(raw, list):
        return None, None
    yes_token = str(raw[0]) if len(raw) > 0 and raw[0] else None
    no_token = str(raw[1]) if len(raw) > 1 and raw[1] else None
    return yes_token, no_token


def fetch_price(session: requests.Session, token_id: Optional[str]) -> Optional[float]:
    if not token_id:
        return None
    resp = session.get(
        CLOB_URL,
        params={"token_id": token_id, "side": "BUY"},
        timeout=20,
    )
    resp.raise_for_status()
    data = resp.json()
    for key in ("price", "priceDecimal", "value"):
        if key in data and data[key] is not None:
            try:
                return float(data[key])
            except (TypeError, ValueError):
                pass
    if isinstance(data, (int, float, str)):
        try:
            return float(data)
        except ValueError:
            return None
    return None


def collect_snapshot(session: requests.Session) -> Tuple[str, List[Dict]]:
    captured_at = datetime.now(timezone.utc).isoformat()
    rows = []
    for market in fetch_markets(session):
        yes_token, no_token = parse_token_ids(market)
        yes_price = fetch_price(session, yes_token)
        no_price = fetch_price(session, no_token)
        total = None
        if yes_price is not None and no_price is not None:
            total = yes_price + no_price
        rows.append(
            {
                "captured_at": captured_at,
                "market_id": str(market.get("id", "")),
                "question": str(market.get("question", "")),
                "yes_token_id": yes_token,
                "no_token_id": no_token,
                "yes_price": yes_price,
                "no_price": no_price,
                "total": total,
            }
        )
    return captured_at, rows


def save_snapshot(conn: sqlite3.Connection, rows: List[Dict]) -> None:
    conn.executemany(
        """
        INSERT INTO snapshots (
            captured_at, market_id, question, yes_token_id, no_token_id,
            yes_price, no_price, total
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
        """,
        [
            (
                row["captured_at"],
                row["market_id"],
                row["question"],
                row["yes_token_id"],
                row["no_token_id"],
                row["yes_price"],
                row["no_price"],
                row["total"],
            )
            for row in rows
        ],
    )
    conn.commit()


def fmt_price(value: Optional[float]) -> str:
    return "-" if value is None else f"{value:.3f}"


def build_table(rows: List[Dict], captured_at: str, status: Optional[str] = None) -> Table:
    table = Table(title=f"Polymarket Collector, {captured_at}")
    table.add_column("Question", style="cyan", overflow="fold")
    table.add_column("YES", justify="right")
    table.add_column("NO", justify="right")
    table.add_column("YES+NO", justify="right")
    for row in rows:
        question = row["question"][:50] + ("…" if len(row["question"]) > 50 else "")
        total = row["total"]
        style = "bold red" if total is not None and total < ARBITRAGE_THRESHOLD else ""
        total_text = Text(fmt_price(total), style=style)
        q_text = Text(question, style=style)
        table.add_row(q_text, fmt_price(row["yes_price"]), fmt_price(row["no_price"]), total_text)
    if status:
        table.caption = status
    table.caption_justify = "left"
    return table


def main() -> int:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    console = Console()
    session = make_session()
    conn = safe_connect(DB_PATH)
    init_db(conn)

    status = None
    with Live(console=console, refresh_per_second=4, screen=False) as live:
        while True:
            try:
                captured_at, rows = collect_snapshot(session)
                save_snapshot(conn, rows)
                arb_count = sum(1 for row in rows if row["total"] is not None and row["total"] < ARBITRAGE_THRESHOLD)
                status = f"saved {len(rows)} rows to {DB_PATH} | arbitrage rows: {arb_count} | refresh: {REFRESH_SECONDS}s | ctrl+c to stop"
                live.update(build_table(rows, captured_at, status))
            except KeyboardInterrupt:
                console.print("\nStopped.")
                return 0
            except Exception as exc:
                status = f"last error: {exc}"
                live.update(build_table([], datetime.now(timezone.utc).isoformat(), status))
            time.sleep(REFRESH_SECONDS)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        sys.exit(0)
