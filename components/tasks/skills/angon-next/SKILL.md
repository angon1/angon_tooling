---
name: angon-next
description: Say where the project stands and what to do next. Shows the work in progress and the queue: the next task, or several that can run in parallel, one line why each. Then starts them on "ok". Use when the user asks what is next, what is in the queue, where we are, what to work on, or to resume/continue, and at the start of a fresh session that has no hand-written prompt.
argument-hint: "[--parent <id>]"
---

# angon-next

Orient yourself from the files, then propose the next step. Arguments: `$ARGUMENTS`

## 1. Read (cheap, in this order)
1. The `[angon status]` block from session start, if this session has one.{{#session-status}} Otherwise run
   `python3 .claude/angon/hooks/session_status.py < /dev/null`.{{/session-status}}
2. `python3 .claude/angon/bin/tasks.py next` (add `--parent <id>` if given). It returns:
   - `next`: the first ready task that can start now (null when every ready task is held);
   - `ready`: every ready task with a `why`;
   - `parallel`: the ready tasks that can start now together: no repo of an `in_progress` task (1 agent per
     repo), no shared repo, no contract conflict (ADR 0013);
   - `held`: `{id: reason}` for every other ready task (`repo api busy (0059 in progress)`,
     `shares repo web with 0061`, `contract items with 0083 (no shared frozen ref)`);
   - `waiting`: what the rest wait on;
   - `replan`: tasks whose dependency is abandoned or missing (they never become ready by themselves);
   - `needs_planning`: milestones without tasks;
   - `ideas`: suggested tasks that are not planned yet (status `idea`).
   - `message`: only on an empty queue (nothing ready, waiting or to plan; ideas aside) or with no tasks at all.
{{#team}}
   - `also_in_progress` (other developers' in-progress tasks: they never hold yours) and `overlaps` (warnings: a
     shared repo or touched path).
   - `stale_since` and `sync_error`: only when `next` could not pull the team repo; the queue is the local state
     as of that time: say so in one line.
{{/team}}
3. Work in progress: for each `in_progress` or `blocked` task, read its `memo.md` (Goal, Progress log) and its
   newest `handoff_*.md`, if there is one. Also the newest `handoff_*.md` in the dir of each milestone in
   `needs_planning` (planning work handed off before the milestone had tasks). Read nothing else of those dirs.
   For each of those tasks with a branch, run `python3 .claude/angon/bin/tasks.py pr-state <id>` and show its
   output: branch, PR and CI state come from it, never from memory.
4. The roadmap, only if one exists: the status page (see Layout in CLAUDE.md) and the active milestone's
   `plan.md`. Skim them, don't summarize them back.
5. Open problems: `docs/project/open-problems.md` (`docs/open-problems.md` without a hub), if it exists. Note
   every problem whose `task` column is empty: that is the backlog.

## 2. Answer in a few lines (the user's language)
- **In progress** (if any): task, one-line state from its memo or handoff, and the next step from the
  handoff. Unfinished work comes first: propose continuing it before starting anything new.
- **Queue:** the `parallel` set, one line each: `NNNN title — why (repos)`.
  - One task: "the next task is …".
  - Several: "these can run in parallel: …". They touch different repos and do not depend on each other.
  - Mention how many other tasks are ready and how many are waiting, in one line.
  - `held` with a busy repo or a contract reason: one line each, `NNNN — <reason>`. A contract reason clears
    when the contract task is done and both tasks point at it (or at `base`) with `contract_ref`.
{{#team}}
  - `also_in_progress`: one line, "Also in progress: NNNN (owner; repos), …"; each of `overlaps` on its own line,
    so the user can talk to that developer before starting.
{{/team}}
- **Replan** (if `replan` is not empty), before the queue: one line per task, "NNNN depends on abandoned/missing
  MMMM". Ask the user, for each: remove the dependency (the work is dropped for good) or repoint it to the
  replacement task; then `tasks.py update NNNN --depends-on <new list>`. Never leave one.
- **Nothing ready:**
  - a milestone needs planning → say so, and offer to plan it (`/angon-plan-tasks --milestone <id>`);
  - otherwise say what the planned tasks wait on (`waiting`);
  - an empty queue has `message` ("backlog done, waiting for new tasks"): relay it in one line and offer
    `/angon-plan-tasks` or a new task;
  - no tasks at all has `message` "no tasks yet: …": relay it and offer `/angon-plan-tasks --roadmap
    notes/project_description.md` when that file exists, else `/angon-new-task` or a plan from a description.
- **Ideas** (if any): one line, "N ideas: NNNN title, …". Never start one from here: it becomes work with
  `tasks.py update <id> --status planned --type <type> --repos <a,b>` (type and repos when it has none; after a
  plan-only pass or `/angon-plan-tasks`, when it needs one). New ideas sit under the Backlog; one moves to a
  milestone only when the user agrees: `tasks.py update <id> --parent <milestone id>`.
- **Open problems** (if any has no task): one line, "N open problems without a task: OP-x, OP-y", and offer
  to plan them (as tasks in the active milestone, or at the next milestone planning). Don't solve them here.
- Anything from the status block that needs attention: a dirty repo, a branch that doesn't match its task, a
  stale instance or db map, the `envs/` leftover.
- End with one question: "Start <id> (or the parallel set)?" — unless a line under `Standing orders` in the
  status block (the in-progress milestone memo's `## Standing orders`) covers starting the next task: then name
  that order in one line and go on with step 3 without asking.

## 3. On "ok" / "do it" / "rób"
Invoke `/angon-new-task` with exactly what you proposed:
- one task → `/angon-new-task <id>`;
- the parallel set → `/angon-new-task <id> <id> ...`;
- continuing in-progress work → resume that task: read its memo and handoff, and continue from the
  handoff's next step.

When resuming in-progress work, propose the session name first ("Session name" in .claude/rules/angon-tasks.md):
`/name <task dir name>`.
For a new task, `/angon-new-task` proposes it.

If the user picks a different task, start that one. Never start anything before the user's go (a standing order
that covers it counts as the go).
