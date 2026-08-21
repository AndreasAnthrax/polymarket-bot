#!/usr/bin/env python3
# @jarvis-status: experimental
# @jarvis-purpose: CENTRAL-BANK DOCUMENT ANALYST — finds PDF links the macro reflex surfaced
#   (BoJ-style feeds deposit raw PDF URLs into snapshots/artifacts; guid feeds like BoE yield
#   none and are skipped), downloads each new one (guarded), extracts text via the local docai
#   CLI (rung-1 opendataloader only — born-digital PDFs are ~free; scans are skipped, not OCR'd),
#   summarizes via the PolyLLM shim with house rules baked in, and emits: a ledger row
#   (cb_doc_ledger.jsonl), one Discord-ready card per document (cb_doc_cards/card_N.txt), and
#   cb_doc_brief.txt (QUIET first line when nothing new + always a [DOCAI] machine line).
# @jarvis-why: central banks publish the actual signal as PDFs (BoJ outlooks, loan surveys, ECB
#   bulletins) — the reflex announces the LINK but nobody reads the document. docai + PolyLLM
#   turn each into 3 desk bullets + a which-watched-markets-does-this-touch line, no Claude
#   needed. v2 candidate: .htm Fed speeches (announced with links already; skipped in v1).
# @jarvis-warning: DESCRIPTIVE INTEL ONLY — never trading advice; the prompt forbids it and the
#   trials gate still owns all verdicts. Downloads are sequential, honest-UA, 60s timeout, 25MB
#   cap, <=3 docs/run. Owns and prunes its own scratch (tmp_docs/ >7d, cards wiped each run) —
#   programmatic scratch is the documented exception to the trash-over-rm house rule. Every
#   stage is non-fatal; always exits 0.
# @jarvis-verify: /opt/homebrew/bin/python3.11 ~/code/polymarket-bot/cb_doc_analyst.py && head -5 ~/code/polymarket-bot/cb_doc_brief.txt

from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import re
import subprocess
import sys
import urllib.request
from pathlib import Path

BOT = Path.home() / "code" / "polymarket-bot"
REFLEX = Path.home() / ".openclaw" / "reflexes" / "macro" / "pilot"
LEDGER = BOT / "cb_doc_ledger.jsonl"
BRIEF = BOT / "cb_doc_brief.txt"
CARDS = BOT / "cb_doc_cards"
TMP = BOT / "tmp_docs"
DOCAI_PY = Path.home() / ".openclaw" / "mcp" / "docai" / ".venv" / "bin" / "python"
DOCAI_CLI = Path.home() / ".openclaw" / "mcp" / "docai" / "cli.py"
POLYLLM = os.environ.get("POLYLLM_CHAT_URL", "http://127.0.0.1:8765/chat")

LOOKBACK_H = 26
MAX_NEW = 3
MAX_MB = 25
TEXT_CAP = 8000
PDF_RE = re.compile(r"https?://[^\s\"'<>\)\]]+?\.pdf\b", re.I)
UA = "Mozilla/5.0 (compatible; polymarket-bot-intel/1.0; research paper-only)"

WATCHED_MARKETS = ("Fed no-change July & September 2026; US-invade-Iran before 2027; "
                   "Russia-Ukraine peace talks by end-2026; China-Taiwan military clash "
                   "before 2027; WTI $90 (current month)")

PROMPT = """You are the document analyst for a PAPER-ONLY Polymarket intel desk. House rules:
descriptive intelligence only — NEVER trading advice or position suggestions; note market-relevant
signals and which of the desk's watched Polymarket markets the document plausibly touches, or say
'none'. Watched markets: {markets}.

Document source: {watch} — {title}
URL: {url}
Extracted text (may be truncated):
{text}

Write: 2-3 short factual bullets a macro/geopolitics desk would care about; one line starting
'MARKETS:' naming touched watched markets or 'none'; one line starting 'TLDR:' max 130 chars."""


def now_iso() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    return [json.loads(l) for l in LEDGER.read_text().splitlines() if l.strip()]


