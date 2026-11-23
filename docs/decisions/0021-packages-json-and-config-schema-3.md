# 0021 — packages.json and config schema 3

- **Status:** accepted; extended by [0023](0023-install-wizard-is-the-config-source.md)
- **Date:** 2026-11-22
- **Decided by:** project owner, 2026-11-22, task #0137 (plan reviewed before acceptance); the Part A choices
  (stacks, tech) by the project owner, 2026-11-22, task #0130
- **Extends:** ADR 0010 (settles its open points "packages" and "stack names two things")

## Context
ADR 0010 step 4 renames the concepts users write in the config: stack profiles become stacks, modules become
components grouped in packages. Schema 2 had a flat `modules` list of the 16 components, `repos[].profiles`
(knowledge files) and `repos[].stack` (detected technology tokens), so "stack" named two things and a new user had
to pick 14 components one by one. The installer (M5b) needs a few named choices, not 16 switches.

Both parts of the change land under one unreleased schema bump (3): Part A (task #0130) renamed the repo keys,
Part B (task #0137) replaced `modules`. No release was cut between them.

## Options
1. **Keep `modules`, add packages as an installer-only list.** No schema change, but the config the user reads
   still lists 14 names and the installer has to reverse-map them.
2. **`packages` only.** Short, but cannot express a local component or a set that no package covers.
3. **`packages` (packages and presets) plus `components` (single components), resolved to a set.** Short for the
   common case, exact when needed.
4. **A separate `preset` key with `add`/`exclude` lists.** More keys and an exclusion semantics for little gain.

## Decision
Option 3.

**packages.json** (tooling root; upstream only, never overlaid by `angon_local/`):
```json
{"packages": {"<name>": {"description": "...", "components": ["..."]}},
 "presets":  {"<name>": {"description": "...", "packages": ["..."]}}}
```
- Packages: `tasks` (tasks, handoff, session-status, feedback), `guards` (git-guard, tmp-guard, permissions),
  `specialists`, `maps`, `docs`, `environment` (env), `services` (ops), `databases` (db), `statusline` (hud),
  `openspec`. One preset: `recommended` = tasks, guards, specialists, maps, docs, environment, services. A preset
  such as `full` is added only when a consumer needs it.
- Invariants, checked by `angon/packages.py` on every render and apply-config and by a test: every upstream
  component except `core` is in exactly one package; `core` is in none (always on); presets name existing
  packages; package and preset names are disjoint; a component's `requires` come earlier in the declaration order.

**Config schema 3:**
- `packages` is required: a list (may be empty) of package or preset names. No default: a missing key or a typo
  must not render a near-empty instance and remove the files of the previous one.
- `components` is optional (default `[]`): single components, e.g. a local one from `angon_local/components/`.
- `modules` is gone: a config that still has it stops with the edit.
- The config is a **set**: presets expand to packages, packages to components, plus `components`, plus everything
  they `require`. Render order is canonical: `core`, the packaged components in `packages.json` order, the rest
  (local components) by name, requires before dependents. Any spelling of the same set renders byte-identical, so
  order in the config means nothing and duplicates are harmless.
- Packages are **config and installer sugar**. Everything downstream (render conditionals, the manifest, the
  instance readers, the removal rules of a disabled package, `doctor`) works on components, never on packages. A
  package is "on" when all its components are enabled. `requires` may cross packages (guards, services,
  statusline and openspec need `tasks`; services and databases need `env`): `discover` reports each package's
  `needs` computed from `requires`, nothing is declared twice, and a test pins today's cross-package edges.
- Presets and packages are **live**: they are resolved at every render, so a tooling upgrade that adds a component
  to a package enables it. Render prints `components changed: +x, -y` against the previous manifest.
- No exclusions: to drop one component of a preset, name the packages or components instead.
- Config sections stay named by component (`env.access`, `hud.max_tasks`, `openspec.command`, `tmp_guard.allow`).
- The manifest's `components` is the instance's enabled list (resolved, requires included). Instance code reads
  it, never the config's `packages` (the library has no `packages.json`).
- Part A: `repos[].stacks` names the knowledge files in `stacks/<name>.md` (was `profiles`); `repos[].tech` holds
  the detected technology tokens (was `stack`); a stack file's frontmatter `tech_tokens` (was `stack_tokens`)
  drives `discover`'s `suggested_stacks`.
- Migration is by error, not by rewrite: a schema 2 config stops every config command with the numbered edits
  (`MIGRATE_FROM_2`); a schema 3 config with an old key (`modules`, `profiles`, `stack`) stops naming the key.
  No compatibility layer, no migrate command.

## Consequences
- A typical config says `"packages": ["recommended"]`; the installer asks for a preset and a few extra packages.
- Moving a component inside `packages.json` reorders every instance's `CLAUDE.md` and `.claude/settings.json` once;
  the first render after this change reorders them (fragments and hooks are independent, nothing else changes).
- An old config cannot be read until edited; the edit for `modules` is mechanical (`"packages": []` plus
  `"components"` with the same list renders the same set). A helper that shows an old list as packages belongs to
  `doctor` and the installer (M5b).
- A local override that uses the template variable `{{modules}}` stops render: it is `{{components}}`.
- Between a tooling upgrade and the re-render the old instance library still reads the config's `modules`; render
  right after apply-config.
- Not decided here: installer questions and UX, `doctor`, what a disabled package must leave behind (task 0131),
  package-level `requires`, local packages.
