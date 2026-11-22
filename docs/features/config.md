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

### Requirement: An outdated config stops with the migration steps
A config with `schema_version` 2 SHALL stop every config command with the numbered edits to schema 3 (`profiles` ->
`stacks`, `stack` -> `tech`, `angon_local/profiles/` -> `angon_local/stacks/`) and the apply-config command; a
schema 3 config that still holds a renamed repo key SHALL stop naming the key. There is no compatibility layer.
Refs: ADR 0010 · task #0130

#### Scenario: schema 2 config
- **GIVEN** a config with `"schema_version": 2`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `the config is schema_version 2 ...` and the steps, and nothing is rendered

#### Scenario: old repo key in schema 3
- **GIVEN** a schema 3 config whose repo `svc-api` still has `"profiles"`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `repo 'svc-api': 'profiles' is now 'stacks' (schema 3 ...`
