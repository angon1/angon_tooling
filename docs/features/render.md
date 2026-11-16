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
`.claude/angon/lib/angon/`, whatever modules are enabled, and SHALL list the files in the manifest. `angon_local/`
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
