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
- the git repos, each with `empty`, the detected `tech` and `suggested_stacks`;
- non-repo dirs;
- whether a config already exists;
- the available stacks, components, packages (each with the components it `needs` from other packages) and presets.

If `$ARGUMENTS` names a file (a project description, blueprint, or `notes/project_scan.md` from angon-adopt),
read it now. If none is given, use `description_candidates` from discover and ask the user to confirm before
using one. It is the primary source for repo roles, stacks and conventions, especially for empty repos.

If a config already exists, show the user its current contents. Ask whether to update it or regenerate as-is
(regenerate as-is means the `--regenerate` path above). If render or apply-config says the config is an older
`schema_version`, it prints the exact migration steps: propose them to the user as a draft (step 4).

### 2. Repos
- **Repos with code:** for each, read only the minimum needed: README, manifest files (pyproject/package.json/
  Makefile/CI workflow). Fill in a one-line description, the tech, the test command and the stacks
  (start from `suggested_stacks`).
- **Empty repos:** tech detection has nothing to go on. Take the role, tech and stacks from the description
  file, or ask the user. Set `test_command` to the command the chosen tech will use (e.g. `uv run pytest`,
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
3. Packages to enable. Show the packages with their descriptions from discover (`available_packages`).
   Default: the preset `recommended`; add `databases` when the project has a database (it needs the
   `databases` config, question 11), `openspec` when a repo uses OpenSpec (question 4), `statusline` for the
   HUD. `core` is always on. Single components (e.g. a local one) go in `components`. Some components pull in
   others (e.g. `session-status` requires `tasks`): a package's `needs` names them.
4. The repos table: name, alias, description, stacks, test command, lint command, branches, git level.
   Show it as a table so the user can correct it in one reply.
   - `test_command: null` = the repo has no tests (e.g. a docs repo).
   - `lint_command`: the repo's lint/format check (e.g. `uv run ruff check && uv run ruff format --check`,
     `npm run lint`); it runs before every commit. Take it from the repo's scripts/CI when present.
   - `git`: how much git the agents do without asking: `ask` (commit/push only on request), `commit`
     (default: commit green steps on the task branch, push and PR on request), `push` (commit, push the task
     branch, open the PR). Never merge. With the `permissions` component the level is enforced: render writes
     `ask`/`allow` rules for commit, push and `gh pr create`, so Claude Code prompts in every mode.
   - `"workflow": "trunk"` = work directly on the base branch, no task branches (typical for a docs repo).
   - `spec`: from discover's `spec` per repo (`openspec` / `speckit`; omit for none). The specialist then
     reads the specs and reports a spec delta. For an OpenSpec repo, also offer the `openspec` package: a
     behavior-changing task becomes one OpenSpec change (validated and archived at close). It needs the
     `openspec` CLI (Node >= 20.19, installed by the user); `"openspec": {"command": "openspec"}` sets how it
     is called (e.g. `npx -y @fission-ai/openspec@<version>` to pin one). Without the package the repo is only
     detected and respected.
