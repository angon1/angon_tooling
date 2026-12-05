# Config

## Purpose
`.claude/angon.config.json` is the one input of a project's instance. `load_config` validates it for render,
apply-config, discover and export-setup, and stops an outdated config with the exact edits instead of reading it.
The install wizard (`install.sh`) writes the first draft of it; `options.json` lists every config key with the
texts of the asked ones; `angon.py init-step` tells /angon-init which keys are still missing.

## Requirements

### Requirement: Schema 3 names a repo's stacks and its tech
A repo SHALL list its knowledge files (`stacks/<name>.md`, overlaid by `angon_local/stacks/`) in `repos[].stacks`
and its detected technology tokens in `repos[].tech`. An unknown stack SHALL stop render naming the available ones.
`discover` reports `tech` and `suggested_stacks` per repo (a stack is suggested when its `tech_tokens` meet the
repo's tech) and `available_stacks`. It SHALL also report per repo `db` (`markers`: migration and schema files,
`compose_services`: database images in its compose files) without `--deep`, and at the top level
`project_claude_files`: the project_dir `CLAUDE.md` when render did not write it (angon-adopt then proposes moving
its rules to `CLAUDE.local.md`).
Refs: ADR 0010, ADR 0023 · tasks #0130, #0148, #0154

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

#### Scenario: the user's own project CLAUDE.md
- **GIVEN** a project_dir `CLAUDE.md` that is not in the manifest
- **WHEN** `angon.py discover` runs
- **THEN** `"project_claude_files"` is `["CLAUDE.md"]`; after `render --adopt` it is `[]`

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

### Requirement: Package `adaptation`
`packages.json` SHALL have the package `adaptation` (component `patterns`, `patterns.md`), part of preset
`recommended`; like every package it is the component's only off switch (no config key).
Refs: ADR 0021, 0025 · task #0164 · `tests/test_patterns.py::test_recommended_enables_patterns`

#### Scenario: package adaptation
- **GIVEN** `packages: ["recommended"]`
- **WHEN** render runs
- **THEN** component `patterns` is enabled

### Requirement: Package `feedback`
`packages.json` SHALL have the package `feedback` (component `feedback`, the automatic agent-written entries,
`feedback.md`), not part of preset `recommended` in the source and the dev archive; the tester archive adds it to
`recommended` (`versioning.md`). Decided by: project owner, 2026-11-29, task #0178.
Refs: task #0178 · `tests/test_build_release.py`

#### Scenario: recommended without automatic feedback
- **GIVEN** `packages: ["recommended"]`
- **WHEN** render runs from the source or the dev archive
- **THEN** component `feedback` is off and `/angon-feedback` (component `core`) is installed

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
`install.sh` SHALL run `angon.py wizard`, which asks the language, how to configure (defaults, here or with
Claude), the packages, the git level and the env access, and writes `notes/angon.config.draft.json` with the answered and
pre-filled keys only (`project_name`, the discovered repos with name, path, tech, stacks and spec), in a fixed key
order. It SHALL never write `.claude/angon.config.json`. Every precondition SHALL be checked before the first
question.
Refs: ADR 0023 · task #0148 · task #0155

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
- **THEN** it exits 1 before any question, naming `--reconfigure` (and `--force`) when a config or draft exists,
  else only `--force`

#### Scenario: Ctrl-C or Ctrl-D at a prompt
- **WHEN** the user presses Ctrl-C or Ctrl-D at any question
- **THEN** the wizard prints `aborted, nothing written` with no traceback, exits 1 and writes no draft

#### Scenario: existing draft
- **GIVEN** a draft
- **WHEN** the user answers `n` to the reuse prompt
- **THEN** the questions run and the draft is replaced (Enter keeps it)

#### Scenario: defaults
- **GIVEN** answer 1 (`defaults`, also Enter) to "How do you want to configure angon?"
- **THEN** no package, git or env question follows; after the summary and the confirm the draft equals the
  `--preset recommended` draft with the asked language

