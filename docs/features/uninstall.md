# uninstall

## Purpose
`./angon_tooling/uninstall.sh` (`angon.py uninstall`) removes angon from a project_dir and keeps the project's
data, so a tester can leave cleanly and install again later. It replaces the Python snippet the README carried.

## Requirements

### Requirement: A plan without --yes
Without `--yes` the command SHALL change nothing and SHALL list every path it would remove (each manifest file,
each generated task view, `.claude/angon/`, each git hook with `; original restored` where a chained hook comes
back) and every backup it would restore. The last output line SHALL be `... rm -rf angon_tooling`, a step left to
the user: the tool never deletes `angon_tooling/`. No manifest: it stops with an error (exit 1).
Refs: task #0176

#### Scenario: an installed project
- **GIVEN** an installed project
- **WHEN** `uninstall` runs without `--yes`
- **THEN** it prints a plan only: every path is listed and no file under project_dir changed

### Requirement: --yes removes the generated files and hooks, project data stays
With `--yes` the command SHALL delete the files the manifest lists (with a removed script's bytecode and the dirs
left empty), the generated task views (status page, `tasks/tasks_map.json`, `tasks/ROADMAP.html`; not when
`tasks/` is a layout symlink into a repo) and `.claude/angon/`; remove angon's git hooks (by their marker) in the
manifest's `git_hooks` repos and rename a chained `<name>.angon-orig` back; and restore the newest
`notes/angon_backup/<stamp>/<path>` copy of a file `render --adopt` took over, only where that path is removed now
or free. It SHALL keep `tasks/`, `notes/`, `docs/`, `angon_local/`, `.claude/angon.config.json`, seeded files and
project-owned files (`Makefile`, `CLAUDE.local.md`, `.claude/settings.local.json`), and touch nothing else inside
the repos. `.claude/settings.json` is wholly generated (user rules live in `settings.local.json` or the config's
`permissions`), so it is removed and an adopted original restored. With the config kept, `install.sh` afterwards
skips the questions and installs the init skills again.
Refs: task #0176

#### Scenario: uninstall with a chained hook
- **GIVEN** an installed project whose repo `api` had its own `pre-push` hook before install
- **WHEN** `uninstall --yes` runs
- **THEN** the tree equals the tree before install, apart from the kept dirs and the config, and `api`'s
  `pre-push` is the user's hook again

#### Scenario: install again
- **GIVEN** a project after `uninstall --yes`
- **WHEN** `install.sh` runs
- **THEN** it exits 0 without "already exists" and the init skills are installed

#### Scenario: adopted CLAUDE.md
- **GIVEN** a project whose own `CLAUDE.md` was taken over with `render --adopt`
- **WHEN** `uninstall --yes` runs
- **THEN** `CLAUDE.md` is the user's file again and `notes/angon_backup/` stays
