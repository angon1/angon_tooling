## Tasks (way of working)
All work happens inside a task. Start one with **`/angon-new-task`** (a planned one: `/angon-new-task <id>` or
`next`). Break a feature into sized, dependency-ordered tasks with **`/angon-plan-tasks`**.

- Each task has its own dir `tasks/NNNN_slug/` holding:
  - `task.json` — metadata: status, repos, branch, `touched` paths;
  - `memo.md` — always;
  - `implementation_plan.md`, `decisions.md`, `scratchpad.md` — as needed;
  - `scripts/`, `logs/`, `tmp/`.
- **Every scratch artifact of a task lives in its task dir**: helper scripts in `scripts/`, command output
  and debug dumps in `logs/`, throwaway files in `tmp/`. The user must be able to trace and re-run everything
  later. Work with no task goes to `notes/scratch/`.
- **Task metadata only through the script**: `python3 .claude/angon/bin/tasks.py`.
  - Subcommands: `new`, `new-batch <plan.json>`, `update <id> --status/--touch/--description`, `show`, `list`,
    `next`, `build-map`.
  - Planned work: `new --status planned --parent <id> --depends-on <id,id>`; `next` returns the first planned
    task whose dependencies (own and its parents') are `done`. `task.json` also holds `source` and
    `external_ref` (a tracker key).
  - Plans are tasks too: a big story is a parent task with `plan.md`; a blueprint becomes a `roadmap` task
    (`roadmap.md`) with `milestone` children, each decomposed when it becomes next. Roadmaps and milestones
    are plan containers — never started with `/angon-new-task`.
  - `tasks/tasks_map.json` is generated. Never edit it by hand.
- **Fresh base:** `./get_fresh_main.sh [repo ...]` puts repos on an up-to-date base branch (checkout, fetch,
  ff-only pull; refuses to touch anything if a repo has uncommitted changes). Use it before starting a task,
  or mid-task when you need the latest base (e.g. before rebasing). The user runs it too.
- **Recording decisions** (memo, `decisions.md`, plan.md): each decision says who made it.
  - **User decision** — only with a verbatim quote of the user's message, in the original language:
    `User decided (2026-10-01): "bez stasha, też niech będzie w project_dir"`. Task files are private
    (never in a repo), so quoting is fine.
  - **Accepted proposal** — your proposal plus the user's acceptance, quoted (`"ok"`, `"tak, zgadzam się"`).
  - **Agent decision** — your own choice, with a one-line rationale.
  Never write "the user decided" without the quote; if you cannot quote it, it is not a user decision.
- **Retrospection:** to find out what earlier work touched an area, read `tasks/tasks_map.json` first. Open a
  task dir only when it is relevant.
- **Resuming a task:** read its `task.json` and `memo.md` first.
- Naming: the task dir is `NNNN_slug_with_underscores`; the branch is `{type}/{NNNN}-slug-with-hyphens`
  (same slug, `_` → `-`), where type is one of {{task_types}}. `task.json` holds both. Commit format: `{{commit_format}}`.
- Before any commit: run the repo's test command (see Repos) and record the result in the memo.