#### Scenario: configure with Claude
- **GIVEN** answer 3 to "How do you want to configure angon?"
- **THEN** the draft holds only `schema_version`, `project_name`, `language`, `components` and `repos`, and
  `init-step` then lists every other choice as missing

#### Scenario: summary follows the chosen packages
- **GIVEN** repos with task branches and the `guards` package
- **THEN** the summary names the git hooks and the commit format they check on task branches
- **GIVEN** the `guards` package removed
- **THEN** the git question and the summary say the git rules are CLAUDE.md rules only (nothing enforces them)

#### Scenario: env local with a Vite or Next.js repo
- **GIVEN** a repo whose tech has `vite` or `next`
- **WHEN** the user answers `local` to the env question
- **THEN** the wizard prints a warning naming that repo (its `.env.local` holds real secrets) and
  `repos[].env_access`

#### Scenario: arrow-key picker on a terminal
- **GIVEN** a terminal curses can run
- **WHEN** a choice or the packages question is asked
- **THEN** it is a list: arrows move, space toggles a package, Enter confirms; a package other selected ones need
  shows `(needed by: ...)` and space on it is refused with the reason

#### Scenario: numbered fallback
- **GIVEN** no curses (Windows, `TERM` unset or `dumb`, stdout not a terminal, a curses error)
- **WHEN** the packages question is asked
- **THEN** the packages are a numbered list: `9,2` toggles those entries, `+name -name` works too, Enter keeps;
  choices take a number or a value

#### Scenario: detected database
- **GIVEN** a repo with `alembic.ini`
- **WHEN** the user presses Enter on the packages question
- **THEN** packages are `["recommended", "databases"]`

### Requirement: Deselecting a needed package is refused
The packages question (picker or text) SHALL keep a package that another selected package needs and name the
packages that need it; adding a package without the packages it needs SHALL be refused the same way. `--preset` SHALL stop on a list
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
`install.sh --reconfigure` SHALL need an existing config or draft, run the wizard with the draft's values (not
applied yet, so the newest answers) or else the config's values as defaults, with no reuse question,
keep every key the wizard does not ask, drop each `repos[].git` equal to the git default shown, and not reinstall
the init skills.
Refs: ADR 0023 · task #0148 · task #0154

#### Scenario: defaults are the current values
- **GIVEN** a config with language `Polish` and every repo at `git: push`
- **WHEN** the user presses Enter on every question
- **THEN** the draft has language `Polish`, `conventions.git` `push`, no `repos[].git`, and every other key unchanged

#### Scenario: skills are not reinstalled
- **GIVEN** a rendered project
- **WHEN** `install.sh --reconfigure --preset recommended,statusline` runs
- **THEN** the draft has packages `["recommended", "statusline"]` and bootstrap does not run

#### Scenario: before /angon-init
- **GIVEN** `install.sh` ran (a draft, no config)
- **WHEN** `install.sh --reconfigure` runs and the user presses Enter on every question
- **THEN** the draft is unchanged; the summary's repo line drops "descriptions and test commands" once every repo
  has both

### Requirement: options.json matches the code
`options.json` SHALL hold one entry per user-facing config key (`key`, `component`, `ask`, and for asked keys
`question`, `why`, optional `choices`, `default`): `wizard` entries need `question` and `why`, `init` entries need
`why` (`question` optional), `advanced` entries carry no texts or default. Its choices and defaults SHALL equal the
code constants, and its `ask: wizard` entries SHALL be the wizard's keys in question order.
Refs: ADR 0023 · task #0148 · task #0149

#### Scenario: choice list drifts
- **GIVEN** `conventions.git` choices that differ from `GIT_LEVELS`
- **THEN** the drift test fails

#### Scenario: wizard key without texts
- **GIVEN** a wizard entry without `why`
- **WHEN** `options.json` is validated
- **THEN** the findings hold `why must be a non-empty string`

