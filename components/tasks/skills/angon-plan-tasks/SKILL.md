---
name: angon-plan-tasks
description: Plan work as small, sized, dependency-ordered tasks in tasks/. Three modes — a big story/feature → a parent with planned tasks; a project blueprint → a roadmap of milestones (a chain or a DAG) with every milestone that has no unmet dependency decomposed (--roadmap); a later milestone → its tasks (--milestone <id>). Use when the user wants to plan, break down, decompose, estimate or make a roadmap from a feature, story, epic, spec or blueprint before starting work.
argument-hint: "<story or materials> | --roadmap <blueprint> | --milestone <id>"
---

# angon-plan-tasks

Input: `$ARGUMENTS`, plus anything the user attached or pasted.
This skill only **plans**: it creates task dirs with status `planned`. It does not create branches or write code.
`/angon-new-task <id>` starts a planned task later. Everything lives in `tasks/` — plans are tasks too:

```
story mode            tasks/NNNN_<story>/ (type feature, plan.md)  →  its planned tasks
--roadmap             tasks/NNNN_<project>_roadmap/ (type roadmap: roadmap.md, blueprint.md)
                        → milestones M1..Mn (type milestone; depends_on: the previous one, or the blueprint's DAG)
                          → the planned tasks of every unblocked milestone (decomposed now)
--milestone <id>      a later milestone → its planned tasks (decomposed when it becomes next)
```
Which mode:
- **`--roadmap`**: a whole-project blueprint — "make a roadmap out of it". A project description (e.g.
  `notes/project_description.md` from `/angon-start`) is a blueprint: roadmap mode, with or without the flag.
- **Story mode** (everything else): one big story/feature/epic in an existing project — "break this down so we can
  deliver it efficiently". Also the mode for the next big thing after a roadmap is finished.
- **`--milestone <id>`**: `tasks.py next` (or session start) lists a milestone under `needs_planning`.
  If the user just says "plan the next milestone", find it with `python3 .claude/angon/bin/tasks.py next`.
Steps 1–6 below are story mode; the roadmap and milestone modes reuse them as described at the end.

## 1. Read
- The materials: read the named files, fetch the URLs, read pasted text. If nothing was given, ask what the
  feature is, in one message.
- Where the tasks will come from: `chat` (described in conversation), `materials` (files/specs/URLs).
  `tracker` is reserved for a future Jira/ADO source; if the user gives tracker keys, keep them for
  `--external-ref`.
