---
name: angon-new-task
description: Start a task in this project — either a planned one (`<id>`, from angon-plan-tasks) or a new ad-hoc one — set up its task dir and memo, create the branch in affected repos, then work through plan → implement → test → (commit on request) → close. Use when the user asks to start/begin/open a task, ticket, feature or fix, or to continue with the next planned task.
argument-hint: "<id> | next | <type> <short-slug> <repo(s)> [— description]"
---

# angon-new-task

Start and drive a task. Arguments: `$ARGUMENTS`

## 1. Parse
**Planned task** — `$ARGUMENTS` is a task id (`7`, `0007`, `0007_slug`) or `next`:
- `next`: run `python3 .claude/angon/bin/tasks.py next` and use the returned task. If `next` is null, show
  what the planned tasks are waiting on (`waiting`); if `needs_planning` lists a milestone, offer
  `/angon-plan-tasks --milestone <id>`; then stop.
- A `roadmap` or `milestone` is a plan container, not work: never start one. Offer to plan it instead.
- Read its `task.json` and `memo.md`, plus the parent's `plan.md` if it has a `parent` (for a task under a
  milestone also the roadmap's `roadmap.md`).
- It must be `planned` (otherwise say so and stop) and every id in `depends_on` must be `done`. If a
  dependency is not done, tell the user which one and ask whether to start anyway.
- Type, slug, repos and branch come from `task.json`. Skip the rest of this step, and in step 3 use the
  "start a planned task" path.

**Ad-hoc task** — extract the following from `$ARGUMENTS`. Do not split naively by spaces.
- **type**: one of {{task_types}}.
- **slug**: short kebab-case, 2–4 words.
- **repos**: one or more repo names from the Repos table in CLAUDE.md. Accept casual names and map them to
  the table.
- **description**: optional free text after the repos (or after `—`).

If type, slug or repos are missing or ambiguous, ask for all of them in ONE message.
An `analysis` task may have no repos. It then gets no branch, and findings go into the memo only.

## 2. Pre-flight — start from a fresh base branch
Run `./get_fresh_main.sh <repo> [<repo> ...]` for the affected repos. For each one it checks out the base
branch, fetches with `--prune` and fast-forwards; it never stashes or discards anything.
- **Exit 1 with "uncommitted changes":** nothing was changed in any repo. **Stop** and show the user the
  listed changes; never stash, reset or commit them yourself.
- **"ERROR not fast-forwardable" / fetch errors:** surface the message exactly — never retry blindly.
- **"empty repo"**: see below. **"no remote"** is fine (checkout only).

**Empty repo** (no commits yet): the
base branch doesn't exist yet, so a feature branch would have no PR target. Tell the user, and propose
bootstrapping the base branch first:
1. make a minimal first commit (e.g. a README with the repo's one-line purpose) directly on `{{base_branch}}`;
2. push it.

Do this only with their explicit ok. Then continue with a normal task branch.

## 3. Allocate the task
**Start a planned task:** `python3 .claude/angon/bin/tasks.py update <id> --status in_progress`. If it has a
parent (or grandparent: milestone → roadmap) whose status is `planned`, set it to `in_progress` too. Then create the branch (below) and
continue with step 4 — the memo already holds the goal and acceptance criteria; extend it, do not overwrite it.

**New ad-hoc task:**
```
python3 .claude/angon/bin/tasks.py new --type <type> --slug <slug> --repos <r1,r2> --title "<Title>" --description "<one line>"
```
The script prints the task dir and the branch name. It creates `task.json`, `memo.md`, `scripts/`, `logs/`
and `tmp/`, and rebuilds `tasks/tasks_map.json`.

Then, for each affected repo: `git -C <repo> checkout -b <branch>`.

## 4. Memo and plan
1. Fill in the Goal and Context sections of `memo.md`. Use **angon-code-searcher** to locate the relevant code.
2. **Before planning, read `.claude/rules/<alias>.md` for every affected repo** (if they exist). They only load
   automatically once you touch that repo's files, so without this step the plan can contradict the stack rules.
   If the plan deliberately deviates from a rule, say so in the plan, and propose updating the rule or profile.
3. For anything bigger than a small fix, write `implementation_plan.md`: steps, files, risks, test strategy.
   Show the plan to the user and wait for approval before implementing.
4. Record non-obvious choices in `decisions.md` as they are made — user decisions with the user's words quoted
   (the decision rule in CLAUDE.md).

## 5. Implement
- Delegate repo work to the right specialist subagent if one exists; otherwise do it directly.
  Different repos can be worked on in parallel.
- Keep all scratch work in the task dir (`scripts/`, `logs/`, `tmp/`).
- Log progress briefly in `memo.md`. As you go, record what you touch:
  `python3 .claude/angon/bin/tasks.py update <id> --touch <repo/path> ...`

## 6. Test
Run each affected repo's test command (from the Repos table in CLAUDE.md) and record the results in the memo's
Tests section. If tests fail, fix them or report to the user — never commit with failing tests.

## 7. Commit (only when the user asks)
- Commit message format: `{{commit_format}}`.
- Stage only files belonging to this task. Never commit task dirs, notes or tooling.
- Never push without an explicit ask. Never merge.

## 8. Close
1. Check the memo's Acceptance criteria one by one and record the evidence. Unmet criteria → not done.
   If the task added or changed a migration and the project has databases (`docs/db/README.md`), apply it
   locally and run `/angon-update-db-map <db>`.
2. Run `python3 .claude/angon/bin/tasks.py update <id> --status done --description "<final one-line summary of what changed>"`.
   Use `abandoned` or `blocked` instead of `done` where that fits.
3. If the task has a parent: if no child of the parent is left unfinished (`list`), set the parent to `done`
   — for a milestone, first check its exit criteria (memo) and record the evidence; then go one level up
   (the roadmap is done when all its milestones are). Then run `python3 .claude/angon/bin/tasks.py next` and
   name the next ready task, or the milestone that now needs planning (`/angon-plan-tasks --milestone <id>`).
4. Report to the user: what changed (per repo), the test results, the branch(es), and what is left.
