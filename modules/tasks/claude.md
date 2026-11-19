## Tasks (way of working)
All work happens inside a task. The user should not need command names:
- **"What is next?" / "where are we?"** (or a fresh session) → **`/angon-next`**. It shows the queue: the
  next task, or several that can run in parallel, with one line why each.
- **"Ok, do it" / "do the next task"** → **`/angon-new-task`** with the proposed task(s) (`next`, or the
  ids).
- A new feature or story → **`/angon-plan-tasks`** breaks it into sized, dependency-ordered tasks.
- When a milestone's last task closes, plan the next milestone yourself (the close step of
  `/angon-new-task` says how). Do not wait to be asked.
- **Session name.** When a session starts real work (a task started or resumed, a plan begun), propose a
  session name once, so the user can find the session later. Give the ready command on its own line:
  `/name <name>` (alias of `/rename`; only the user can run it, never wait for it). The name is snake_case:
  - one task → its task dir name (`0007_login_form`);
  - a parallel set → the ids plus a common slug (`0007_0008_auth_forms`);
  - planning → `plan_<slug>` (the parent task dir name once it exists);
  - work with no task → 2–4 words describing it.
  Skip it if the session already has a name or you proposed one before in this session.

Task dirs and files:
- Each task has its own dir `tasks/NNNN_slug/` holding:
  - `task.json` — metadata: status, repos, branch, `touched` paths;
  - `memo.md` — always;
  - `implementation_plan.md`, `decisions.md`, `scratchpad.md` — as needed;
  - `scripts/`, `logs/`, `tmp/`.
- **Every scratch artifact of a task lives in its task dir**: helper scripts in `scripts/`, command output
  and debug dumps in `logs/`, throwaway files in `tmp/`. The user must be able to trace and re-run everything
  later. Work with no task goes to `notes/scratch/`.

Task metadata only through the script `python3 .claude/angon/bin/tasks.py`:
- **Subcommands:** `new`, `new-batch <plan.json>`, `update <id> --status/--touch/--description/--repos`,
  `close <id>` (the only way to `done`), `show`, `list`, `next`, `build-map`, `cleanup`, `pr-state <id>` (branch,
  PR and CI state from git and gh: paste it, never state them from memory).
- **Repos** are names or aliases from the Repos table; they are stored as names. `update --repos` replaces
  the list. The branch is derived when the task gets a repo that takes task branches, and cleared when it has
  none. The memo header follows.
- **Planned work:** `new --status planned --parent <id> --depends-on <id,id>`.
  - `next` returns the first planned task whose dependencies (own and its parents') are `done` and that can
    start now, every `ready` task with a reason, the `parallel` set (ready tasks that touch no repo of an
    `in_progress` task, share no repo and, with `contracts`, have no contract conflict: ADR 0013) and `held`
    (`{id: reason}` for the other ready tasks).
  - `close <id>` also prints `after_close`: a parent whose tasks are now all finished, and
    the queue.
  - `task.json` also holds `source`, `external_ref` (a tracker key) and, for contracts (ADR 0013),
    `contract` / `contract_ref` (`new|update --contract`, `--contract-ref <id>=<task|base>`; batch keys of the same
    name; a ref is added to `depends_on`).
- **Contracts** (config `contracts`): read a contract's shape with `python3 .claude/angon/bin/contracts.py
  list | show <id> [--path PREFIX] [--task NNNN] | who-consumes <id>` instead of the other repo's code;
  `diff <id> [--task NNNN]` classifies a change (additive, breaking), `check [--task NNNN]` compares copies with
  their source (`--task`: the close checks).
- **Ideas:** a suggestion that is not decided, or needs planning before anyone can start it ("later we could
  …", a follow-up from a report): `new --status idea`. `next` lists it under `ideas` and never as ready;
  `update <id> --status planned` turns it into work once it is decided and clear enough.
- **Plans are tasks too.**
  - A big story is a parent task with `plan.md`.
  - A blueprint becomes a `roadmap` task (`roadmap.md`) with `milestone` children, each decomposed when it
    becomes next.
  - Roadmaps and milestones are plan containers: never started with `/angon-new-task`.
- **Generated files** (never edit them by hand): `build-map` (run by every change) writes
  `tasks/tasks_map.json` and the status page (see Layout).
- **`cleanup`** lists cleanup candidates in project_dir (stray files, `notes/scratch/`, `tmp/` of finished
  tasks, `logs/` of finished tasks over 5 MB without a `logs/KEEP` note). Plain `cleanup` deletes nothing;
  `cleanup --delete <paths>` removes the listed candidates (a path that is not a candidate refuses the whole call;
  top-level directories are listed but decided by hand).

Workflow rules:
- **Fresh base:** `./angon-get-fresh-main.sh [repo ...]` puts repos on an up-to-date base branch (checkout, fetch,
  ff-only pull). It refuses to touch anything if a repo has uncommitted changes. Use it before starting a
  task, or mid-task when you need the latest base (e.g. before rebasing). The user runs it too.
- **Recording decisions** (memo, `decisions.md`, plan.md): each decision says who made it.
  - **User decision** — only with a verbatim quote of the user's message, in the original language:
    `User decided (2026-10-01): "bez stasha, też niech będzie w project_dir"`. Task files are private, so
    quoting is fine. Files tracked in a repo (docs, ADRs) never quote the user: write
    `Decided by: project owner, <date>, task #<id>` there.
  - **Accepted proposal** — your proposal plus the user's acceptance, quoted (`"ok"`, `"tak, zgadzam się"`).
  - **Agent decision** — your own choice, with a one-line rationale.
  Never write "the user decided" without the quote; if you cannot quote it, it is not a user decision.
- **A decision that changes a repo's role or the project's scope** (e.g. "ingest no longer posts to api")
  outdates the descriptions the tooling renders: CLAUDE.md, specialist descriptions, maps. Propose the
  update together with the decision: a config draft (`description`, `project_description`, repo `rules`)
  plus apply-config and render, then `/angon-update-project-map` if the flow changed.
- **Retrospection:** to find out what earlier work touched an area, read `tasks/tasks_map.json` first. Open a
  task dir only when it is relevant.
- **Resuming a task:** run `tasks.py show <id>` and read its `memo.md` first.
- **Naming:** the task dir is `NNNN_slug_with_underscores`. The branch is
  `{type}/{NNNN}-slug-with-hyphens` (same slug, `_` → `-`), where type is one of {{task_types}}. `task.json`
  holds both.
- **Commits:** format `{{commit_format}}`. Before any commit, run `tasks.py test <id>`: it runs the configured
  test and lint commands verbatim and records the result in task.json and the memo; close requires it.
- **Keep project_dir clean.** At the close of every task and before a switch to a new session:
  - copy the logs the memo cites into the task's own `logs/` first;
  - run `tasks.py cleanup` and show the user one list; for `logs/` over 5 MB ask: delete, or keep for good
    (`logs/KEEP` with the reason);
  - after the user's one ok delete with `tasks.py cleanup --delete <paths>` and record what was removed in the
    memo; if it refuses a path, analyse what that path is and suggest to the user what to do with it;
  - never delete anything inside a repo, env files or data volumes this way.
