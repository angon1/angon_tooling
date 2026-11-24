# 0024 — Task ID scheme: external ticket prefix, child suffix

- **Status:** accepted
- **Date:** 2026-11-23
- **Decided by:** project owner, 2026-11-23, task #0156

## Context
Mode B (milestone M6): a task can come from an external board (Jira, GitHub issue, ...). The team refers to the
work by the ticket number, so the task dir, the branch and the commits should carry it. Today every task id is a
local 4-digit number (`NNNN`), allocated as `max(used) + 1` with an atomic `.ids/NNNN` reservation, and about ten
places assume 4 digits (`TASK_DIR_RE`, `name[:4]`, `\d{4}` checks, string sorts).

## Options
1. **Ticket key as the id** (`JB-3241_x`) — readable, but the key's `-` clashes with a child suffix, and the
   project key is a per-project constant that belongs in the commit format, not in every id.
2. **Ticket number as the id, children `<ticket>-N`, local NNNN unchanged** — one grammar for all ids, ticket
   tasks and local tasks live side by side, existing task dirs need no migration.
3. **Keep local ids, ticket only in `external_ref`** — no store change, but dirs and branches do not show the
   number people use.

## Decision
Option 2.
- Id grammar: `\d{4,}(-[1-9]\d*)?`; dir `<id>_slug`; branch `{type}/<id>-slug` as before.
- `tasks.py new --ticket 3241` creates `3241_slug` with `external_ref: "3241"`. The ticket is the number only; the
  project key (JB, PROJ) lives in `conventions.commit_format`.
- Every task created under a ticket-scheme task gets `<ticket>-N` (one flat suffix level, N = highest + 1) and
  inherits `external_ref`. Children of local tasks keep local NNNN ids.
- One canonical form: the root is zero-padded to 4 digits (`7` → `0007`, ticket 42 → `0042`). A ticket whose
  canonical id is already a task id or a `.ids/` reservation is refused (numeric equality), nothing created.
- Local numbering counts only local tasks (ticket-scheme dirs are excluded) and skips ids a ticket already holds,
  so ticket 3241 never moves the next local id to 3242.
- Ids sort numerically per part (`3241-2` before `3241-10`, `9999` before `10000`); for 4-digit ids the order
  is unchanged. A local id after `9999` is `10000` (the grammar has no upper bound).
- A task is ticket-scheme when its `external_ref` is a number whose canonical form is its id's root: no new
  task.json field. So a local task whose numeric `external_ref` equals its own id (a GitHub issue number that
  happens to match) is a ticket task: its children become `<id>-N`. Children of a local task that is given a ticket
  later do not inherit it (inheritance is for ticket-scheme parents only).

## Consequences
- Existing NNNN tasks keep their ids and their map/status output (tested on a copy of the golden tasks project).
- The `[{task_id}]` and `#{task_id}` commit patterns accept the child suffix. The `{ticket}` placeholder is task
  #0157.
- Ticket ids below 1000 show zero-padded (`0042_x`); the commit prefix uses `external_ref`, not the id.
- Deferred to G6: numbering for several authors creating local tasks at once, an `owner` field, and two id
  sources (two boards, or a board plus local ids from another machine) without collision.
