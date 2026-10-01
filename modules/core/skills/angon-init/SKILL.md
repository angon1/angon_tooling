---
name: angon-init
description: Initialize or regenerate angon_tooling in this project_dir — dispatch to angon-start (nothing yet) or angon-adopt (existing code), or discover repos, ask what cannot be detected, write .claude/angon.config.json and render the coordinator instance. Use when the user runs /angon-init or asks to set up / re-render the project tooling.
argument-hint: "[--regenerate] [path to a project description / blueprint file]"
disable-model-invocation: true
---

# angon-init

You set up (or refresh) the angon_tooling coordinator instance in the current project_dir.
Arguments: `$ARGUMENTS`

The tooling source is the `angon_tooling/` dir in project_dir. It holds `scripts/angon.py`; if it is not
there, find the dir that contains `scripts/angon.py` and use its path. `angon.py` is deterministic: it renders
files from the config. **Your job is the judgment part:** discovery, questions, and writing the config.

## Dispatch (first, unless `--regenerate`)
Run `python3 angon_tooling/scripts/angon.py discover` and look at `suggested_mode`:
- `start` — no config, no repos with code, no description file in `notes/`: a brand-new project with nothing
  written down. Tell the user in one line, then read `.claude/skills/angon-start/SKILL.md` and follow it
  (pass on any idea from `$ARGUMENTS`).
- `adopt` — repos with code but no config: read `.claude/skills/angon-adopt/SKILL.md` and follow it.
- `init` — a config exists, or a description file is present (`description_candidates`), or `$ARGUMENTS`
  names one: continue with **Mode: init** below.

If the user's request clearly says otherwise (e.g. "just init, I'll answer the questions"), follow the user.
If those skill files are missing (an old bootstrap), run `./angon_tooling/install.sh --force` first.

## Mode: `--regenerate`
If `$ARGUMENTS` contains `--regenerate` and `.claude/angon.config.json` exists:
1. Run `python3 angon_tooling/scripts/angon.py render`.
2. Report the summary it prints (written / removed / seeded / unchanged). Ask **no** questions.

## Mode: init (default)

### 1. Discover
Run `python3 angon_tooling/scripts/angon.py discover`. It reports:
- the git repos, each with `empty`, the detected `stack` and `suggested_profiles`;
- non-repo dirs;
- whether a config already exists;
- the available profiles and modules.

If `$ARGUMENTS` names a file (a project description, blueprint, or `notes/project_scan.md` from angon-adopt),
read it now. If none is given, use `description_candidates` from discover and ask the user to confirm before
using one. It is the primary source for repo roles, stacks and conventions, especially for empty repos.

If a config already exists, show the user its current contents. Ask whether to update it or regenerate as-is
(regenerate as-is means the `--regenerate` path above).

### 2. Repos
- **Repos with code:** for each, read only the minimum needed: README, manifest files (pyproject/package.json/
  Makefile/CI workflow). Fill in a one-line description, the stack, the test command and the profiles
  (start from `suggested_profiles`).
- **Empty repos:** stack detection has nothing to go on. Take the role, stack and profiles from the description
  file, or ask the user. Set `test_command` to the command the chosen stack will use (e.g. `uv run pytest`,
  `npm test`). That command becomes true once the skeleton exists.
- **No repos at all:** ask the user which of these they want:
  - **(a)** they name the repos → create each with `git init -b <base_branch> <name>`;
  - **(b)** they describe the project → you propose a structure (monorepo vs. multirepo, with a one-line
    rationale), and create the repos once they approve;
  - **(c)** they clone the repos themselves and re-run `/angon-init`.

  Do not create remotes.
- Propose a short **alias** per repo when names are long (e.g. `angon-cv-updater-api` → `api`). Aliases name
  the specialist (`angon-api-specialist`) and the map/rule files.

### 3. Questions — one message, only what you could not detect
Ask everything in a SINGLE message, numbered, with your proposed default for each. Anything the description
file already answers is not asked again; just list it as "taken from <file>".
1. Project name and a 1–2 sentence description.
2. Language for talking to the user (default: English; files are always in English).
3. Modules to enable. Show the list with descriptions from discover. Default: all. `core` is always on.
   Some modules pull in others (e.g. `specialists` requires `maps`).
4. The repos table: name, alias, description, profiles, test command. Show it as a table so the user can
   correct it in one reply.
5. Base branch (default `main`), task types (default feature | bugfix | hotfix | analysis), and commit
   message format (default `#{task_id}: {short description}`).
6. If `specialists` is enabled: the model for specialists (default `inherit` = the same as the coordinator;
   `sonnet` is cheaper).
7. If `handoff` is enabled: the context window size and the warning threshold (default 0.5). Default the
   window to **your own current context window** (you know your model; e.g. 1000000 for a 1M-context session),
   and say which model you based it on.

### 4. Write `.claude/angon.config.json`
Re-run `discover` right before writing, so modules or profiles added to angon_tooling in the meantime are
not missed.
Claude Code guards `.claude/`, so this write asks the user for permission. That is expected: it is the one
file under `.claude/` you write. Everything else there is written by `angon.py`.
```json
{
  "schema_version": 1,
  "project_name": "...",
  "project_description": "...",
  "language": "English",
  "modules": ["core", "tasks", "tmp-guard", "handoff", "maps", "specialists",
              "git-guard", "permissions", "session-status", "feedback", "env"],
  "repos": [
    {"name": "repo-a", "alias": "a", "path": "repo-a", "description": "one line",
     "stack": ["python", "fastapi"], "profiles": ["python-uv", "fastapi", "docker", "github-actions"],
     "test_command": "uv run pytest", "rules": ["optional repo-specific rule"]}
  ],
  "conventions": {
    "base_branch": "main",
    "task_types": ["feature", "bugfix", "hotfix", "analysis"],
    "commit_format": "#{task_id}: {short description}"
  },
  "specialists": {"model": "inherit"},
  "handoff": {"context_window": 200000, "threshold": 0.5},
  "tmp_guard": {"allow": []},
  "git_guard": {"hide_attribution": true},
  "permissions": {"allow": [], "deny": []}
}
```

### 5. Render
1. Run `python3 angon_tooling/scripts/angon.py render`.
2. If it refuses because of pre-existing files (e.g. an old `CLAUDE.md`), show the user the list and ask.
   Only with their yes, re-run with `--adopt`. That backs the files up to `notes/angon_backup/`.
3. Seeded files (`*` lines in the output, e.g. the maps) are created once and belong to the project. Later
   renders never overwrite them.

### 6. First maps (only if `maps` is enabled and some repo has code)
Offer to run `/angon-update-repo-map all` and then `/angon-update-project-map` now. This costs some tokens, and the user
decides. For empty repos, the seeded maps are enough until code exists.

### 7. Report
- The modules enabled, the repos table and the files generated.
- Next steps:
  - **restart Claude in project_dir** so the new CLAUDE.md, rules, hooks, agents and skills load;
  - then plan work with `/angon-plan-tasks <feature or materials>` (e.g. the skeleton + MVP from the
    description), or start a single task with `/angon-new-task`.