#### Scenario: init key without why
- **GIVEN** an `init` entry without `why`
- **WHEN** `options.json` is validated
- **THEN** the findings hold `why must be a non-empty string`

#### Scenario: advanced entry with a default
- **GIVEN** an `advanced` entry with a `default`
- **WHEN** `options.json` is validated
- **THEN** the findings hold `an advanced entry has no default`

### Requirement: conventions.git is the project's default git level
`conventions.git` (`ask`, `commit`, `push`; default `commit`) SHALL be the git level of every repo without its own
`git`; `repos[].git` overrides it. An invalid value SHALL stop every config command. apply-config and export-setup
SHALL write the config as written: the default is never filled into `repos[].git` on disk. apply-config SHALL
remove `notes/angon.config.draft.json` after installing it (a kept draft would be read as pending changes).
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
- **THEN** the installed config equals the draft and no repo has `git`; `notes/angon.config.draft.json` is removed,
  a draft applied from any other path is kept

### Requirement: init-step reports the mode and the missing keys
`angon.py init-step` SHALL read `notes/angon.config.draft.json` when it exists, else the config (both validated by
`load_config`; a draft may lack `project_name`, `packages` and `repos`), and print JSON with the file read, the mode
(`start`, `adopt`, `init`, `complete`) and the `wizard` and `init` keys of `options.json` still missing, only for
enabled components. A choice counts as answered when present, a fact when present and not empty (`null` is an
answer). It SHALL seed the draft from an incomplete config as written, or with the skeleton when nothing exists, and
write nothing when the mode is `complete`.
Refs: ADR 0023 · task #0149

#### Scenario: complete config
- **GIVEN** the shop fixture config and no draft
- **WHEN** init-step runs
- **THEN** the mode is `complete`, `missing` is empty and no draft is written

#### Scenario: missing wizard key
- **GIVEN** a config with the `environment` package and no `env.access`
- **WHEN** init-step runs
- **THEN** `missing` holds `env.access` with its question, why, choices and default, and the draft is the config
  file as written

#### Scenario: disabled component
- **GIVEN** no `environment` package and no `env`
- **THEN** `env.access` is not missing

#### Scenario: git level per repo
- **GIVEN** no `conventions.git` and every repo with `git`
- **THEN** `conventions.git` is not missing

#### Scenario: modes
- **GIVEN** nothing, or only empty repos → `start`; a description file in `notes/` → `init`; repos with code and
  no facts in the draft → `adopt`; a draft with repo descriptions → `init`

#### Scenario: defaults walk
- **GIVEN** the configure-with-Claude draft
- **WHEN** every missing choice gets its default, one init-step at a time
- **THEN** the choices equal those of the `--preset recommended` draft

### Requirement: apply-config rejects unknown config keys
Every config key SHALL have an `options.json` entry; apply-config SHALL stop on a key without one and name all of
them. A listed key takes any value (map-like keys: `models`, `databases`, `system_env`, `contracts`). render does
not check it.
Refs: ADR 0023 · task #0149

#### Scenario: a typo
- **GIVEN** a draft with `convetions` and a repo with `tset_command`
- **WHEN** `angon.py apply-config` runs
- **THEN** it exits 1 with `unknown config keys: convetions, repos[<name>].tset_command` and installs nothing

#### Scenario: the fixture configs
- **GIVEN** the shop, playground and tasks fixture configs
- **THEN** none has an unknown key

### Requirement: Monorepo parts share a derived git root
A monorepo part is a plain `repos[]` entry whose `path` is a subdir of a git repo; there is no config key for it.
Config load SHALL give each repo a derived git root (relative to project_dir): the nearest dir from the repo path
up to project_dir (exclusive) with a `.git` entry, or the repo path itself when there is none. It is kept in
memory only, never written to the config.
Refs: ADR 0026 · task #0169

#### Scenario: two parts of one git repo
- **GIVEN** a git repo `mono` and repos with paths `mono/web` and `mono/api/src`
- **WHEN** the config loads
- **THEN** both have git root `mono`

