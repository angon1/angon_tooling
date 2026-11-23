# Config

## Purpose
`.claude/angon.config.json` is the one input of a project's instance. `load_config` validates it for render,
apply-config, discover and export-setup, and stops an outdated config with the exact edits instead of reading it.
The install wizard (`install.sh`) writes the first draft of it; `options.json` holds the texts of the asked keys.

## Requirements

### Requirement: Schema 3 names a repo's stacks and its tech
A repo SHALL list its knowledge files (`stacks/<name>.md`, overlaid by `angon_local/stacks/`) in `repos[].stacks`
and its detected technology tokens in `repos[].tech`. An unknown stack SHALL stop render naming the available ones.
`discover` reports `tech` and `suggested_stacks` per repo (a stack is suggested when its `tech_tokens` meet the
repo's tech) and `available_stacks`. It SHALL also report per repo `db` (`markers`: migration and schema files,
`compose_services`: database images in its compose files) without `--deep`.
Refs: ADR 0010, ADR 0023 · tasks #0130, #0148

#### Scenario: unknown stack
- **GIVEN** a repo with `"stacks": ["cobol"]`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `unknown stack(s) ['cobol']` and the available stacks

#### Scenario: suggested stacks
- **GIVEN** a repo whose files show FastAPI and uv
- **WHEN** `angon.py discover` runs
- **THEN** the repo has `"tech"` with `fastapi` and `uv`, and `"suggested_stacks"` with `fastapi` and `python-uv`

#### Scenario: database markers without --deep
- **GIVEN** a repo with `alembic.ini` and a compose service on image `postgres`
- **WHEN** `angon.py discover` runs without `--deep`
- **THEN** the repo has `"db": {"markers": ["alembic.ini"], "compose_services": ["postgres"]}`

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

### Requirement: The install wizard writes the config draft
`install.sh` SHALL run `angon.py wizard`, which asks the language, how to configure (here or with Claude), the
packages, the git level and the env access, and writes `notes/angon.config.draft.json` with the answered and
pre-filled keys only (`project_name`, the discovered repos with name, path, tech, stacks and spec), in a fixed key
order. It SHALL never write `.claude/angon.config.json`. Every precondition SHALL be checked before the first
question.
Refs: ADR 0023 · task #0148

#### Scenario: same preset, same draft
- **GIVEN** the fixture built twice under the same dir name
- **WHEN** `install.sh --preset recommended` runs in each
- **THEN** the drafts are byte-identical

#### Scenario: greenfield preset
- **GIVEN** no repos
- **WHEN** the wizard runs with `--preset recommended`
- **THEN** the draft is schema 3 with `project_name`, language `English`, packages `["recommended"]`, components
  `[]`, `conventions.git` `commit`, `env.access` `forbidden` and repos `[]`

#### Scenario: config exists
- **GIVEN** `.claude/angon.config.json`
- **WHEN** `install.sh` runs without `--reconfigure`
- **THEN** no question is asked and no draft is written

#### Scenario: no terminal
- **GIVEN** stdin is not a terminal
- **WHEN** the wizard runs without `--preset`
- **THEN** it exits 1 with `no terminal: use --preset recommended`

#### Scenario: init skills already installed
- **GIVEN** `.claude/skills/angon-init` exists
- **WHEN** `install.sh` runs without `--force` or `--reconfigure`
- **THEN** it exits 1 naming both flags before any question

#### Scenario: existing draft
- **GIVEN** a draft
- **WHEN** the user answers `n` to the reuse prompt
- **THEN** the questions run and the draft is replaced (Enter keeps it)

#### Scenario: configure with Claude
- **GIVEN** answer 2 to "How do you want to configure angon?"
- **THEN** the draft holds only `schema_version`, `project_name`, `language`, `components` and `repos`

#### Scenario: detected database
- **GIVEN** a repo with `alembic.ini`
- **WHEN** the user presses Enter on the packages question
- **THEN** packages are `["recommended", "databases"]`

### Requirement: Deselecting a needed package is refused
The packages question SHALL keep a package that another selected package needs and name the packages that need
it; adding a package without the packages it needs SHALL be refused the same way. `--preset` SHALL stop on a list
that misses a needed package.
Refs: ADR 0023 · task #0148

#### Scenario: -tasks
- **GIVEN** the recommended selection
- **WHEN** the user enters `-tasks`
- **THEN** the wizard prints `tasks is still needed by: guards, services` and keeps tasks

#### Scenario: preset without a needed package
- **GIVEN** `--preset guards`
- **THEN** the wizard exits 1 with `--preset: guards needs tasks`

### Requirement: --reconfigure starts from the config
`install.sh --reconfigure` SHALL need an existing config, run the wizard with the config's values as defaults,
keep every key the wizard does not ask, drop each `repos[].git` equal to the git default shown, and not reinstall
the init skills.
Refs: ADR 0023 · task #0148

#### Scenario: defaults are the current values
- **GIVEN** a config with language `Polish` and every repo at `git: push`
- **WHEN** the user presses Enter on every question
- **THEN** the draft has language `Polish`, `conventions.git` `push`, no `repos[].git`, and every other key unchanged

#### Scenario: skills are not reinstalled
- **GIVEN** a rendered project
- **WHEN** `install.sh --reconfigure --preset recommended,statusline` runs
- **THEN** the draft has packages `["recommended", "statusline"]` and bootstrap does not run

### Requirement: options.json matches the code
`options.json` SHALL hold one entry per asked config key (`key`, `component`, `ask`, `question`, `why`, optional
`choices`, `default`); `advanced` entries carry no texts or default. Its choices and defaults SHALL equal the code
constants, and its `ask: wizard` entries SHALL be the wizard's keys in question order.
Refs: ADR 0023 · task #0148

#### Scenario: choice list drifts
- **GIVEN** `conventions.git` choices that differ from `GIT_LEVELS`
- **THEN** the drift test fails

#### Scenario: wizard key without texts
- **GIVEN** a wizard entry without `why`
- **WHEN** `options.json` is validated
- **THEN** the findings hold `why must be a non-empty string`

#### Scenario: advanced entry with a default
- **GIVEN** an `advanced` entry with a `default`
- **WHEN** `options.json` is validated
- **THEN** the findings hold `an advanced entry has no default`

### Requirement: conventions.git is the project's default git level
`conventions.git` (`ask`, `commit`, `push`; default `commit`) SHALL be the git level of every repo without its own
`git`; `repos[].git` overrides it. An invalid value SHALL stop every config command. apply-config and export-setup
SHALL write the config as written: the default is never filled into `repos[].git` on disk.
Refs: ADR 0023 · task #0148

#### Scenario: a repo without git
- **GIVEN** `"conventions": {"git": "push"}` and a repo without `git`
- **WHEN** `angon.py render` runs
- **THEN** the repo's row in the CLAUDE.md Repos table says `push`

#### Scenario: invalid value
- **GIVEN** `"conventions": {"git": "merge"}`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `conventions.git must be one of ask, commit, push`

#### Scenario: apply-config keeps the draft as written
- **GIVEN** a draft with `conventions.git` and repos without `git`
- **WHEN** `angon.py apply-config` runs
- **THEN** the installed config equals the draft and no repo has `git`
