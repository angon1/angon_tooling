# Config

## Purpose
`.claude/angon.config.json` is the one input of a project's instance. `load_config` validates it for render,
apply-config, discover and export-setup, and stops an outdated config with the exact edits instead of reading it.

## Requirements

### Requirement: Schema 3 names a repo's stacks and its tech
A repo SHALL list its knowledge files (`stacks/<name>.md`, overlaid by `angon_local/stacks/`) in `repos[].stacks`
and its detected technology tokens in `repos[].tech`. An unknown stack SHALL stop render naming the available ones.
`discover` reports `tech` and `suggested_stacks` per repo (a stack is suggested when its `tech_tokens` meet the
repo's tech) and `available_stacks`.
Refs: ADR 0010 · task #0130

#### Scenario: unknown stack
- **GIVEN** a repo with `"stacks": ["cobol"]`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `unknown stack(s) ['cobol']` and the available stacks

#### Scenario: suggested stacks
- **GIVEN** a repo whose files show FastAPI and uv
- **WHEN** `angon.py discover` runs
- **THEN** the repo has `"tech"` with `fastapi` and `uv`, and `"suggested_stacks"` with `fastapi` and `python-uv`

### Requirement: Packages and components select the enabled components as a set
The config SHALL name its components with `packages` (required, a list that may be empty, of package and preset
names from `packages.json`) and `components` (optional, single components such as a local one). Render SHALL resolve
them with every `requires` to one set and render it in the canonical order (`core`, the `packages.json` order, local
components by name), so any spelling of the same set renders the same. A missing `packages`, a value that is not a
list of names, or an unknown package or preset SHALL stop render.
Refs: ADR 0021 · task #0137

#### Scenario: a preset and the same components spelled out
- **GIVEN** one config with `"packages": ["recommended"]` and one with `"components"` listing its 12 components in
  reverse order
- **WHEN** `angon.py render` runs for each
- **THEN** `CLAUDE.md` and `.claude/settings.json` are byte-identical

#### Scenario: missing packages
- **GIVEN** a config without `packages`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `config is missing 'packages'` and nothing is rendered

#### Scenario: unknown package
- **GIVEN** `"packages": ["recommended", "workflow"]`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `unknown package or preset 'workflow' in packages` and lists the packages and presets

#### Scenario: discover shows packages
- **GIVEN** any project
- **WHEN** `angon.py discover` runs
- **THEN** it reports `available_components`, `available_packages` (each with `description`, `components` and the
  `needs` computed from `requires`, e.g. `guards` needs `tasks`) and `presets`

### Requirement: packages.json is valid
`packages.json` SHALL put every upstream component except `core` in exactly one package and `core` in none, its
presets SHALL name existing packages, package and preset names SHALL be disjoint, and a component's `requires` SHALL
come earlier in the declaration order. Render and apply-config SHALL stop with every finding otherwise.
Refs: ADR 0021 · task #0137

#### Scenario: a component in two packages
- **GIVEN** a `packages.json` that lists `tmp-guard` in two packages
- **WHEN** it is validated
- **THEN** the findings hold `component 'tmp-guard' is in 2 packages: ...`

### Requirement: An outdated config stops with the migration steps
A config with `schema_version` 2 SHALL stop every config command with the numbered edits to schema 3 (`modules` ->
`packages` + `components`, `profiles` -> `stacks`, `stack` -> `tech`, `angon_local/profiles/` ->
`angon_local/stacks/`) and the apply-config command; a schema 3 config that still holds `modules` or a renamed repo
key SHALL stop naming the key. There is no compatibility layer.
Refs: ADR 0010, ADR 0021 · tasks #0130, #0137

#### Scenario: schema 2 config
- **GIVEN** a config with `"schema_version": 2`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `the config is schema_version 2 ...` and the steps, and nothing is rendered

#### Scenario: modules in schema 3
- **GIVEN** a schema 3 config with `"modules": ["core", "tasks"]`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `'modules' is now 'packages' and 'components' (schema 3 ...` and nothing is rendered

#### Scenario: old repo key in schema 3
- **GIVEN** a schema 3 config whose repo `svc-api` still has `"profiles"`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `repo 'svc-api': 'profiles' is now 'stacks' (schema 3 ...`
