---
name: angon-new-task
description: Start a task in this project — a planned one (`<id>`, `next`, or several ids that run in parallel) or a new ad-hoc one — set up its task dir and memo, create the branch in affected repos, then work through plan → tests first → implement → test → commit/push/PR per the repo git level → close. Use when the user asks to start/begin/open a task, ticket, feature or fix, says "ok, do it / do the next task" after angon-next, or wants to continue with the next planned task.
argument-hint: "<id> [<id> ...] | next | <type> <short-slug> <repo(s)> [— description]"
---

# angon-new-task

Start and drive a task. Arguments: `$ARGUMENTS`

## 1. Parse
**Planned task** — `$ARGUMENTS` is a task id (`7`, `0007`, `0007_slug`), several ids, or `next`:
- `next`: run `python3 .claude/angon/bin/tasks.py next` and use the returned task. If `next` is null, show
  why ready tasks are `held` (busy repo, contract) and what the planned tasks are waiting on (`waiting`). If `needs_planning` lists a milestone, say so and run
  `/angon-plan-tasks --milestone <id>` yourself (it asks for approval before creating anything). A `message`
  (backlog done, or no tasks yet): relay it as `/angon-next` does. Then stop.
- **Several ids (a parallel set):** they must not share a repo (unless `tasks.py next` lists them together in
  `parallel`: a worktree root takes several tasks), and none may depend on another (check them
  against `tasks.py next` → `parallel`; `held` says why a task is not in it). If two collide, say which and start
  them one after another instead.
  - Run steps 1–4 for each task. Show the plans together and get one approval.
  - Implement them in parallel, one specialist per repo (step 5).
  - Test, close and report each task on its own.
- A `roadmap` or `milestone` is a plan container, not work: never start one. Offer to plan it instead.
- Run `python3 .claude/angon/bin/tasks.py show <id>` and read its `memo.md`, plus the parent's `plan.md` if it has a `parent` (for a task under a
  milestone also the roadmap's `roadmap.md`).
- It must be `planned` (otherwise say so and stop) and every id in `depends_on` must be `done`. If a
  dependency is not done, tell the user which one and ask whether to start anyway.
- Type, slug, repos and branch come from `tasks.py show`. Skip the rest of this step, and in step 3 use the
  "start a planned task" path.

**Ad-hoc task** — extract the following from `$ARGUMENTS`. Do not split naively by spaces.
- **type**: one of {{task_types}}.
- **slug**: short kebab-case, 2–4 words.
- **repos**: one or more repo names from the Repos table in CLAUDE.md. Accept casual names and map them to
  the table.
- **description**: optional free text after the repos (or after `—`).

The description comes in one of three forms:
- pasted text (as above);
- a ticket number: create the task with `--ticket <number>`. Fetch its content only through the user's own
  integration in this session (e.g. a tracker MCP tool); without one, ask the user to paste the description. Never
  invent ticket content;
- a folder the user filled by hand (description, screenshots, attachments): read it, then create the task with
  `--materials <folder>` (moved into `tasks/<id>/materials/`).

If type, slug or repos are missing or ambiguous, ask for all of them in ONE message.
An `analysis` task may have no repos. It then gets no branch, and findings go into the memo only.

