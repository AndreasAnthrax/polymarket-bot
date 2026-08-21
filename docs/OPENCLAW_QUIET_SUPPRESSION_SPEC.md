# Polymarket Discord organization + ALERT-only suppression — AS BUILT (2026-05-31)

Status: **IMPLEMENTED & VERIFIED.** This supersedes the earlier agent-relay draft (that approach
failed — see "Dead end" below).

## 1. Channel layout — 🎲 POLYMARKET category

Created via `~/.openclaw/mcp/discord_shim` (bot: Jarvis). Guild `1467804582339018836`.

| Channel | id | Feeds |
|---|---|---|
| `#poly-arb` | `1510838210564067468` | Polymarket morning brief, arb-monitor |
| `#poly-rewards` | `1510838211302391860` | LP-reward scan (real-path gated) |
| `#poly-signals` | `1510838212862673069` | latency-arb, directional-news, climate-baseline, crypto-toxicity |
| `#poly-tripwires` | `1510838213621715015` | **ALERT-only**: crypto-taker tripwire, NO-carry backfill |
| `#poly-forecasts` | `1510838215060361258` | OBSERVER Polymarket forecast loop |
| (category) | `1510838209167495199` | 🎲 POLYMARKET |

## 2. Existing gateway crons — re-pointed

All 8 Polymarket gateway crons were moved off `#market-wall` to the channels above with:
```
openclaw cron edit <id> --channel discord --to <new-channel-id>
```
(NOTE the syntax: `--channel` is the PLATFORM `discord`; `--to` is the channel id. `--channel <id>`
alone fails with "delivery.channel must be one of: discord, telegram".)
The traditional-markets `MARKET OBSERVER daily` cron (`9ada781f…`) was LEFT ALONE — different lane.

## 3. ALERT-only delivery for the two quiet tripwires — DIRECT, not via an agent

The two quiet jobs (`crypto-taker` daily 13:05, `no-carry backfill` Sun 14:30) post to `#poly-tripwires`
**only on ALERT**, straight from their launchd wrappers via `poly_alert_post.sh`:

```
poly_alert_post.sh <summary_file> <channel_id>
  → if first line starts with "QUIET": exit 0, post nothing.
  → else: POST file contents to the channel via discord_shim (server._req).
```

Wired into `crypto_taker_tripwire.sh` and `no_carry_backfill.sh` after they write their summary file.
Verified 2026-05-31: QUIET file → silent; simulated ALERT → posted to `#poly-tripwires` (then deleted).

## 4. Dead end (why NOT an agent-relay cron)

First attempt was a gateway cron running the `market` agent with `--announce` + a prompt to "stay silent
on QUIET." **It failed:** when the agent returns an empty final message, THIS gateway treats it as an
error and posts TWO noise messages to the channel:
> ⚠️ Cron job "…" failed: Agent couldn't generate a response.
> ⚠️ Agent couldn't generate a response. Note: some tool actions may have already been executed…

So "agent stays silent" actually *spams* the channel on every QUIET day. The relay crons (`42113cf9…`,
`5d30f07a…`) were removed. Lesson: for ALERT-only delivery, **gate deterministically in the wrapper and
post directly** — never rely on an empty agent response to mean silence.

## 5. Notes / ops
- The other 6 MARKET/OBSERVER scans post every run by design — not gated.
- Full QUIET/ALERT history stays in `crypto_taker_tripwire.log` / `no_carry_backfill.log` regardless of
  what's posted to Discord.
- Delivery uses the discord_shim's `server._req` (token from openclaw.json, audited to `audit.log`).
- Re-point a cron: `openclaw cron edit <id> --channel discord --to <channel-id>`.
- Channel ids are also in `/tmp/poly_channels.json` (this session) and this table.
