# 0012 — Session HUD: statusLine module and state files

- **Status:** accepted
- **Date:** 2026-11-17
- **Decided by:** project owner, 2026-11-17, task #0066

## Context
Claude Code passes the statusLine command a JSON on stdin with the model, the context window use and (claude.ai plans
only) the rate limits. Hooks get none of the rate limits. The command runs often (event-driven with a 300 ms debounce,
plus `refreshInterval`) and a run still in flight is cancelled by the next one, so it has to be fast and must never fail.
Later tasks build on the same channel: a PR cache (#0067) and usage state with a stop-before-limit hook (#0068).

## Options
1. **Everything in `statusline.py`**, including `gh` calls — one file, but a network call per refresh is too slow and gets
   cancelled.
2. **`statusline.py` plus small state files**, one writer each. Slow data (PRs) is fetched by a detached refresher and only
   read by the statusLine; usage data comes from stdin and is written for a hook to read.
3. **A daemon** that collects the data — fast reads, but a lifecycle to start, stop and debug.

## Decision
Option 2. The module `hud` is optional and off by default. Its logic is the library `angon/hud.py`; `bin/statusline.py`
is a thin entry that prints one short line and exits 0 on any error. Task data comes only through `angon.tasks`.
State files are JSON in `.claude/angon/state/`:
- `usage.json` — writer `statusline.py` (from stdin), reader the #0068 hook;
- `prs.json` — writer a detached refresher, TTL about 60 s, reader `statusline.py`.

Writes are atomic (temp file + rename) and carry `written_at`. A stale or missing file means "no data": the HUD shows
nothing rather than a wrong number. No locks. #0066 ships the HUD (task, model, context, branch) and defines this
convention; the files themselves arrive with #0067 and #0068.

## Consequences
- Stop-before-limit works only while a statusLine runs (claude.ai plans, which are the only ones with rate limits); the
  hook fails open on stale state.
- A new HUD section is one function in `angon/hud.py` plus a test.
- Slow data never blocks a refresh; the cost is a value up to one TTL old.
- Revisit if a second writer per file appears (then a lock or a daemon) or if Claude Code exposes rate limits to hooks.
