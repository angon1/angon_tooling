---
name: angon-plan-tasks
description: Turn a feature description and/or materials (files, pasted specs, URLs, docs) into a set of small, sized, dependency-ordered tasks — a parent feature task with plan.md plus planned child task dirs. Use when the user wants to plan, break down, decompose or estimate a feature, an epic, an MVP or a spec before starting work.
argument-hint: "<feature description | path(s) to materials>"
---

# angon-plan-tasks

Plan a feature as small tasks. Input: `$ARGUMENTS`, plus anything the user attached or pasted.
This skill only **plans**: it creates task dirs with status `planned`. It does not create branches or write code.
`/angon-new-task <id>` starts a planned task later.

## 1. Read
- The materials: read the named files, fetch the URLs, read pasted text. If nothing was given, ask what the
  feature is, in one message.
- Where the tasks will come from: `chat` (described in conversation), `materials` (files/specs/URLs).
  `tracker` is reserved for a future Jira/ADO source; if the user gives tracker keys, keep them for
  `--external-ref`.
- Project context: `docs/project-map.md` and `docs/api-contracts.md` if they exist, plus the repo map
  (`docs/repos/<alias>.md`) and rules (`.claude/rules/<alias>.md`) of every repo the feature may touch.
  Use **angon-code-searcher** when you need to know where something lives. Do not read whole repos.
- Existing tasks: `tasks/tasks_map.json` — reuse or depend on planned/in-progress work instead of duplicating it.

## 2. Clarify
Collect every open question in **one message**. Give a proposed answer for each, so the user can answer
"ok" or correct only some. At most 2–3 rounds; after that, record what is still open as an assumption in
plan.md. Mark answers as decided by the user only when the user actually said so.

## 3. Decompose
Sizing rules (each task must satisfy all of them):
- **One reviewable PR per repo.** A task may span repos only when it is one contract change.
- **≤ 1 day of agent work**, a **single concern**. Bigger → split.
- **Contract first:** a cross-service change starts with a contract task that updates
  `docs/api-contracts.md` (and the shared schema/types, if any); the implementation tasks depend on it.
- Prefer a **vertical slice** (thin end-to-end) over a horizontal layer when it stays small.
- **Testable acceptance criteria** for each task: observable behavior, tests that must exist and pass,
  commands to run. "Works" is not a criterion.
- Order by dependencies; avoid chains longer than needed — independent tasks can run in parallel.
- Size: S (≤ 2h), M (≤ half a day), L (≤ 1 day). Anything bigger is split.

## 4. Show the plan and wait
Show a table and wait for approval or edits:

| # | title | type | repos | depends on | size | acceptance |
|---|---|---|---|---|---|---|

`#` is a local number (1, 2, …) — the real task ids are allocated in step 5. Below the table: 2–5 lines of
rationale (why this cut, what is deliberately left out) and the assumptions. Change the plan until the user
approves it. Do not create anything before that.

## 5. Create (through tasks.py only)
1. The parent feature task (no repos, so no branch):
   ```
   python3 .claude/angon/bin/tasks.py new --type feature --slug <feature-slug> --title "<Feature>" --status planned --source <chat|materials> --description "<one line>"
   ```
   Write `<parent dir>/plan.md`: the approved table (with the real task ids), the rationale, the assumptions,
   and links to the materials (paths/URLs; copy pasted text into `<parent dir>/materials.md`).
2. Each child, in dependency order, so that `--depends-on` can use the ids just allocated:
   ```
   python3 .claude/angon/bin/tasks.py new --type <type> --slug <slug> --repos <r1,r2> --title "<Title>" --status planned --parent <parent id> --depends-on <id,id> --source <chat|materials> [--external-ref <KEY>] --description "<one line>"
   ```
3. Prefill each child's `memo.md`: the Goal (2–4 lines), the **Acceptance criteria** from the table, and
   Context pointers (the parent's plan.md, the relevant map sections, files found in step 1). Keep it short —
   the task's own session does the detailed planning.

## 6. Report
Show the final table with real ids, and the first task to start (`python3 .claude/angon/bin/tasks.py next
--parent <parent id>`). Offer `/angon-new-task <id>` for it. Tasks without mutual dependencies can be worked
on in parallel (different repos, or separate sessions).
