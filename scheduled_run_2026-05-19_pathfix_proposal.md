# Path Fix Proposal — Polymarket Bot Relocation

**Date:** 2026-05-19
**Status:** Proposal only — no edits applied
**Scope:** stop the bot from being half-broken across three paths and document the new canonical home

---

## TL;DR

The live bot is at **`~/code/polymarket-bot/`**. Treat that as canonical. Everything else (the empty `~/Documents/polymarket-bot/`, the stale `~/Desktop/polymarket-bot/`, the scheduled-task SKILL.md, and at least one stale LaunchAgent plist) is referring to the wrong path. Three small fixes plus one delete clean it up.

## What I confirmed

| Path                              | State    | Evidence                                                                                                  |
|-----------------------------------|----------|-----------------------------------------------------------------------------------------------------------|
| `~/code/polymarket-bot/`          | **LIVE** | `scan_summary.txt` mtime today 2026-05-19 08:05; `paper_state.json` `last_run_at=2026-05-19T12:05:07Z`     |
| `~/Desktop/polymarket-bot/`       | STALE    | `scan_summary.txt` dated 2026-05-14 21:35; loaded with `*.bak.*` files, snapshots dbs, old reports        |
| `~/Documents/polymarket-bot/`     | GONE     | Glob returns nothing; only related artifact is an Obsidian roadmap note                                   |

`scan.sh` and `install_cron.sh` in `~/code/polymarket-bot/` both already use `$HOME/code/polymarket-bot` internally, so the **scripts themselves are correct**. What's stale is the things that *point at* the bot from the outside.

## Who's actually running the bot

The crontab does not list it — Andy confirmed. But `scan_summary.txt` was written at 08:05 today, so something IS running scan.sh. The dir contains `launchd.stdout.log` and `launchd.stderr.log`, which means it's run by a **launchd LaunchAgent**, not cron.

The stderr log is informative — it has historical entries like:

```
/bin/bash: /Users/andydominguez/Documents/polymarket-bot/scan.sh: Operation not permitted
… can't open file '/Users/andydominguez/Documents/polymarket-bot/collector_ws.py': [Errno 1] Operation not permitted
```

…which means there is (or was) a LaunchAgent plist still pointing at the old Documents path. Since today's stdout-log entry succeeded, EITHER (a) the plist was already updated to `~/code/polymarket-bot/scan.sh` and the stderr noise is historical, OR (b) there are two plists and one is still wrong. Worth checking before tomorrow's run.

## Action list

### 1. (Proposal) Update the scheduled-task SKILL.md — 4 lines

File: `/Users/andydominguez/Documents/Claude/Scheduled/polymarket-arbitrage-paper-trading-scan/SKILL.md`

Find/replace `~/Documents/polymarket-bot` → `~/code/polymarket-bot` and `/Users/andydominguez/Documents/polymarket-bot` → `/Users/andydominguez/code/polymarket-bot`. The five steps in the skill reference the path, and the recovery line at the bottom says "recommend a manual `~/Documents/polymarket-bot/scan.sh` run" — that path is dead. Also worth flipping the "8:00 AM host cron job" wording to "8:00 AM LaunchAgent" if (3) below confirms launchd.

### 2. (Diagnostic — for Andy to run, not me) Verify the LaunchAgent

```bash
launchctl list | grep -i polymarket
ls -la ~/Library/LaunchAgents | grep -i polymarket
```

For each plist found, `cat` it and check the `ProgramArguments` / `WorkingDirectory` keys point at `/Users/andydominguez/code/polymarket-bot/scan.sh`. If any still reference `Documents/polymarket-bot`, that's the stale one.

If a stale plist exists:

```bash
launchctl unload ~/Library/LaunchAgents/<stale-label>.plist
# edit or rm the plist
launchctl load ~/Library/LaunchAgents/<correct-label>.plist
```

(Don't have me automate this — the LaunchAgents directory isn't mounted to me and these are user-level daemons.)

### 3. (Decision needed) Resolve the Desktop duplicate

`~/Desktop/polymarket-bot/` last refreshed 2026-05-14 and is full of `*.bak.*` files, two `*.db` snapshots, `HANDOFF.md`, `PROGRESS_LOG.md`, and old `scheduled_run_2026-05-{01,03,04,05,07,08,09,10,11,12,13,16}.md` reports.

Three reasonable options:

- **Archive it** — `mv ~/Desktop/polymarket-bot ~/code/polymarket-bot-archive-20260519` and keep it around in case you need the historical scheduled-run reports or the snapshots DBs.
- **Cherry-pick & delete** — pull the old scheduled_run reports into `~/code/polymarket-bot/` (so the historical record lives next to the live bot) and then `rm -rf ~/Desktop/polymarket-bot`.
- **Leave it** — harmless on disk, but it's been sitting on the Desktop for weeks taking up visual space.

My recommendation is option 2 (cherry-pick the `.md` reports, then delete). I can produce a one-liner to copy them over if you want.

### 4. (Proposal) Update stale references in JARVIS/MARKET docs

`grep -r "Documents/polymarket-bot" ~/Documents` turns up 12 historical files under `~/Documents/Claude/Projects/CLAUDE_TO_JARVIS/work/proposed/…` — these are old proposed-fix bundles (ROLLBACK.md, APPLY.md, PATCH.md pairs). They're already-applied or already-archived, so the safest move is to leave them frozen as historical records. The only LIVE doc that matters is the scheduled-task SKILL.md from (1) above.

## What NOT to touch

- `scan.sh`, `install_cron.sh`, and the Python sources in `~/code/polymarket-bot/` — already correct.
- `paper_state.json` — sim is mid-window and tracking properly; don't reset.
- `trades.json` — empty is correct, leave it.
- Any of the `~/Documents/Claude/Projects/CLAUDE_TO_JARVIS/.../*.{md,diff}` historical bundles.

## Recommended order

1. Run the launchctl diagnostic in (2) and paste the output back to me; I'll tell you which plist (if any) needs editing.
2. Approve the SKILL.md edit in (1); I'll apply it.
3. Decide on the Desktop duplicate in (3); I'll execute whichever option you pick.