## 2. Pre-flight — start from a fresh base branch
Run `./angon-get-fresh-main.sh <repo> [<repo> ...]` for the affected repos, except **trunk** repos: they stay on their
base branch, and uncommitted work there is normal (don't stop for it). For each one it checks out the base
branch, fetches with `--prune` and fast-forwards; it never stashes or discards anything.
- **Exit 1 with "uncommitted changes":** nothing was changed in any repo. **Stop** and show the user the
  listed changes; never stash, reset or commit them yourself.
- **"ERROR not fast-forwardable" / fetch errors:** surface the message exactly — never retry blindly.
- **"empty repo"**: see below. **"no remote"** is fine (checkout only).

**Empty repo** (no commits yet): the
base branch doesn't exist yet, so a feature branch would have no PR target. Tell the user, and propose
bootstrapping the base branch first:
1. make a minimal first commit (e.g. a README with the repo's one-line purpose) directly on the repo's base branch (`<base>`, Repos table `branches` column);
2. ask the user to push it themselves (`! git push -u origin <base>`): the git guard blocks pushes of the base branch.

Do this only with their explicit ok. Then continue with a normal task branch.

## 3. Allocate the task
**Start a planned task:** `python3 .claude/angon/bin/tasks.py update <id> --status in_progress`. It also
starts its `planned` parents (milestone → roadmap) and lists them in `containers_started`. Then create the branch (below) and
continue with step 4 — the memo already holds the goal and acceptance criteria; extend it, do not overwrite it.
- For each `containers_not_started` entry (an `idea` or `blocked` parent), ask the user: start it
  (`tasks.py update <id> --status in_progress`), move the task to another parent
  (`tasks.py update <task> --parent <id>`), or leave it as is (it then stays outside the queue).

**New ad-hoc task:**
```
python3 .claude/angon/bin/tasks.py new --type <type> --slug <slug> --repos <r1,r2> --title "<Title>" --description "<one line>" \
    [--ticket <number>] [--materials <folder>]
```
The script prints the task dir and the branch name. It creates `task.json`, `memo.md`, `scripts/`, `logs/`
and `tmp/`, and rebuilds `tasks/tasks_map.json`.
{{#team}}

**Team:** starting a task (a claim) and `new` need the team remote: offline they exit 1 with nothing changed; tell
the user and retry once the remote is reachable. `claimed by <owner>` means another developer has it: pick another
task, or take it over only with the user's ok (`tasks.py claim <id> --take-over --reason "..."`). A take-over does
not move the old owner's code branch: fetch it in each repo (`git -C <repo> fetch` + checkout) when they pushed it.
`close` publishes the task; offline it stands (`published: false`) and the next sync publishes it.
{{/team}}

**Unmerged dependency:** when the output (of `update` or `new`) has `unmerged_dependency` (`{dir: {task, ref}}`:
a `done` dependency whose branch is not merged into the base yet), ask before creating any branch or slot. Tell the
user which task and branch it is, then ask once for this task:
- **wait:** `tasks.py update <id> --status planned`, stop, and start the task again once the dependency's PR is
  merged (`make fresh-main` first);
- **stack:** `tasks.py update <id> --status in_progress --stack`. It records `start_point` and prints `branch_dirs`
  from it, and the PR (step 7) targets the dependency's branch.
`conventions.stacked_tasks: true` in the config stacks without asking.

Then create the branch. When the output has `worktree_dirs` (git roots with `repos[].worktrees`), run
`python3 .claude/angon/bin/tasks.py worktree add <id>` once: it creates the branch in a free slot
`worktrees/<root>-<k>` for each of them and prints it; the task's work happens there, the main checkout stays on
its base branch. For every other dir in `branch_dirs` (`{dir: start}`, also printed by `update --status
in_progress` and `show`): `git -C <dir> checkout --no-track -b <branch> <start>`. The start is the repo's own base branch, or
the dependency's branch when the output has `start_point[<dir>]` (the task stacks on it; tell the user). A refusal naming "one parent only": ask the user which dependency to merge first. `branch_dirs`
lists one
dir per git root: monorepo parts of one git repo share one branch (and later one PR). A repo marked **trunk** in the Repos
table gets no branch: work on its base branch. A task whose repos are all trunk has `branch: null`.

**Session name:** once the task dir exists, propose the session name ("Session name" in
.claude/rules/angon-tasks.md), e.g. "Session name: `/name 0007_login_form`". A parallel set gets one name for all its tasks. Do not wait for it.

## 4. Memo and plan
1. Fill in the Goal and Context sections of `memo.md`. Use **angon-code-searcher** to locate the relevant code.
2. **Before planning, read `.claude/rules/angon-repo-<alias>.md` for every affected repo** (if they exist). They only load
   automatically once you touch that repo's files, so without this step the plan can contradict the stack rules.
   If the plan deliberately deviates from a rule, say so in the plan, and propose updating the rule or stack.
3. For anything bigger than a small fix, write `implementation_plan.md`: steps, files, risks, test strategy.
   Show the plan to the user and wait for approval before implementing.
   Plan code changes **test-first**: contract → declarations → failing unit tests → implementation (spelled out
   in the specialist's brief; tools from the repo's stacks). Docs-only and analysis tasks skip this.
4. Record non-obvious choices in `decisions.md` as they are made — user decisions with the user's words quoted
   ("Recording decisions" in .claude/rules/angon-tasks.md).
5. **ADR candidates** (only if CLAUDE.md has a "Project docs" section){{#docs}}: read `.claude/rules/angon-docs.md` now.
   Check the plan and the decisions against "When a decision needs an ADR" in .claude/rules/angon-docs.md and
   handle each candidate per its "ADR flow inside a task", also for a decision made later in the task. No
   candidates → say so in one line of the plan{{/docs}}.
6. **Features / specs** — only if the task changes behavior. Read what the repo says it does now: its
   `docs/features/` (with a "Project docs" section in CLAUDE.md), or its own specs (`· specs:` in the
   Specialists list). The plan includes the delta (per requirement: ADDED / MODIFIED / REMOVED, with
   scenarios); a planned task takes its part from the parent's `features_delta.md`. Then:
{{#openspec}}
   - OpenSpec repo with an "OpenSpec" section in CLAUDE.md: the delta is an OpenSpec change: run
     `/angon-openspec start <id>`;
{{/openspec}}
   - another repo with its own specs: the delta stays in the plan, and the team updates its specs;
   - otherwise the task itself writes the delta into `docs/features/` (the specialist, with the code).

## 5. Implement
- Delegate repo work to the right specialist subagent if one exists; otherwise do it directly.
  Different repos can be worked on in parallel.
- **Worktree:** a task with a `worktree` (`tasks.py show <id>`, or the `worktree add` output): the brief names its
  slot path (`worktrees/<root>-<k>/`) as where the specialist writes and runs `git -C`, never the main checkout.
- **Model:** when `tasks.py show <id>` has a `model` (sonnet, opus, haiku), pass it as the Agent tool's `model`
  parameter for the specialist. Without one, the specialist runs on its default.
- **Contracts** (config `contracts`): a brief for a task with `contract_ref` carries the contract: for
  `{"<id>": "<T>"}` the frozen path (`tasks/<T>_*/contract/...`) and the output of
  `python3 .claude/angon/bin/contracts.py show <id> --task <T>`; for `"base"` the output of
  `python3 .claude/angon/bin/contracts.py show <id>`. The specialist reads shapes there, never in the other repo.
- **Barrier:** a task whose repos hold the provider and a consumer of one contract runs the specialists in
  sequence, provider first (its committed source is what the consumer copies), unless the task has
  `contract_ref` for that contract.
- Each subagent's final report lands in `tasks/<task>/reports/<alias>_<n>.md` (a SubagentStop hook; other agents:
  `<agent_type>_<n>.md`). The hook finds the task by the task dir the brief names, so **every brief names
  `tasks/<dir>/`** (a specialist without it: the task on its repo's branch). Read the report there and link it in the
  memo; do not retell it.
- Keep all scratch work in the task dir (`scripts/`, `logs/`, `tmp/`).
- Log progress briefly in `memo.md` after every step, and log each subagent launch there (what, for which step) before waiting on it. As you go, record what you touch:
  `python3 .claude/angon/bin/tasks.py update <id> --touch <repo/path> ...`

## 6. Test
Run `python3 .claude/angon/bin/tasks.py test <id>` (one repo: `--repo <repo>`; a close check: `--check <name>`;
long suites: `run_in_background`). It runs each task repo's configured test and lint commands verbatim, records
the run in task.json and writes the result line under the memo's Tests section: never compose the test command
yourself. A repo with no test command (e.g. a docs repo) has nothing to run. Red (exit 1; the output tail is in
the JSON, the full log in `logs/`): fix it or report to the user — never commit with failing tests or lint.
A specialist runs it for its repo itself; do not re-run a green record.

## 7. Commit, push, PR (per the repo's `git` level)
What you do without asking follows each repo's `git` level ("Git rules" in CLAUDE.md).
- Before each commit: `tasks.py test <id>` is green (step 6). Message format: `{{commit_format}}`.{{commit_ticket}}
- Run them from project_dir as `git -C <repo_path> add|commit|push` (a task with a `worktree`: `git -C <slot path>`): the rendered permission rules match each
  repo's level on that form (`cd <repo> && git push` follows the strictest level of all repos).
- Stage only files belonging to this task. Never commit tooling files; task dirs, notes and docs only where the
  Layout says they are tracked (that repo's git rules apply).
- **PR:** one per git root (`branch_dirs`), body = the memo's goal, what changed, tests. project_dir is not a git repo and `gh` has no `-C`
  (`-R` alone fails there with "not a git repository"): run `cd <repo_path> && gh pr create --base <start> --head <branch> --title "..." --body-file <file>`,
  `<start>` from `branch_dirs[<dir>]` of `tasks.py show <id>` without `origin/` (the repo's base branch). A task with
  `start_point` for that root is stacked: tell the user first that merging the child merges it into the parent
  branch, not into the repo's base; prefer merging the parent first, then retarget.
- **CI:** wait for the checks with `.claude/angon/bin/prchecks <repo_path> <pr>` (polls up to 110 s, exit 2 = still pending: run it again; `gh pr checks
  --watch` is not reliable). Failed checks are part of the task: read the log (`gh run view -R <owner/repo> --log-failed`),
  fix, push again. Read-only `gh` calls accept `-R` from project_dir. Checks that never run or stay pending
  (no workflow, Actions minutes exhausted): report it once in the reply and move on; no polling loop.
- Always put the PR URL(s) in your reply to the user, with the check result.
- `gh pr edit --body-file` can fail on the "Projects (classic)" deprecation; use
  `gh api -X PATCH repos/<owner>/<repo>/pulls/<n> -F body=@<file>` instead.

## 8. Close
1. Check the memo's Acceptance criteria one by one and record the evidence. Unmet criteria → not done.
{{#db}}
   If the task added or changed a migration and the project has databases (`docs/db/README.md`), apply it
   locally and run `/angon-update-db-map <db>`.
{{/db}}
{{#docs}}
   With a "Project docs" section in CLAUDE.md: every decision in `decisions.md` that meets the ADR criteria
   has its ADR per "ADR flow inside a task" in .claude/rules/angon-docs.md, and `architecture.md` matches what
   changed (modules, data flow). Missing → write it now, in this task.
{{/docs}}
   If a decision in this task changed a repo's role or the project's scope, check the repo descriptions in
   `.claude/angon.config.json` and the project map. Propose the config update (draft → apply-config →
   render) before closing.
   A behavior change is done only with its features: the delivered requirements and scenarios are in
   `docs/features/` (and its README index){{#openspec}}, or the OpenSpec change of this task (see the memo) is closed with
   `/angon-openspec close <id>` first{{/openspec}}.
2. Run `python3 .claude/angon/bin/tasks.py update <id> --description "<final one-line summary of what changed>"`,
   then `python3 .claude/angon/bin/tasks.py close <id>`. Close is the only way to `done`. Uncommitted work on a
   task branch fails it (`uncommitted`). For every repo with a diff it needs a green `tasks.py test` record at the
   branch HEAD (test, lint, and each `close_checks` entry whose paths match), a test-path change next to a code
   change, an `openspec/` (`specs/`) change in a spec repo, and (specialists component, code change) a specialist report with a `## Tests` section captured on the task branch;
   with contracts it also runs their checks. Red (exit 1, nothing written): run what it names, fix, close again.
   Pass `--additive <contract> --reason "..."` only for an additive provider source change, and
   `--skip <check> --reason "..."` only when that check cannot apply or run here; `test`, `lint` and
   `uncommitted` are never skipped. A breaking change needs a new contract task. A task with a `worktree`: commit
   and push first; green close then removes its slots (never forced: a dirty slot refuses close; the branch stays).
   `abandoned` or `blocked` stay on `update <id> --status ...`; an abandoned task is never closed and keeps its slot
   (`tasks.py worktree remove <id>` when its work is not wanted). The output ends with `after_close`.
   `after_close.replan` not empty → resolve each task as the "Replan" step of `/angon-next` says; never leave
   one.
3. **Cleanup:** as "Keep project_dir clean" in .claude/rules/angon-tasks.md says; record the removals in the memo's
   Progress log.
4. **Parent complete** (`after_close.parent_complete` is set):
   - For a milestone: check its exit criteria (memo) and record the evidence. Then close it with
     `tasks.py close <id>`.
   - If the roadmap's `roadmap.md` has a status column, update that milestone's row.
   - Repeat one level up: the roadmap is done when all its milestones are.
5. **What's next.** Don't wait to be asked:
   - **A milestone was just closed** and the new `after_close.needs_planning` lists milestones: say
     "milestone <name> is done — planning the next one: <name>" (with several, say which are now unblocked),
     then invoke `/angon-plan-tasks --milestone <id>` for the first right away; the others follow after its
     approval, in the order the user picks. The planning skill shows its plan and waits for approval.
   - **Otherwise:** name the `after_close.parallel` set (one line each, as `/angon-next` does) and ask
     whether to start it, unless a `Standing orders` line covers starting the next task (see `/angon-next`):
     then name that order and start it. A standing order never widens a repo's git level and never allows a merge.
6. Report to the user: what changed (per repo), the test results, the branch(es), the PR link(s) with their
   check status, and what is left. Branch, PR link and CI state come from the output of
   `python3 .claude/angon/bin/tasks.py pr-state <id>`, never from memory.