5. Base branch (default `main`), task types (default feature | bugfix | hotfix | analysis), and commit
   message format (default `[{task_id}] {short description}`. Not `#{task_id}`: GitHub turns `#0001` into a
   link to PR/issue #1).
6. **Will other people follow this project** (teammates, a reviewer, the owner on another machine)?
   - If yes, propose a **docs repo** (hub) holding project-wide docs, ADRs, the roadmap and the generated
     status page; `how-we-work.md`; the `docs` package; optionally a GitHub Projects mirror via
     `external_ref`.
   - If no, everything can stay private in project_dir.
7. **Working dirs** (`layout`): where do `tasks/`, `notes/`, `docs/` live, and which are versioned?
   - Default: plain private dirs in project_dir, unversioned.
   - With a hub repo, the usual answer: they live inside it, `docs/` tracked, `tasks/` and `notes/`
     gitignored there.
   - Also ask where the status page goes (default `tasks/STATUS.md`; with a hub e.g.
     `docs/project/status.md`).
8. **Models** (`models`). Propose the defaults, and the user changes any of them in one reply:
   - `coordinator`: `opus` (the session in project_dir; `null` = leave it to the user's own `/model`);
   - `specialists`: `sonnet` (repo specialists and `angon-db-specialist`; `opus` for harder code, `inherit` = the
     coordinator's model);
   - `helpers`: `haiku` (`angon-code-searcher`, `angon-log-reader`).
   - per repo, only when one differs: `repos[].model` (e.g. `haiku` for a docs repo, `opus` for a hard core).

   An alias (`opus`, `sonnet`, `haiku`, `fable`) always means the newest model of that family. A full ID
   (`claude-sonnet-5-5`) pins one version. A config with the old `specialists.model` key: move its value to
   `models.specialists`.
9. If `handoff` is enabled: the context sizes to warn at, in tokens (default 200000 and 400000). They are
   absolute on purpose: every request re-reads the whole context, so cost grows with size whatever the window.
10. **Env** (with the `env` component, package `environment`). The default model, simple on purpose:
    - local values only in each repo's gitignored `.env`, copied from `.env.example`;
    - remote resources (QA/staging databases, external API keys) only in the user's system env (`export` in
      `~/.bashrc`). The config maps a key to the variable NAME (`system_env`).

    Ask which remote resources exist, by name only. A repo that already uses another convention (discover
    `--deep` → `deep.env`: direnv, a secret manager) keeps it as a repo rule.

    Then ask the env access (ADR 0007): may the agent read a repo's `.env` fully (`allowed`), only its own
    gitignored `.env.local` (`local`), or never (`forbidden`, the default)? Set the answer for most repos as
    `env.access`, and `repos[].env_access` only for a repo that differs. `allowed` puts real values into the
    agent's context: suggest it only for repos whose `.env` holds throwaway local values. Do not choose `local`
    for a repo whose framework already uses `.env.local` for real local secrets (Vite, Next.js): the agent would
    read them; use `forbidden` there.
11. **Databases** (only if the project has one — alembic/migrations, a DB service in compose, or the
    description says so): enable `db` (it requires `env`)? Then, per database (e.g. `local`, `qa`):
    - a name (lowercase, it names the MCP servers `angon-<name>_ro` / `angon-<name>_rw`). The user picks a database by
      this name ("check X in qa").
    - the env var NAMES: either one URL var (`postgresql://user:pass@host:port/db`) or
      host/port/name/user/password vars. **Never values.**
    - local? A local database (e.g. the compose container, reached on its published host port) reads its
      variables from its owner repo's `.env` (or `env_repo`). A remote one reads only the system env.
    - access: `read_only` (default). `read_write` is allowed only for a local DB, and every write still asks
      the user.
    - the owner repo (where the models and migrations live).

    For a remote database, recommend a read-only endpoint or user (an Aurora reader endpoint, an RDS/Cloud
    SQL/Azure read replica, or at least a SELECT-only role).

### 4. Write the config
Re-run `discover` right before writing, so components, packages or stacks added to angon_tooling in the meantime are
not missed. Then:
1. Write the config as a draft: `notes/angon.config.draft.json` (shape below). Never write
   `.claude/angon.config.json` yourself — Claude Code guards `.claude/` and would prompt for the write.
2. Run `python3 angon_tooling/scripts/angon.py apply-config notes/angon.config.draft.json`. It validates
   everything (packages, components, repos, databases, templates) and only then installs `.claude/angon.config.json`.
   On an error, fix the draft and run it again. To change the config later, edit the draft (or copy the
   current config to it) and apply it again.
```json
{
  "schema_version": 3,
  "project_name": "...",
  "project_description": "...",
  "language": "English",
  "packages": ["recommended"],
  "components": [],
  "repos": [
    {"name": "repo-a", "alias": "a", "path": "repo-a", "description": "one line",
     "tech": ["python", "fastapi"], "stacks": ["python-uv", "fastapi", "docker", "github-actions"],
     "test_command": "uv run pytest", "lint_command": "uv run ruff check", "git": "commit", "spec": "openspec",
     "env_access": "local", "rules": ["optional repo-specific rule"]},
    {"name": "repo-docs", "alias": "docs", "path": "repo-docs", "description": "project docs hub",
     "tech": ["markdown"], "stacks": [], "test_command": null, "workflow": "trunk", "git": "push"}
  ],
  "layout": {"home": "docs", "dirs": {"tasks": "tasks", "notes": "notes", "docs": "docs"},
             "tracked": ["docs"], "status_page": "docs/project/status.md"},
  "conventions": {
    "base_branch": "main",
    "task_types": ["feature", "bugfix", "hotfix", "analysis"],
    "commit_format": "[{task_id}] {short description}"
  },
  "models": {"coordinator": "opus", "specialists": "sonnet", "helpers": "haiku"},
  "handoff": {"warn_at_tokens": [200000, 400000]},
  "tmp_guard": {"allow": []},
  "git_guard": {"hide_attribution": true, "commit_gate": true},
  "permissions": {"allow": [], "ask": [], "deny": []},
  "tooling": {"editable": false},
  "env": {"access": "forbidden"},
  "system_env": {"maps_api_key": "MAPS_API_KEY"},
  "databases": {
    "local": {"engine": "postgres", "local": true, "access": "read_write",
              "url_env": "DATABASE_URL", "owner_repo": "a"},
    "qa": {"engine": "postgres", "local": false, "access": "read_only",
           "host_env": "QA_DB_HOST", "port_env": "QA_DB_PORT", "name_env": "QA_DB_NAME",
           "user_env": "QA_DB_USER", "password_env": "QA_DB_PASSWORD", "owner_repo": "a"}
  }
}
```
`layout` only with a hub repo (without it, tasks/notes/docs are plain private dirs; `status_page` alone is
allowed). Render links `tasks/`, `notes/`, `docs/` into the home repo. It never moves content: a non-empty real
dir in the way is reported, and the user moves it. It warns when a private dir is not gitignored in the home
repo.
`tooling.editable: true` only for someone working on their own fork of angon_tooling (lifts the guard that keeps
project sessions out of `angon_tooling/`; project-specific tooling changes go to `angon_local/` instead).
`databases` only with the `databases` package (component `db`); the map path defaults to `docs/db/<name>/schema.md`. `render` refuses
read_write on a non-local database.

### 5. Render
1. Run `python3 angon_tooling/scripts/angon.py render`.
2. If it refuses because of pre-existing files (e.g. an old `CLAUDE.md`), show the user the list and ask.
   Only with their yes, re-run with `--adopt`. That backs the files up to `notes/angon_backup/`.
3. Seeded files (`*` lines in the output, e.g. the project map) are created once and belong to the project. Later
   renders never overwrite them.
4. If `env` is enabled:
   - Run `.claude/angon/bin/envrun --sync <repo>` for every repo that has a `.env.example` and uses the
     default model. It creates the repo's gitignored `.env` (or fills missing and empty names) with the
     local defaults, so the local stack can start right away. It refuses when git does not ignore `.env`:
     tell the user to add it to that repo's `.gitignore`.
   - Report what was filled. Names that are still empty are real secrets: tell the user which
     `<repo>/.env` they go in, and let the user fill them in.
   - Run `.claude/angon/bin/envrun --system`. For each missing name, give the user the `export NAME=...`
     line for `~/.bashrc` (they restart Claude Code afterwards).

### 6. Code index and project map (only if `maps` is enabled and some repo has code)
If `db` is enabled: run `.claude/angon/bin/dbmcp check <db>` for each database. If names are missing, give
the user its instructions (which names, which repo `.env` or `export` line, the format) and continue — the specialist
and the db maps work once the user has filled them in. If everything is set, offer `/angon-update-db-map all`.

Run `python3 .claude/angon/bin/code_index.py build` (about a second, no tokens). Offer `/angon-update-project-map`:
it costs some tokens, and the user decides. For empty repos, the seeded project map is enough until code exists.
Skills from this render load only after a restart, so offer the project map for after the restart.

### 7. Report
- The components enabled (render prints them), the repos table and the files generated.
- Next steps:
  - **restart Claude in project_dir** so the new CLAUDE.md, rules, hooks, agents and skills load;
  - then plan work with `/angon-plan-tasks <feature or materials>` (e.g. the skeleton + MVP from the
    description). From then on the user just asks "what is next?" and says "ok, do it".
