# render

## Purpose
`angon.py render` writes the instance from the config and records what it owns in
`.claude/angon/manifest.json`. This file covers the manifest path check (task #0028) and the shipped library
(task #0058); the rest of the capability is documented when a task changes it.

## Requirements

### Requirement: Manifest entries stay inside project_dir
Render SHALL ignore, with a warning, every manifest entry (`files`, `git_hooks`) that is absolute or contains a
`..` part, and SHALL never delete or touch such a path. The check is lexical: entries under a layout symlink
(`docs` pointing to a hub repo) stay valid.
Refs: task #0028

#### Scenario: tampered manifest
- **GIVEN** the manifest lists `/abs/dir/file` and `../dir/file` under `files`
- **WHEN** render runs
- **THEN** both files still exist, render prints `warning: manifest entry <path> is outside project_dir: ignored`
  for each, and the new manifest no longer lists them

### Requirement: Render ships the angon library
Render SHALL copy every `angon/**/*.py` of the tooling (not `__pycache__`) byte-for-byte to
`.claude/angon/lib/angon/`, whatever components are enabled, and SHALL list the files in the manifest. `angon_local/`
does not overlay the library.
Refs: ADR 0010, task #0058

#### Scenario: first render
- **GIVEN** a project with a config
- **WHEN** `angon.py render` runs
- **THEN** `.claude/angon/lib/angon/__init__.py`, `__main__.py` and `cli.py` equal the tooling's files and are in
  the manifest

#### Scenario: bytecode in the library dir
- **GIVEN** `python3 -m angon` ran in `.claude/angon/lib` and left a `__pycache__`
- **WHEN** `angon.py render` runs again
- **THEN** the render succeeds and the manifest lists no `__pycache__` file

#### Scenario: local file at a library path
- **GIVEN** `angon_local/angon/cli.py` exists
- **WHEN** `angon.py render` runs
- **THEN** the instance's `cli.py` is the tooling's file

### Requirement: Render warns about dropped maps and removed upstream files
Render SHALL warn on every run while `docs/repos/`, `docs/api-contracts.md` or `docs/change-recipes.md` exists
(dropped by ADR 0014: move what is still true into `docs/project-map.md`, then delete them) and SHALL never delete
them. It SHALL warn once about an `angon_local/` file that overrode an upstream file the tooling no longer has (it
now renders as a project file).
Refs: ADR 0014 · task #0105

#### Scenario: old map files
- **GIVEN** a project with `docs/repos/api.md`, `docs/api-contracts.md` and `docs/change-recipes.md`
- **WHEN** `angon.py render` runs twice
- **THEN** both renders print the warning naming the three paths, and the files are byte-identical

#### Scenario: override of a removed skill
- **GIVEN** `angon_local/components/maps/skills/angon-update-repo-map/SKILL.md`, recorded as an override by the last
  render, and an upstream without that file
- **WHEN** `angon.py render` runs twice
- **THEN** the first render warns that upstream removed the file, the second does not

### Requirement: The old angon_local layout stops render
`angon_local/` mirrors the tooling layout: `components/<name>/` with `component.json`. Render, apply-config, discover
and export-setup SHALL stop with a message naming the migration while `angon_local/modules/` exists or a
`angon_local/components/<name>/module.json` is left, with no fallback to the old layout.
Refs: ADR 0010 · task #0128

#### Scenario: old overlay dir
- **GIVEN** `angon_local/modules/tasks/skills/angon-next/SKILL.md`
- **WHEN** `angon.py render` or `angon.py discover` runs
- **THEN** it exits 1 with `angon_local/modules/ is the old layout ...` naming `angon_local/components/`, and
  nothing is rendered

#### Scenario: module.json left in a local component
- **GIVEN** `angon_local/components/team/module.json`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `angon_local/components/team/module.json: rename it to component.json ...`

### Requirement: Every copied file is a declared template
Render SHALL copy a component's files only from its `templates/`, each to the `dest` its `component.json` declares:
`managed` files on every render (bytes and exec bit, manifest-tracked), `seed` files once when missing (`.md`
rendered with the template variables), then never again. `angon_local/components/<name>/seed/` or `root/` and
`angon_local/profiles/` (the layout of 0.6.0 and earlier) SHALL stop render, apply-config, discover and export-setup
with a message naming the move, with no fallback.
Refs: ADR 0010, ADR 0011 · task #0130

#### Scenario: managed template keeps its mode
- **GIVEN** `components/tasks/templates/angon-get-fresh-main.sh` (executable), declared `managed` with dest
  `angon-get-fresh-main.sh`
- **WHEN** `angon.py render` runs
- **THEN** `angon-get-fresh-main.sh` in project_dir is executable and listed in the manifest

#### Scenario: seed template is written once
- **GIVEN** the `ops` component enabled and `Makefile` in project_dir edited after the first render
- **WHEN** `angon.py render` runs again
- **THEN** the edited `Makefile` is kept

#### Scenario: old seed or root dir in angon_local
- **GIVEN** `angon_local/components/ops/seed/Makefile`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `angon_local/components/ops/seed/ is the old layout ...` naming `templates/`, and nothing
  is rendered

#### Scenario: old profiles dir in angon_local
- **GIVEN** `angon_local/profiles/team.md`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 with `angon_local/profiles/ is the old layout ...` naming `angon_local/stacks/`

### Requirement: Render validates component.json of every component
Before it writes anything, render SHALL check every component found, enabled or not, upstream merged with
`angon_local/components/` (a local `component.json` replaces the upstream one whole; a local file at an upstream path
overrides it), against the ADR 0011 schema: unknown keys, `requires` cycles or unknown names, files under
`templates/` not declared, a destination owned twice. It SHALL stop with every finding in one error.
Refs: ADR 0011 · task #0128

#### Scenario: unknown key in a local component
- **GIVEN** `angon_local/components/team/component.json` with a `dirs` key, `team` not enabled
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 naming `team: unknown key 'dirs'`, and nothing is rendered

#### Scenario: undeclared template
- **GIVEN** `angon_local/components/docs/templates/docs/extra.md`, not declared in `templates`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1 naming `docs: template file not declared: templates/docs/extra.md`

#### Scenario: local override of a component file
- **GIVEN** `angon_local/components/core/rules/angon-tooling.md`
- **WHEN** `angon.py render` runs
- **THEN** it succeeds and `.claude/rules/angon-tooling.md` is rendered from the local file

### Requirement: Rendered prompt text has one source per rule
A rule block SHALL appear in only one rendered prompt file (`CLAUDE.md`, skills, agents, rules); other files point
to it by section name. The specialist agent and repo rule of a repo count as one file. The rendered `CLAUDE.md` of
the `shop` fixture SHALL stay within a word budget (lines starting with `@` excluded) that is only ever lowered. A
quoted section name a prompt file points to SHALL exist in the target file, and every `.claude/...md` path it names
SHALL exist in the render.
Refs: task #0111, task #0112

#### Scenario: copied rule block
- **GIVEN** the `shop` fixture rendered
- **WHEN** a run of 15 words appears in two prompt files
- **THEN** `tests/test_prompt_text.py` fails and names both files and the copied words

#### Scenario: git level in specialist files
- **GIVEN** a repo with `git: push`
- **WHEN** render writes its specialist agent and repo rule
- **THEN** both name the level `push` and point to "Git rules" in CLAUDE.md instead of restating it

#### Scenario: word budget
- **GIVEN** the `shop` fixture rendered
- **WHEN** its `CLAUDE.md` has more words than `LIMIT` in `tests/test_prompt_text.py`
- **THEN** the test fails with the measured count

#### Scenario: pointer resolves
- **GIVEN** the `shop` and `playground` fixtures rendered
- **WHEN** a prompt file names `"<Section>" in <file>` or a `.claude/...md` path
- **THEN** `<file>` has a heading or bold label `<Section>` and the path exists; otherwise the test fails with the
  file and the name

### Requirement: Always-loaded CLAUDE.md holds role, routing and hard rules
Workflow rules of the tasks, docs and core components SHALL render into path-scoped rules files
(`.claude/rules/angon-tasks.md`, `angon-docs.md`, `angon-tooling.md`), read by the skill step that needs them.
Every rendered `.claude/rules/*.md` SHALL have a valid, non-empty `paths:` list.
Refs: ADR 0015 ("Where the remaining prompt rules live"), task #0112

#### Scenario: ADR rules on demand
- **GIVEN** the docs component enabled
- **WHEN** render runs
- **THEN** `CLAUDE.md` has the "Project docs" section without the ADR criteria, and `.claude/rules/angon-docs.md`
  has "When a decision needs an ADR" and "ADR flow inside a task"

#### Scenario: unscoped rules file
- **GIVEN** a rendered `.claude/rules/*.md` whose frontmatter has no `paths:` list, or an empty one
- **WHEN** `tests/test_prompt_text.py` runs
- **THEN** it fails and names the file