- Project context: `docs/project-map.md`, the registered contracts (`python3 .claude/angon/bin/contracts.py list`,
  shapes with `show <id>`), and the rules (`.claude/rules/angon-repo-<alias>.md`) of every repo the feature may
  touch{{#maps}}; locate code with `code_index.py query|explain`{{/maps}}.
  Use **angon-code-searcher** when you need to know where something lives. Do not read whole repos.
- What the touched repos do now: `<repo>/docs/features/README.md` and the capability files it points to (the
  hub's `docs/project/features/` for cross-repo ones); for a repo with its own specs (`· specs:` in the
  Specialists list), its specs instead (`openspec/specs/`, or Spec Kit's `specs/`). Skip what does not exist.
- Existing tasks: `tasks/tasks_map.json` — reuse or depend on planned/in-progress work instead of duplicating it.
- Open problems: `docs/project/open-problems.md` (`docs/open-problems.md` without a hub), if it exists. Each
  problem without a task that fits the feature or milestone is a candidate task: propose it in the plan, or
  say why it waits. When a task is created for it, put the task id in the problem's `task` column.
- Session name: once you know what the feature is, propose one ("Session name" in .claude/rules/angon-tasks.md):
  `/name plan_<feature_slug>`
  (`plan_<project>_roadmap`, or the milestone's task dir name for `--milestone`). Do not wait for it.

## 2. Clarify
Collect every open question in **one message**. Give a proposed answer for each, so the user can answer
"ok" or correct only some. At most 2–3 rounds; after that, record what is still open as an assumption in
plan.md. Mark an answer as the user's decision only with the user's words quoted; an "ok" to your proposal is an
"accepted proposal" (quote the "ok").

## 3. Decompose
Sizing rules (each task must satisfy all of them):
- **One reviewable PR per repo.** A task may span repos only when it is one contract change.
- **≤ 1 day of agent work**, a **single concern**. Bigger → split.
- **Contract first:** a cross-service change of a registered contract starts with a contract task on the
  provider (`"contract"`: stubs plus the regenerated source, frozen at close); the implementation tasks build
  against it with `"contract_ref"`. An unregistered boundary: the first task changes the provider's shared
  schema/types and the others depend on it.
- Prefer a **vertical slice** (thin end-to-end) over a horizontal layer when it stays small.
- **Testable acceptance criteria** for each task: observable behavior, tests that must exist and pass,
  commands to run. "Works" is not a criterion.
{{#docs}}
- **Architectural decisions made while planning** (clarifying answers that meet "When a decision needs an ADR" in
  .claude/rules/angon-docs.md, if CLAUDE.md has a "Project docs" section: read it now) are not written here:
  planning creates no repo files. Give each one to the first task that depends on it, with the acceptance
  criterion `ADR "<title>" accepted in <repo> | hub`.
{{/docs}}
- **Feature delta** (with a "Project docs" section in CLAUDE.md, or a repo with its own specs): the behavior
  the plan adds or changes, per capability: ADDED / MODIFIED / REMOVED requirements, each with its scenarios
  (GIVEN / WHEN / THEN). The acceptance criteria of each task name the scenarios it delivers ("Scenario
  <capability>/<name> passes"). Planning writes no repo files: the task that delivers a scenario writes it.
- Order by dependencies; avoid chains longer than needed — independent tasks can run in parallel.
- **Parallel tasks on one worktree repo** (`repos[].worktrees`, no monorepo parts): cut them by module/area so they
  touch disjoint files, name the area in each description and state the split in the rationale (step 4);
  root-level shared files (lockfile, CI config) belong to one task. Parts of a monorepo need no split: `next` runs
  one task per part.
- Size: S (≤ 2h), M (≤ half a day), L (≤ 1 day). Anything bigger is split.

## 4. Show the plan and wait
Show a table and wait for approval or edits. Refer to other tasks of the plan as `#<ref>` (e.g. "uses the
schema from #2"): `new-batch` rewrites those to the real ids in the memos.

| # | title | type | repos | depends on | size | acceptance |
|---|---|---|---|---|---|---|

`#` is a local number (1, 2, …) — the real task ids are allocated in step 5. Below the table: the feature
delta (if any, short: capability → requirement names, + / ~ / −), then 2–5 lines of rationale (why this cut, what is deliberately left out) and the assumptions. Change the plan until the user
approves it. Do not create anything before that.

## 5. Create — one `tasks.py new-batch` call
1. Write the approved plan as JSON to `notes/scratch/plan_<feature-slug>.json`:
   ```json
   {"source": "chat | materials",
    "parent": {"slug": "<feature-slug>", "title": "<Feature>", "description": "<one line>"},
    "tasks": [
      {"ref": 1, "slug": "<slug>", "title": "<Title>", "type": "<type>", "repos": ["<alias>"],
       "depends_on": [], "description": "<one line>",
       "goal": "<2–4 lines>", "acceptance": ["<testable criterion>", "..."],
       "context": ["<file found in step 1>", "..."], "external_ref": null}
    ]}
   ```
   - `ref` is the local `#` from the table; `depends_on` lists earlier refs (numbers) or existing task ids
     (strings like `"0007"`). List the tasks in dependency order.
   - Optional contract keys: `"contract": ["<contract id>"]` marks a contract task; `"contract_ref":
     {"<contract id>": <earlier ref> | "<id>" | "base"}` says what a task builds against (a ref joins `depends_on`).
   - Optional `"model": "opus" | "sonnet" | "haiku"`: the specialist's model for this task (hard design work →
     opus, mechanical work → sonnet); leave it out for the default.
   - To add tasks under an existing feature task, use `"parent_id": "<id>"` instead of `"parent"`.
2. Run `python3 .claude/angon/bin/tasks.py new-batch notes/scratch/plan_<feature-slug>.json`. It validates the
   whole plan before creating anything, then creates the parent (status `planned`, no branch) and the planned
   children with their memos prefilled (goal, acceptance criteria, context), and stores the plan with the real
   ids as `<parent dir>/plan.json` (also with `parent_id`; a later batch into the same parent goes to
   `plan_2.json`, …). It prints `ref → id` and the plan file.
3. Write `<parent dir>/plan.md`: the approved table with the real ids, the rationale, the assumptions,
   the answers to the clarifying questions (user decisions with the user's words quoted), and links to
   the materials (paths/URLs; copy pasted text into `<parent dir>/materials.md`).
4. With a feature delta: write it in full to `<parent dir>/features_delta.md` (per repo or hub → capability →
   ADDED / MODIFIED / REMOVED requirements with scenarios, each tagged with the `#id` of the task that delivers
   it) and add that path to the `context` of the tasks that deliver part of it.

Do not create tasks one by one with shell loops or helper scripts. `new-batch` exists so that one approved
command does it all.
{{#team}}

**Team:** `new` and `new-batch` need the team remote (the ids are allocated on its state): offline they exit 1
with nothing created; tell the user and run the same command again once the remote is reachable.
{{/team}}

## 6. Report
Show the final table with real ids, and the first task to start (`python3 .claude/angon/bin/tasks.py next
--parent <parent id>`). Offer `/angon-new-task <id>` for it. Tasks without mutual dependencies can be worked
on in parallel (different repos, or separate sessions).

---

## Roadmap mode (`--roadmap <blueprint>`)
1. **Read** the blueprint (and the project context, as in step 1). Source is `materials`.
2. **Clarify** as in step 2 — only questions that change the milestone cut (priorities, what must be demoable
   first, hard deadlines, what can wait). Always add one: **"Will other people follow this project?"**
   - If yes, propose what they need: a docs repo (hub) for project-wide docs, ADRs and the roadmap; the
     generated status page in it; `how-we-work.md`; where ADRs live; optionally a GitHub Projects mirror
     through `external_ref`.
   - These are config changes (`layout`, the `docs` component). Note them as a first task, or as a config step
     before M1.
3. **Cut milestones.** A milestone is a **demoable increment** with exit criteria a person can check (e.g.
   "compose up serves the app; a thought can be saved and listed"), typically 3–10 tasks. First decide which case
   this is (no flag: judge from the blueprint and the repos, and say which in step 2):
   - **New project** (no code yet; the blueprint gives goals, not milestones):
     - M1 is the walking skeleton: every repo builds, runs and is tested end to end with the thinnest feature;
     - each next milestone adds user-visible value on top of the previous one; order by value and risk
       (risky/unknown parts early);
     - milestones form a chain (M2 depends on M1, …); keep parallel work inside a milestone, not across them.
   - **Existing codebase, or a blueprint that already defines milestones and their dependencies**: take them as
     given — a DAG (parallel roots, a milestone may depend on several). No walking skeleton (the code already
     runs); do not re-cut or re-chain them; ask only about what is unclear (a missing exit criterion, a dependency
     the text contradicts). A milestone the blueprint marks tentative or "maybe later" becomes an `idea`
     milestone: not decomposed, never offered for planning until promoted.
   - Both: what the blueprint marks out of scope stays out — list it as "later / not planned". A planned
     milestone never depends on an `idea` milestone (it would wait silently forever): add that dependency only
     after the idea is promoted (`tasks.py update <id> --status planned`).
4. **Show the roadmap and wait:** a table (`#`, milestone, goal, exit criteria, rough size in tasks, depends
   on — several refs in a DAG), plus the rationale and assumptions. Then show **every milestone with no unmet
   dependency** decomposed (the step 4 table of story mode, one per milestone; in a new project that is M1 only).
   Wait for one approval of all of it; with more than 3 such milestones, first ask which ones to decompose now
   (the rest wait for `--milestone`). Later milestones are deliberately **not** decomposed yet: what is learned
   in the first ones changes them.
5. **Create** with `new-batch` calls:
   - roadmap + milestones: `"parent": {"slug": "<project>_roadmap", "type": "roadmap", "title": ...}` and
     one task per milestone with `"type": "milestone"`, no repos, `depends_on` = the refs from step 3 (the
     previous milestone, or the DAG's), `goal`, `acceptance` = the exit criteria, `context` = in/out of scope
     notes; an idea milestone gets `"status": "idea"`;
   - the tasks of each decomposed milestone: one call per milestone, `"parent_id": "<milestone id>"`, as in
     story mode (still no loops or scripts).
   Then write `<roadmap dir>/roadmap.md` (the milestone table with real ids and a status column, rationale,
   assumptions, the clarifying answers, "later / not planned"). If the layout has a tracked docs hub, also
   publish the roadmap there (e.g. `docs/project/roadmap.md`): no user quotes in it, and decisions as
   "Decided by: project owner, <date>, task #<id>" and `<roadmap dir>/blueprint.md` (a link to the original file,
   plus a copy of pasted or fetched content). Write each decomposed milestone's `plan.md` in its dir.
6. **Report:** the roadmap table, the tasks of each decomposed milestone, and what can start now (`tasks.py
   next`: the first task and the parallel set).

## Milestone mode (`--milestone <id>`)
Also started by itself: when `/angon-new-task` closes a milestone's last task, it announces "milestone X is
done, planning the next one" and invokes this mode. When a close unblocks several milestones (`needs_planning`
lists more than one), plan them one by one, one `--milestone <id>` run each. Nothing is created before the user approves the plan.
1. Read `<roadmap dir>/roadmap.md`, the milestone's `memo.md` (goal, exit criteria, scope), and what the
   finished milestones taught: their `plan.md`, the memos of their done tasks (Progress log, decisions) and the
   project map. The roadmap may need an update — say so before planning.
   Also show the Backlog's ideas (`tasks.py next` → `ideas`) and the ideas left under finished milestones; the
   ones the user picks for this milestone move with `tasks.py update <id> --parent <milestone id>`.
2. Continue with story mode steps 2–6 for this milestone: `"parent_id": "<milestone id>"`, its `plan.md` in
   the milestone dir. If the milestone's scope changed, update its memo and `roadmap.md` too.

## Changing an existing plan
- **Insert a milestone (or any task) into a chain:** `tasks.py new --slug <slug> --type milestone --status
  planned --parent <roadmap id> --insert-before <id>`. The new one takes `<id>`'s place: it inherits its
  dependencies, and `<id>` then depends on it. The output lists what was rewired. Then update the
  `roadmap.md` table (and the published roadmap): order, titles, version numbers of the shifted milestones.
- **Add a dependency in a DAG:** `tasks.py update <id> --depends-on <ids>` (replaces the list; a cycle is
  refused). Update the `roadmap.md` table too.
- **Split or narrow a planned task:** the old task's memo still holds the pre-split Goal and Acceptance
  criteria. Rewrite them in the same step (what stays in it, what moved to the new task id), and repoint
  `--depends-on` of the tasks that waited on the moved part.
