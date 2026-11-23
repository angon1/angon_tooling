---
name: angon-openspec
description: Run the OpenSpec part of a task in a repo with "spec": "openspec" — start the change, brief the specialist with it, validate and archive it at close — or answer questions about that repo's specs and active changes. Use when a task changes behavior in an OpenSpec repo, or the user asks about its specs or changes.
argument-hint: "start|status|close <task id> [repo alias]"
---

# angon-openspec

The OpenSpec flow inside an angon task. Arguments: `$ARGUMENTS`
CLI: `{{openspec_command}}`. Always run it inside the repo (`cd <repo_path> && {{openspec_command}} ...`).
The CLI changes fast: if a command or flag below fails, check `{{openspec_command}} <command> --help` and adapt;
note the difference in `notes/angon_feedback.md`.

## 0. CLI check (once per session)
`{{openspec_command}} --version`. Missing → tell the user, in one message:
- it needs Node >= 20.19;
- install: `npm install -g @fission-ai/openspec@<version>` (or set `"openspec": {"command": "npx -y
  @fission-ai/openspec@<version>"}` in the config draft, apply, render);
- until then the task goes on without a change dir: the specialist reports the spec delta, and the memo keeps
  it under "Spec delta".

Never install it yourself, never run `openspec init` or `openspec update` (they write into the repo; that is a
normal task with the user's ok).

## start <task id> [repo]
In `/angon-new-task` step 4, for each OpenSpec repo where the task changes behavior, after the task branch
exists:
1. Read what is there: `{{openspec_command}} list --json` (active changes; an existing one for this work →
   reuse it, don't create a second) and the specs of the touched capabilities (`openspec/specs/<cap>/spec.md`).
2. `{{openspec_command}} new change <slug>` (the task slug in kebab-case).
3. Fill the artifacts in the order the CLI gives: `{{openspec_command}} status --change <slug> --json` shows
   what is missing, `{{openspec_command}} instructions <artifact> --change <slug>` how to write each one. Base
   the spec deltas on the memo's goal and acceptance criteria: each acceptance criterion maps to a scenario.
   Writing the artifacts is plan-only work: do it yourself, or in the specialist's plan-only pass.
4. `{{openspec_command}} validate <slug> --strict`. Fix until it passes.
5. In `memo.md`: `OpenSpec change: <repo>/openspec/changes/<slug>/` under Context. Show the user the proposal
   and the deltas (short), with the rest of the plan. Wait for approval.

## Brief (step 5 of /angon-new-task)
Name the change dir in the specialist's brief: "implement `openspec/changes/<slug>/tasks.md` in order, tick
each item, keep the code consistent with the spec deltas; a missing or wrong delta is a finding: report it,
don't edit specs".

## status
`{{openspec_command}} list --json` and `{{openspec_command}} status --change <slug> --json` per repo: which
changes are active, how many `tasks.md` items are done. Answer in a few lines.

## close <task id>
In `/angon-new-task` step 8, before the task is marked done:
1. Every item of `tasks.md` is ticked, or the memo says why not.
2. `{{openspec_command}} validate <slug> --strict` passes.
3. `{{openspec_command}} archive <slug> --yes`: it merges the deltas into `openspec/specs/` and moves the change
   to `changes/archive/`. Run it on the task branch and commit it with the task (per the repo's git level),
   so the merged PR carries the updated specs.
4. The memo's close notes: "OpenSpec: <slug> archived; specs changed: <capabilities>".

A task that is abandoned: leave the change unarchived and say so in the memo; the user decides whether to delete
it.