#### Scenario: a repo that is not a git repo yet
- **GIVEN** a repo path `not-cloned` with no `.git` in it or above it inside project_dir
- **THEN** its git root is `not-cloned`

### Requirement: Repo paths do not overlap
Config load SHALL stop when two repos have the same path or one path lies inside the other, naming both repos.
Paths are compared by path component.
Refs: ADR 0026 · task #0169

#### Scenario: a nested part
- **GIVEN** repos with paths `mono` and `mono/web` (or `mono/web/` and `mono/web`)
- **WHEN** render runs
- **THEN** it exits 1 with an error naming both paths as overlapping

#### Scenario: siblings with a common name prefix
- **GIVEN** repos with paths `mono/web` and `mono/webapp`
- **THEN** the config loads

### Requirement: conventions.stacked_tasks is a boolean
`conventions.stacked_tasks` (default false) SHALL be `true` or `false` when present; config load SHALL stop on
anything else with `conventions.stacked_tasks must be true or false`. True stacks a task on a done dependency's
unmerged branch automatically; false (the default) leaves the choice to the user per task (tasks.md "Requirement:
A task stacks on an unmerged dependency"). It is an `advanced` entry of `options.json`.
Refs: ADR 0029 decision 11 · task #0287

#### Scenario: not a boolean
- **GIVEN** `"conventions": {"stacked_tasks": "yes"}` (or `1`, `null`)
- **WHEN** render (or apply-config) runs
- **THEN** it exits 1 with `conventions.stacked_tasks must be true or false`

### Requirement: conventions.base_branch is a non-empty branch name
`conventions.base_branch` (the project base, default `main`) SHALL be a non-empty branch name when present and not
null; config load SHALL stop on anything else (apply-config, render and every config reader), instead of falling
back to `main` silently. CLAUDE.md shows the effective base of each repo in the Repos table `branches` column
(``task branches from `<base>` ``, ``trunk on `<base>` (no task branch)``), and its Git rules line names the
project base as the default.
Refs: task #0236

#### Scenario: an empty value
- **GIVEN** `"conventions": {"base_branch": ""}` (or `3`, `["main"]`, `true`)
- **WHEN** render (or apply-config) runs
- **THEN** it exits 1 with `conventions.base_branch must be a non-empty branch name`

#### Scenario: each repo's base in the Repos table
- **GIVEN** `conventions.base_branch: trunk-main`, repo `svc-api` with `base_branch: develop`, trunk repo `svc-web`
- **WHEN** render runs
- **THEN** the Repos table says ``task branches from `develop` `` for svc-api and ``trunk on `trunk-main` (no task
  branch)`` for svc-web, and Git rules says ``Base branch: each repo's own (...; default `trunk-main`)``

### Requirement: repos[].base_branch names a repo's own base branch
`repos[].base_branch` SHALL be a non-empty branch name (absent or null: `conventions.base_branch`, else `main`).
Config load SHALL stop when it is anything else, naming the repo. Every reader of the base branch (the git guard,
the pre-push hook, fresh-main, the setup script, the tasks code and the contract checks) SHALL use the repo's
effective base through one helper (`angon.tasks.store.base_branch`); the git guard, which imports only its own
module, keeps a copy of it. It is an `advanced` key in `options.json`; no
schema change. A config without the key renders as before.
Refs: task #0040

#### Scenario: an empty or non-string value
- **GIVEN** `base_branch: ""` (or `3`, `["develop"]`, `true`) on repo `api`
- **WHEN** render runs
- **THEN** it exits 1 with `repo 'api': base_branch must be a non-empty branch name`

#### Scenario: one repo on develop
- **GIVEN** repo `api` with `base_branch: develop` and repo `web` without the key
- **THEN** the config loads, `api`'s base branch is `develop` and `web`'s is `main`

### Requirement: Parts of one git root share a base branch
Config load SHALL stop when repos with one git root have different effective base branches (`repos[].base_branch`,
else `conventions.base_branch`, else `main`), naming the root and each repo with its base branch: fresh-main and
PRs use one base branch per root.
Refs: ADR 0026 · task #0173

#### Scenario: one part on another base
- **GIVEN** parts `mono/web` (no `base_branch`) and `mono/api` (`base_branch: develop`) of git root `mono`
- **WHEN** render runs
- **THEN** it exits 1 with an error naming git root `mono` and `mono-web (main), mono-api (develop)`

#### Scenario: the same base set two ways
- **GIVEN** both parts with `base_branch: develop`, and `conventions.base_branch: main`
- **THEN** the config loads

### Requirement: repos[].worktrees opts a git root into parallel tasks
`repos[].worktrees` SHALL be an integer >= 2 (absent or null: one task at a time). Config load SHALL stop when it is
anything else, when it is set on a trunk repo (`workflow: "trunk"`), or when repos of one git root carry different
values (absent counts as a value), naming the repo or the root with each repo's value. It SHALL also stop when two git
roots with the key have the same dir name (their slots `worktrees/<dir name>-<k>` would collide), naming both roots.
It is an `advanced` key in `options.json`; no schema change.
Refs: ADR 0029 · task #0209 · task #0210

#### Scenario: a value below 2
- **GIVEN** `worktrees: 1` (or `"2"`, `2.0`, `true`)
- **WHEN** render runs
- **THEN** it exits 1 with `worktrees must be an integer >= 2`

#### Scenario: a trunk repo
- **GIVEN** `workflow: "trunk"` and `worktrees: 2`
- **WHEN** render runs
- **THEN** it exits 1 naming the repo as a trunk repo that cannot have worktrees

#### Scenario: mixed values per root
- **GIVEN** parts `mono/web` (`worktrees: 2`) and `mono/api` (none) of git root `mono`
- **WHEN** render runs
- **THEN** it exits 1 naming git root `mono` and `mono-web (2), mono-api (none)`; with both at 2 the config loads

#### Scenario: two roots with one dir name
- **GIVEN** repos `a/mono` and `b/mono`, both with `worktrees: 2`
- **WHEN** render runs
- **THEN** it exits 1 naming git roots `a/mono` and `b/mono` and the dir name `mono`; without the key on `b/mono` the
  config loads

### Requirement: Adopt and the wizard propose monorepo parts
`discover` SHALL report as subprojects the dirs of a repo with their own project manifest (`package.json`,
`pyproject.toml`, `requirements.txt`, `setup.py`, `go.mod`, `Cargo.toml`, `pom.xml`, `build.gradle`): first-level
dirs, and the children of a first-level dir without a manifest. With 2 or more it SHALL add `parts`, one per
subproject with `name` (`<repo>-<leaf>`; `<repo>-<container>-<leaf>` when leaf names collide), `path`, `tech`,
`suggested_stacks` and a guessed `test_command` (none when unknown), and `root_manifest: true` when the repo root
has a manifest too. The root is never proposed next to its parts. The install wizard SHALL draft the parts instead
of the repo; the angon-adopt skill asks the user to confirm or drop each part.
Refs: ADR 0026 · task #0172

#### Scenario: two subprojects
- **GIVEN** a repo `mono` with `backend/pyproject.toml` + `uv.lock` and `frontend/package.json` with a test script
- **WHEN** discover runs
- **THEN** it proposes parts `mono-backend` (`mono/backend`, `uv run pytest`) and `mono-frontend`
  (`mono/frontend`, `npm test`), and the wizard's draft holds these two repos and passes apply-config

#### Scenario: one manifest
- **GIVEN** a repo with only a root manifest, or with one subdir manifest
- **THEN** no parts are proposed: the repo stays one entry

#### Scenario: a root manifest and subprojects
- **GIVEN** the repo `mono` above plus a root workspace `package.json`
- **THEN** the same two parts are proposed, no part for the root, and `root_manifest` is true

#### Scenario: a container dir
- **GIVEN** `apps/web`, `apps/api`, `packages/web` with manifests and no manifest in `apps/` or `packages/`
- **THEN** the parts are `<repo>-api`, `<repo>-apps-web` and `<repo>-packages-web`; a manifest deeper than the
  second level is not looked at

### Requirement: team config
`team` (opt-in, absent by default) SHALL name the team repo of the shared task layer as
`{"backend": "git", "remote": "<url>", "path": "team"}`: `backend` one of `git`, `drive`, `remote` a non-empty git URL
(`git`) or the absolute or `~/` path of the synced folder (`drive`, task #0267), `path` a relative path inside
project_dir (default `team`). Config load SHALL stop on an unknown key, another backend, a missing remote, a drive
remote that is neither absolute nor `~/`, a non-string, empty, absolute or `..` path, on `team` together with `layout.dirs` or
`layout.tracked` holding `tasks` or `notes` (with a team, `tasks/` and `notes/` live in the team repo), on a path
whose first segment is a name project_dir keeps (`tasks`, `notes`, `docs`, `angon_tooling`, `angon_local`,
`worktrees`, `CLAUDE.md`, `CLAUDE.local.md`), and on a path that equals, contains or lies inside a repo's path.
`team` together with `layout.home` is allowed: `docs/` stays in the home repo. `team.backend`, `team.remote` and
`team.path` are `advanced` entries of `options.json`. What render does with the key: render.md "Requirement: team
checkout and symlinks". export-setup SHALL put the team repo into the setup script's clone list (`<team.path>|<team.remote>|`,
so the access check covers it; a local-path remote gives a warning) and its guide SHALL name the owner id step
(`git -C <team.path> config user.email ...`; with `drive` it adds no clone line and its guide names the synced folder
and `git config --global user.email`); discover SHALL skip a git dir whose `.gitattributes` names
`merge=angon-task` (task #0266).
Refs: ADR 0031 · task #0257, task #0258, task #0266

#### Scenario: a valid team key
- **GIVEN** `"team": {"backend": "git", "remote": "git@example.com:team/tasks.git", "path": "shared/team"}`
- **WHEN** render (or apply-config) runs
- **THEN** the config loads and apply-config reports no unknown key

#### Scenario: an invalid team key
- **GIVEN** `team` with backend `drive`, no `remote`, or path `/abs`, `../t` or `3`
- **WHEN** render runs
- **THEN** it exits 1 with an error naming the `team` key at fault

#### Scenario: team with layout.dirs tasks or notes
- **GIVEN** a valid `team` and `"layout": {"home": "api", "dirs": {"tasks": "t"}}` (or `notes`)
- **WHEN** render runs
- **THEN** it exits 1 with `team and layout.dirs tasks/notes cannot be combined`

#### Scenario: team.path collides
- **GIVEN** a valid `team` with path `tasks`, `notes/team`, `worktrees`, `angon_tooling`, a repo's path, a path
  inside a repo, or a path holding a repo (`box` with a repo at `box/svc-x`), or `"layout": {"tracked": ["notes"]}`
- **WHEN** render runs
- **THEN** it exits 1 naming the reserved name, the overlapping repo, or `team and layout.tracked tasks/notes`

#### Scenario: no team key renders unchanged
- **GIVEN** a config without `team`
- **WHEN** render runs
- **THEN** every rendered file equals the render before task #0257 (golden renders unchanged)

#### Scenario: the setup script clones the team repo
- **GIVEN** a valid `team` with a remote
- **WHEN** export-setup runs
- **THEN** the script's repo list has `team|<remote>|` and its guide has `git -C team config user.email`

#### Scenario: discover skips the team repo
- **GIVEN** project_dir with a code repo and a `team/` git repo whose `.gitattributes` has `merge=angon-task`
- **WHEN** discover runs
- **THEN** only the code repo is listed