def append_ledger(row: dict) -> None:
    with open(LEDGER, "a", encoding="utf-8") as f:
        f.write(json.dumps(row) + "\n")


# A doc is "done" only if it was actually analyzed, or is permanently unreadable. Everything
# else is a transient failure and stays eligible for retry (bounded by MAX_ATTEMPTS) — before
# 2026-08-16 dedupe keyed on URL alone, so an LLM outage silently retired the document forever.
TERMINAL = {"ok", "docai_blocked"}
MAX_ATTEMPTS = 3


def ledger_state(ledger: list[dict]) -> tuple[dict[str, dict], set[str]]:
    """Returns (latest row per url, set of urls that should NOT be attempted again)."""
    latest: dict[str, dict] = {}
    attempts: dict[str, int] = {}
    for row in ledger:
        u = row.get("url")
        if not u:
            continue
        latest[u] = row
        attempts[u] = attempts.get(u, 0) + 1
    done = {
        u for u, row in latest.items()
        if row.get("status") in TERMINAL or attempts[u] >= MAX_ATTEMPTS
    }
    return latest, done


# ------------------------------------------------------------------ discovery

def discover() -> list[dict]:
    """PDF URLs from recent artifacts + all snapshots, with watch/title context."""
    found: dict[str, dict] = {}
    cutoff = dt.datetime.now() - dt.timedelta(hours=LOOKBACK_H)

    art_dir = REFLEX / "artifacts"
    for p in sorted(art_dir.glob("*.md")) if art_dir.exists() else []:
        m = re.search(r"_(\d{8}_\d{6})\.md$", p.name)
        if m:
            try:
                ts = dt.datetime.strptime(m.group(1), "%Y%m%d_%H%M%S")
                if ts < cutoff:
                    continue
            except ValueError:
                pass
        try:
            text = p.read_text(encoding="utf-8")
        except OSError:
            continue
        title = None
        tm = re.search(r"- \*\*title:\*\* ([^\n]+)", text)
        if tm:
            title = tm.group(1).strip()
        watch = p.name.rsplit("_", 2)[0]
        for url in PDF_RE.findall(text):
            found.setdefault(url.split("#")[0], {"watch": watch, "title": title, "src": p.name})

    snap_dir = REFLEX / "snapshots"
    for p in sorted(snap_dir.glob("*.json")) if snap_dir.exists() else []:
        try:
            snap = json.loads(p.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        for url in PDF_RE.findall(str(snap.get("value", ""))):
            found.setdefault(url.split("#")[0],
                             {"watch": snap.get("name", p.stem), "title": None, "src": p.name})
    return [{"url": u, **ctx} for u, ctx in found.items()]


# ------------------------------------------------------------------ pipeline stages

def download(url: str) -> tuple[Path | None, str]:
    TMP.mkdir(exist_ok=True)
    dest = TMP / (hashlib.sha1(url.encode()).hexdigest()[:16] + ".pdf")
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r:
            length = r.headers.get("Content-Length")
            if length and int(length) > MAX_MB * 1_000_000:
                return None, "too_large"
            size = 0
            with open(dest, "wb") as f:
                while chunk := r.read(262_144):
                    size += len(chunk)
                    if size > MAX_MB * 1_000_000:
                        f.close()
                        dest.unlink(missing_ok=True)
                        return None, "too_large"
                    f.write(chunk)
        return dest, "ok"
    except Exception as e:
        print(f"  download failed: {e}", file=sys.stderr)
        return None, "download_failed"


def docai_extract(pdf: Path) -> tuple[dict | None, str]:
    try:
        proc = subprocess.run(
            [str(DOCAI_PY), str(DOCAI_CLI), str(pdf), "--goal", "text",
             "--max-rung", "opendataloader"],
            capture_output=True, text=True, timeout=240)
        line = proc.stdout.strip().splitlines()[-1] if proc.stdout.strip() else "{}"
        res = json.loads(line)
    except Exception as e:
        print(f"  docai failed: {e}", file=sys.stderr)
        return None, "docai_failed"
    if res.get("blocked"):
        return res, "docai_blocked"
    if not res.get("ok") or not (res.get("text") or "").strip():
        return res, "docai_blocked"      # scanned PDF at rung-1 cap → treat as blocked, link-only
    return res, "ok"


def summarize(watch: str, title: str | None, url: str, text: str) -> tuple[str, str, str, str]:
    """Returns (summary_body, tldr, model, err).

    err is "" on success. On failure the caller MUST NOT bank the row as an analysis:
    2026-08-16 — this used to return a stub reading "Extract (LLM unavailable)" with
    model="unavailable", which main() then filed as status "llm_fallback" and counted in `ok`.
    Six of fourteen ledger docs were failures recorded as results, and because dedupe keys on
    URL alone they could never be retried. Failures are now typed and loud.
    """
    prompt = PROMPT.format(markets=WATCHED_MARKETS, watch=watch, title=title or "(untitled)",
                           url=url, text=text[:TEXT_CAP])
    body = json.dumps({"tier": "reasoning", "temperature": 0.3, "max_tokens": 2000,
                       "caller": "polymarket-cbdoc",
                       "messages": [{"role": "user", "content": prompt}]}).encode()
    try:
        req = urllib.request.Request(POLYLLM, data=body,
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=90) as r:
            d = json.loads(r.read())
    except Exception as e:
        # Transport-level: shim down / timeout / bad response. The doc was never seen by a model.
        print(f"  LLM ERROR (transport): {e}", file=sys.stderr)
        return "", "", "unavailable", f"llm_error: {type(e).__name__}: {e}"[:200]

    model = d.get("model_used") or "?"
    content = re.sub(r"<think>.*?</think>", "", d.get("content") or "", flags=re.S).strip()
    if not content:
        # Got a reply but nothing usable — e.g. a reasoning model that spent its whole budget
        # inside <think>. Still not an analysis.
        print(f"  LLM ERROR (empty content from {model})", file=sys.stderr)
        return "", "", model, f"llm_empty: {model} returned no content after <think> strip"

    tldr = ""
    tm = re.search(r"^TLDR:\s*(.+)$", content, re.M)
    if tm:
        tldr = tm.group(1).strip()[:130]
    body_text = re.sub(r"^TLDR:.*$", "", content, flags=re.M).strip()
    return body_text, tldr or body_text.splitlines()[0][:130], model, ""


def bank_label(watch: str) -> str:
    labels = {"cb_boj": "Bank of Japan", "cb_boe": "Bank of England", "cb_fed": "Federal Reserve",
              "macro_ecb": "ECB", "pw_iran": "Iran", "pw_russia": "Russia", "pw_mexico": "Mexico",
              "pw_china": "China", "pw_uae": "UAE", "pw_opec": "OPEC"}
    for prefix, label in labels.items():
        if watch.startswith(prefix):
            return label
    return watch


# ------------------------------------------------------------------ main

def main() -> int:
    today = dt.date.today().isoformat()
    CARDS.mkdir(exist_ok=True)
    for old in CARDS.glob("card_*.txt"):      # never repost yesterday's cards
        old.unlink()
    if TMP.exists():
        cutoff = dt.datetime.now().timestamp() - 7 * 86400
        for f in TMP.iterdir():
            if f.stat().st_mtime < cutoff:
                f.unlink(missing_ok=True)

    ledger = read_ledger()
    latest, done = ledger_state(ledger)
    discovered = discover()
    pending = [d for d in discovered if d["url"] not in done]
    retries = sum(1 for d in pending if d["url"] in latest)
    todo, deferred = pending[:MAX_NEW], max(0, len(pending) - MAX_NEW)

    ok = failed = llm_fail = 0
    card_lines_for_brief: list[str] = []
    for i, doc in enumerate(todo, 1):
        url, watch, title = doc["url"], doc["watch"], doc.get("title")
        attempt = sum(1 for r in ledger if r.get("url") == url) + 1
        print(f"[{i}/{len(todo)}] {url}" + (f"  (retry {attempt}/{MAX_ATTEMPTS})" if attempt > 1 else ""))
        row = {"ts": now_iso(), "url": url, "watch": watch, "src": doc.get("src"),
               "title": title, "status": "", "rung": None, "pages": None,
               "chars": 0, "model": None, "tldr": None, "attempt": attempt, "err": None}

        pdf, status = download(url)
        summary, tldr, model, err = "", "", None, ""
        if pdf:
            res, status = docai_extract(pdf)
            if res:
                row["rung"] = res.get("rung")
                row["pages"] = res.get("pages")
            if status == "ok":
                text = res.get("text") or ""
                row["chars"] = len(text)
                summary, tldr, model, err = summarize(watch, title, url, text)
                row["model"] = model
                row["tldr"] = tldr or None   # never bank an empty tldr as if it were a result
                # An LLM failure is NOT an analysis. Type it so it is visible and retryable.
                status = "ok" if not err else err.split(":", 1)[0]
        row["status"] = status
        row["err"] = err or None
        append_ledger(row)

        head_name = title or url.rsplit("/", 1)[-1]
        if status == "ok":
            ok += 1
            card = (f"📄 **CB doc — {bank_label(watch)}: {head_name}**\n{url}\n{summary}\n"
                    f"TLDR: {tldr}\n"
                    f"_Paper-only intel (docai rung {row['rung']}, "
                    f"{row['pages'] or '?'}p + PolyLLM) — descriptive, no trading advice._")
        elif status in ("llm_error", "llm_empty"):
            # LOUD: this posts to #central-banks. The document was fetched and extracted but
            # never analyzed — saying nothing here is what hid a dead shim for weeks.
            llm_fail += 1
            more = (f"Attempt {attempt}/{MAX_ATTEMPTS} — will retry next run."
                    if attempt < MAX_ATTEMPTS else
                    f"Attempt {attempt}/{MAX_ATTEMPTS} — GIVING UP, this doc will not be retried.")
            card = (f"⚠️ **CB doc NOT ANALYZED — {bank_label(watch)}: {head_name}**\n{url}\n"
                    f"Extracted OK ({row['pages'] or '?'}p, {row['chars']} chars) but the LLM call "
                    f"failed: `{err}`\n{more}\n"
                    f"_Check the PolyLLM shim: `lsof -nP -iTCP:8765 -sTCP:LISTEN` — it is a launchd "
                    f"service (com.andydominguez.polyllm.http). No summary was produced._")
        else:
            failed += 1
            card = (f"📄 **CB doc — {bank_label(watch)}: {head_name}**\n{url}\n"
                    f"_Could not extract ({status}) — link only. Paper-only intel._")
        (CARDS / f"card_{i}.txt").write_text(card[:1900] + "\n")
        card_lines_for_brief.append(card)

    machine = (f"[DOCAI] date={today} new={len(todo)} ok={ok} failed={failed} "
               f"llm_fail={llm_fail} retries={retries} deferred={deferred} "
               f"total={len(latest) + sum(1 for d in todo if d['url'] not in latest)}")
    if llm_fail:
        # Not QUIET — the brief leads with the failure so the digest and any reader see it.
        brief = (f"⚠️ **CB doc analyst — {today}: {llm_fail} doc(s) NOT analyzed (LLM failure)**\n\n"
                 + "\n\n---\n\n".join(card_lines_for_brief) + f"\n\n{machine}\n")
    elif todo:
        brief = (f"📄 **CB doc analyst — {today}** ({len(todo)} new)\n\n"
                 + "\n\n---\n\n".join(card_lines_for_brief) + f"\n\n{machine}\n")
    else:
        brief = (f"QUIET cb-doc analyst — {today} no new documents "
                 f"(scanned {len(discovered)} candidate URL(s), ledger n={len(latest)})\n"
                 f"{machine}\n")
    BRIEF.write_text(brief)
    print(machine)
    return 0


if __name__ == "__main__":
    sys.exit(main())
