# 0022 — A disabled component leaves nothing: component sections and the `state` key

- **Status:** accepted; extended by [0023](0023-install-wizard-is-the-config-source.md)
- **Date:** 2026-11-22
- **Decided by:** project owner, 2026-11-22, task #0131 (plan reviewed before acceptance)
- **Amends:** ADR 0011 (component.json gets the key `state`; the deferred `optional_uses` is replaced by template
  sections). Settles the ADR 0021 open point "what a disabled package must leave behind".

## Context
Exit criterion Z8 (M5a): disabling a component removes its files, its `CLAUDE.md` text, its settings entries and
its init questions, and its runtime files have an owner and a cleanup rule. ADR 0021 makes every such check work
on components.

What render already does: managed files are removed by the manifest diff, `CLAUDE.md` and `.claude/settings.json`
are rebuilt whole from the enabled components, git hooks follow `git-guard` (and `pre-commit` follows `tasks`).
What is left behind today (probe of task #0131: render all 16 components, then without one and its dependents):
- **Text of enabled components that names a disabled one.** `CLAUDE.md` keeps `tasks.py` (git-guard,
  permissions, core's status page line), `/angon-new-task` (specialists), `contracts.py` (maps) without `tasks`,
  and `/angon-update-project-map` (core, tasks) without `maps`. Skills and agents do the same about 10 times
  (`/angon-openspec`, `/angon-update-db-map`, `/angon-ops`, `contracts.py`, `code_index.py`, `session_status.py`,
  `.claude/rules/angon-docs.md`). Templates have only `{{variable}}`, so a fragment cannot say "only with X".
- **Settings:** the `permissions` component allows `tasks.py` without `tasks`.
- **Runtime state:** nothing owns `.claude/angon/state/`. Render never touches it. `handoff_<session>.json` and
  `usage_warned_<session>.json` grow by one file per session and are never pruned (`sessions/*` prunes itself
  after a day); `*.tmp` files of an interrupted atomic write stay forever; disabling `hud` leaves `usage.json`,
  `prs.json`, `prs.started`.
- Bytecode: `<dir>/__pycache__/<stem>.*.pyc` of a removed `bin/` script stays and keeps its dir alive.

## Options
**A. Conditional text**
1. Reword every cross-mention so it names no other component. Loses information (the commit gate *is*
   `tasks.py test`).
2. One Python context variable per conditional phrase (`{{git_guard_commit_gate}}`). Each sentence moves out of
   its template into code; about 15 variables.
3. `optional_uses` in component.json (ADR 0011, deferred). Declares the edge but does not say which text to drop.
4. **A section in the template: `{{#tasks}}…{{/tasks}}`** keeps its body only when the named component is enabled.
   The text stays where it is read; one rule in `render_text`.

**B. Runtime state**
1. Each writer cleans after itself (as `sessions.touch` does). No declaration, removal of a disabled component's
   files impossible (its code is gone).
2. A manifest-tracked list of state files written by the instance at run time. Needs every writer to register.
3. **component.json `state`: glob patterns under `.claude/angon/state/`, applied by render.** Declarative, checked
   by the validator, the writer code unchanged.
4. As 3 with per-entry options (`per_session`, `max_age_days`). More schema for one age that fits all.

A first draft let `*` in a pattern mean "per-session family, ages out"; it was dropped before acceptance (one age
for every file, below): a pattern only names files.

## Decision
A.4 and B.3.

**Template sections.** In every text render applies `{{…}}` to (`claude.md`, rendered skills, agents, rules,
seed `.md` templates, and the stack files `stacks/<name>.md` filled into the specialists):
`{{#<component>}}…{{/<component>}}` keeps the body when the component is enabled, else drops it.
- The name is `[a-z0-9-]+` (component names hold `-`, e.g. `git-guard`) and must be a known component (upstream or
  local), else render stops (as an unknown variable does). A test checks every section name in the upstream tree,
  since render sees only the enabled components' texts.
- Sections are resolved first, in the source text only; then the variables are filled in. A variable value
  (`project_description`, repo `rules`) is never read as a section, and a dropped section may name a variable that
  exists only with its component (`{{db_names}}`).
- A dropped section that starts at a line start and ends at a line end is removed with its line break; a kept one
  loses the line breaks of tags that stand alone on their lines. No blank lines are left either way.
- Sections of different names nest and AND together. A stray or unclosed tag stops render. No inverted sections:
  no text is needed only when a component is off.
- Text that is not a source file (the `skills` strings of component.json, inserted as a value) has no sections and
  must not name an optional component.
- `optional_uses` is not added: optional text is a section, optional Python stays `if "x" in enabled`.

**`state` key** (ADR 0011 amended: an allowed key):
```json
"state": ["usage.json", "prs.json", "prs.started", "usage_warned_*.json", "sessions/*"]
```
- A list of patterns relative to `.claude/angon/state/` (normalized posix, no `..`, not absolute, not empty),
  matched with `fnmatch` as written. Optional; default `[]`.
- **`state/` holds only disposable, re-creatable data** (caches, throttles, warn-once markers). Anything that must
  survive goes to `tasks/`, `notes/` or `docs/`. This invariant is what makes deleting there safe.
- Several components may declare the same pattern (`sessions/*`: `hud` and `session-status` both touch
  heartbeats); a file is kept while one enabled component declares it.
- Owners today: `hud` — `usage.json`, `prs.json`, `prs.started`, `usage_warned_*.json`, `sessions/*`;
  `session-status` — `sessions/*`; `handoff` — `handoff_*.json`; `tasks` — `contracts.json`.

**Render keeps `state/` to what the enabled components declare** (also with `--dry-run`, which only reports):
- a file no enabled component declares is deleted: the state of a disabled component, a temp file of an
  interrupted write (`*.tmp`), a file of an older tooling version;
- a file not modified for 7 days (`STATE_MAX_AGE`) is deleted, whoever declares it (a dead session's marker, a
  stale cache: a stale or missing file means "no data", ADR 0012);
- empty dirs under `state/` are removed; `state/` itself stays.
Render prints one line `state: N removed` when it removes something.

**Smaller rules settled here:**
- Seeds (`docs/project-map.md` of `maps`, the `Makefile` of `ops`) belong to the project and are never deleted.
  The render that disables their component prints `kept (project-owned): <path> — seeded by <component>`.
- Removing a managed `<dir>/<stem>.py` also removes `<dir>/__pycache__/<stem>.*.pyc`.
- Project data written at run time outside `.claude/` (`tasks/`, `notes/`, `docs/index/code-index.json`,
  `docs/db/<db>/`) is the project's and stays.
- Init questions stay prose in core's `angon-init`, each gated by its package choice; `--regenerate` asks none.
  Declaring questions per component waits for the installer (M5b), which gets the first reader.

## Consequences
- A component's text says "only with X" where it is written; the leftover test (one case per optional component)
  fails on a new unguarded mention, so new cross-mentions get a section.
- `state/` holds only declared files after every render; a new state file needs its pattern in component.json,
  and a test checks the known writers' path functions against the declarations. A new writer that forgets is
  noticed when render deletes its file. A local component that writes state must declare it, or render deletes its
  files. After a tooling downgrade, files of the newer version are deleted: harmless under the invariant.
- Pruning runs only at render: between renders per-session files grow by one small file per session. Accepted:
  writer-side pruning can be added without a schema change.
- A state file older than 7 days is gone after a render; each is re-created by its writer when needed
  (`contracts.json` is recomputed at session start, the usage windows are shorter than 7 days).
- A render racing a live atomic write can delete its `*.tmp`; the writers either swallow the error (usage, PR
  cache) or fail once (`contracts.py check`). Accepted: renders are rare and writes take milliseconds.
- A session that is resumed after 7 days without activity loses its `handoff_*`/`usage_warned_*` markers and may
  be warned once more.
- The running session keeps the old `settings.json` until restart, so a disabled `hud` statusLine may recreate
  its state once; the next render removes it.
