# render

## Purpose
`angon.py render` writes the instance from the config and records what it owns in
`.claude/angon/manifest.json`. This file covers the manifest path check added in task #0028; the rest of the
capability is documented when a task changes it.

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
