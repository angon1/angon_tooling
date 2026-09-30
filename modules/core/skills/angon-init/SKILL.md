---
name: angon-init
description: Initialize or regenerate angon_tooling in this project_dir — discover repos, ask the user what cannot be detected, write .claude/angon.config.json and render the coordinator instance. Use when the user runs /angon-init or asks to set up / re-render the project tooling.
argument-hint: "[--regenerate]"
disable-model-invocation: true
---

# angon-init

You set up (or refresh) the angon_tooling coordinator instance in the current project_dir.
Arguments: `$ARGUMENTS`

The tooling source is the `angon_tooling/` dir in project_dir. It holds `scripts/angon.py`; if it is not
there, find the dir that contains `scripts/angon.py` and use its path. `angon.py` is deterministic: it renders
files from the config. **Your job is the judgment part:** discovery, questions, and writing the config.

## Mode: `--regenerate`
If `$ARGUMENTS` contains `--regenerate` and `.claude/angon.config.json` exists:
1. Run `python3 angon_tooling/scripts/angon.py render`.
2. Report the summary it prints (written / removed / unchanged). Ask **no** questions.

## Mode: init (default)

### 1. Discover
Run `python3 angon_tooling/scripts/angon.py discover`. It reports:
- the git repos found in project_dir, with the stacks detected from marker files;
- non-repo dirs;
- whether a config already exists;
- the available modules.

If a config already exists, show the user its current contents. Ask whether to update it or regenerate as-is
(regenerate as-is means the `--regenerate` path above).

### 2. Repos
- **Repos found:** confirm the list with the user. For each repo, read its README and manifest files
  (pyproject/package.json/Makefile/CI workflow) — only the minimum needed to fill: a one-line description,
  the stack, and the test command.
- **No repos found:** ask the user which of these they want:
  - **(a)** they name the repos → create each with `git init -b <base_branch> <name>`;
  - **(b)** they describe the project → you propose a structure (monorepo vs. multirepo, with a one-line
    rationale), and create the repos once they approve;
  - **(c)** they clone the repos themselves and re-run `/angon-init`.

  Do not create remotes.

### 3. Questions — one message, only what you could not detect
Ask everything in a SINGLE message, numbered, with your proposed default for each:
1. Project name and a 1–2 sentence description (propose one from what you read).
2. Language for talking to the user (default: English; files are always in English).
3. Modules to enable. Show the list with descriptions from discover. Default: all. `core` is always on.
   Some modules pull in others (e.g. `tmp-guard` and `handoff` require `tasks`).
4. Base branch (default `main`), task types (default feature | bugfix | hotfix | analysis), and commit
   message format (default `#{task_id}: {short description}`).
5. The test command per repo, where it was not detectable.
6. If `handoff` is enabled: the context window size of the model the user runs (default 200000) and the
   warning threshold (default 0.5).

### 4. Write `.claude/angon.config.json`
```json
{
  "schema_version": 1,
  "project_name": "...",
  "project_description": "...",
  "language": "English",
  "modules": ["core", "tasks", "tmp-guard", "handoff"],
  "repos": [
    {"name": "repo-a", "path": "repo-a", "description": "one line", "stack": ["python", "fastapi"],
     "test_command": "pytest -q"}
  ],
  "conventions": {
    "base_branch": "main",
    "task_types": ["feature", "bugfix", "hotfix", "analysis"],
    "commit_format": "#{task_id}: {short description}"
  },
  "handoff": {"context_window": 200000, "threshold": 0.5}
}
```

### 5. Render
1. Run `python3 angon_tooling/scripts/angon.py render`.
2. If it refuses because of pre-existing files (e.g. an old `CLAUDE.md`), show the user the list and ask.
   Only with their yes, re-run with `--adopt`. That backs the files up to `notes/angon_backup/`.

### 6. Report
- The modules enabled and the files generated.
- Next steps:
  - restart Claude in project_dir so the new CLAUDE.md, hooks, agents and skills load;
  - then start work with `/new-task`.
