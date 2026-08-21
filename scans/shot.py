#!/usr/bin/env python3
# @jarvis-status: utility
# @jarvis-purpose: Save a clean PNG screenshot of any URL via the local camofox browser, bypassing the MCP text channel (which corrupts binary PNGs).
# @jarvis-why: mcp__camofox__camofox_screenshot returns the PNG through a text-serialized field that lossily UTF-8-decodes the bytes (U+FFFD) and destroys the image. This talks straight to the camofox REST server on :9377, which serves raw image/png — so the bytes are written verbatim. Works whether or not the camofox_shim patch has been reloaded.
# @jarvis-verify: python3 ~/code/polymarket-bot/scans/shot.py https://polymarket.com/breaking && file ~/code/polymarket-bot/scans/*.png
"""
shot.py — clean PNG screenshots from the local camofox browser.

Usage:
  python3 shot.py <url> [out.png] [--full] [--wait SECONDS] [--keep-tab]

Examples:
  python3 shot.py https://polymarket.com/breaking
  python3 shot.py https://polymarket.com/new new.png --full --wait 8

Notes:
  - Output defaults to ./<slug-of-url>.png next to this script.
  - Stdlib only (urllib) — no pip deps, runs under any python3.
  - Reuses the running camofox browser; starts it if needed. Closes the tab
    it opens unless --keep-tab is passed.
  - Config via env (same defaults as camofox_shim): CAMOFOX_BASE_URL,
    CAMOFOX_USER_ID, CAMOFOX_SESSION_KEY.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE = os.environ.get("CAMOFOX_BASE_URL", "http://localhost:9377").rstrip("/")
USER = os.environ.get("CAMOFOX_USER_ID", "voicecontrol")
SKEY = os.environ.get("CAMOFOX_SESSION_KEY", "default")
HERE = Path(__file__).resolve().parent


def _req(method: str, path: str, *, body: dict | None = None, timeout: float = 30):
    """Return (status, content_type, raw_bytes). Never raises on HTTP error."""
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{BASE}{path}", data=data, method=method)
    if data is not None:
        req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, r.headers.get("Content-Type", "").lower(), r.read()
    except urllib.error.HTTPError as e:
        return e.code, e.headers.get("Content-Type", "").lower(), e.read()
    except urllib.error.URLError as e:
        print(f"[shot] cannot reach camofox at {BASE} ({e}). Is the browser MCP up?",
              file=sys.stderr)
        sys.exit(2)


def _json(path: str, *, method: str = "GET", body: dict | None = None):
    status, _ctype, raw = _req(method, path, body=body)
    try:
        return status, json.loads(raw or b"{}")
    except Exception:
        return status, {}


def slug_for(url: str) -> str:
    s = re.sub(r"^https?://", "", url)
    s = re.sub(r"[^a-zA-Z0-9]+", "-", s).strip("-").lower() or "shot"
    return s[:60]


def main() -> int:
    ap = argparse.ArgumentParser(description="Save a clean PNG screenshot via camofox")
    ap.add_argument("url")
    ap.add_argument("out", nargs="?", default=None, help="output PNG path (default: <slug>.png here)")
    ap.add_argument("--full", action="store_true", help="full-page screenshot")
    ap.add_argument("--wait", type=float, default=7.0, help="seconds to let the SPA render (default 7)")
    ap.add_argument("--keep-tab", action="store_true", help="don't close the tab afterward")
    args = ap.parse_args()

    out = Path(args.out) if args.out else HERE / f"{slug_for(args.url)}.png"

    # Ensure browser is up (idempotent).
    _json("/start", method="POST", body={})

    # Open a tab at the URL.
    status, tab = _json("/tabs", method="POST",
                        body={"userId": USER, "sessionKey": SKEY, "url": args.url})
    tab_id = tab.get("tabId")
    if not tab_id:
        print(f"[shot] failed to open tab (status {status}): {tab}", file=sys.stderr)
        return 1

    try:
        # Let the SPA fetch + render.
        time.sleep(max(0.0, args.wait))

        qp = f"?userId={USER}" + ("&fullPage=true" if args.full else "")
        st, ctype, raw = _req("GET", f"/tabs/{tab_id}/screenshot{qp}")
        if st != 200 or not ctype.startswith("image/"):
            print(f"[shot] screenshot failed (status {st}, type {ctype}): {raw[:200]!r}",
                  file=sys.stderr)
            return 1
        if raw[:8] != b"\x89PNG\r\n\x1a\n":
            print(f"[shot] response was not a PNG (first bytes {raw[:8]!r})", file=sys.stderr)
            return 1

        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(raw)
        print(f"[shot] saved {len(raw):,} bytes → {out}")
        return 0
    finally:
        if not args.keep_tab:
            _req("DELETE", f"/tabs/{tab_id}?userId={USER}")


if __name__ == "__main__":
    sys.exit(main())
