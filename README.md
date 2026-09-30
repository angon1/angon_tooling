# angon_tooling

Lightweight, modular Claude Code tooling for multi-repo projects. You clone it into a *project_dir*
(a plain, non-git working dir). It then generates a **coordinator instance** there: `CLAUDE.md` plus
`.claude/` (skills, agents, hooks). Claude runs in project_dir as the coordinator, and delegates work
per repo. The tooling never writes into your repos.

```
project_dir/
  angon_tooling/        # this repo (source)
  repo-a/  repo-b/      # your repos — untouched
  CLAUDE.md  .claude/   # generated instance (from .claude/angon.config.json)
  tasks/                # one dir per task (task.json, memo, scripts/, logs/, tmp/) + generated tasks_map.json
  notes/                # private notes
```

## Quick start
```bash
mkdir my_project && cd my_project
git clone <angon_tooling url> angon_tooling      # or symlink a local checkout
# clone your repos here too (or let angon-init create them)
python3 angon_tooling/scripts/angon.py bootstrap # installs only the angon-init skill
claude                                           # then: /angon-init
```

## Updating
The instance is regenerated, never patched. Edit `angon_tooling/` (or `.claude/angon.config.json`), then:
```bash
python3 angon_tooling/scripts/angon.py render   # or /angon-init --regenerate
```
Every generated file is recorded in `.claude/angon/manifest.json`. Files no longer produced (e.g. from a
disabled module) are removed. Pre-existing files are never overwritten silently: `render` refuses, and
`--adopt` backs them up to `notes/angon_backup/` first. Your own overrides go in `.claude/settings.local.json`
and `CLAUDE.local.md`, which are never touched.

## Modules
Each module in `modules/<name>/` is self-contained and optional (`core` is always on):

| module | provides |
|---|---|
| `core` | coordinator `CLAUDE.md`, `code-searcher` agent (haiku), `angon-init` skill |
| `tasks` | `new-task` skill, `tasks.py` (task.json + generated `tasks/tasks_map.json`), memo template |
| `tmp-guard` | PreToolUse hook blocking writes to `/tmp`/`$TMPDIR` — task scratch stays traceable in the task dir |
| `handoff` | UserPromptSubmit hook warning at a context-usage threshold + `handoff` skill (handoff file + prompt for a fresh session) |

Module layout (all parts optional):
```
module.json      {"description": ..., "requires": [...]}
claude.md        fragment appended to the generated CLAUDE.md ({{var}} placeholders rendered)
skills/<name>/   -> .claude/skills/<name>/   (.md rendered)
agents/*.md      -> .claude/agents/           (rendered)
bin/, hooks/     -> .claude/angon/bin|hooks/  (copied)
templates/       -> .claude/angon/templates/  (copied)
settings.json    hooks merged into .claude/settings.json
```
Template variables: `project_name`, `project_description`, `language`, `base_branch`, `task_types`,
`commit_format`, `modules`, `repos_table`, `repos_layout`, `handoff_threshold_pct`, `rendered_at`.
An unknown variable is an error.

The structure maps onto a Claude Code plugin; packaging as a (private) plugin is planned.
