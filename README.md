# angon_tooling

Lightweight, modular Claude Code tooling for multi-repo projects. You clone it into a *project_dir*
(a plain, non-git working dir). It then generates a **coordinator instance** there: `CLAUDE.md` plus
`.claude/` (skills, agents, hooks). Claude runs in project_dir as the coordinator, and delegates work
per repo. In your repos it adds only git hooks (git-guard: `pre-push`, `commit-msg`, `pre-commit` in each repo
with task branches; a hook you already have is kept and chained). On a task branch (`feature/0001-...`) they check
your own commits too (subject `[{task_id}] ...`, tests green); bypass one with `git commit --no-verify`. Your commits
on `main` or any other branch keep their own subjects; pushes to the base branch are always rejected.

```
project_dir/
  angon_tooling/        # this repo (source)
  repo-a/  repo-b/      # your repos: only git hooks added
  CLAUDE.md  .claude/   # generated instance (from .claude/angon.config.json)
  tasks/                # one dir per task (task.json, memo, scripts/, logs/, tmp/) + generated tasks_map.json, STATUS.md
  notes/                # private notes
  docs/                 # maps, contracts, project docs
```
`tasks/`, `notes/` and `docs/` are plain private dirs by default. With `"layout": {"home": "<docs repo>", ...}`
they live inside a repo (e.g. a docs hub, `docs/` tracked and `tasks/` + `notes/` gitignored). Render then
links them from project_dir, so every path in the tooling stays the same.

## Installation
Requires Python >= 3.12 (stdlib only, no PyPI packages), `git` and the `claude` CLI. POSIX only (Linux/macOS/WSL).
Optional: `gh` (agents open PRs, PRs in the session HUD, `prchecks`), `uv` (component `db`: database map and MCP
server), `make` (the project Makefile of component `ops`).
Your repos live in a new parent dir (project_dir) next to angon_tooling: clone or move them there. angon_tooling
comes as the release archive `angon_tooling-<version>.tar.gz` (GitHub release assets), which unpacks to
`angon_tooling/`.
```bash
mkdir my_project && cd my_project
gh release download v<version> -R angon1/angon_tooling -p 'angon_tooling-<version>.tar.gz'   # or the browser
tar xzf angon_tooling-<version>.tar.gz           # developers: git clone the source repo instead, or symlink it
# clone or move your repos here (or let angon-init create them)
./angon_tooling/install.sh                       # the install wizard, then angon-init / angon-start / angon-adopt
claude                                           # then: /angon-init
```
`install.sh` runs the **install wizard**: the language Claude talks to you in, how to configure (the defaults
with no more questions, here, or with Claude in `/angon-init`), the packages (the preset `recommended`, plus
`databases` or `openspec` when your repos show them), how much git the agents do on their own (`conventions.git`)
and whether they may read your `.env` files. In a terminal the questions are lists: arrows move, space toggles a
package, Enter confirms. Where curses cannot run (Windows, `TERM=dumb`) they are numbered: `9,2` toggles those
packages, `+name -name` works too, Enter keeps. A summary lists the effects before anything is written. The target is
always the parent dir of the angon_tooling checkout (a symlinked checkout counts as being in the dir that holds
the link). It writes `notes/angon.config.draft.json` (the answers only, never `.claude/angon.config.json`),
`.claude/skills/{angon-init,angon-start,angon-adopt}/` and `.claude/angon/manifest.json`, and nothing else.
```
./angon_tooling/install.sh [--preset <names>] [--reconfigure] [--force] [--help]
  --preset a,b    answer every question: these packages/presets, defaults for the rest (no terminal needed)
  --reconfigure   change the answers of the config or the draft (pre-filled); /angon-init applies them
  --force         reinstall the init skills when they exist
```
Without a terminal (CI, evals) the wizard needs `--preset`, e.g. `--preset recommended`. With a config in place
(a teammate's `setup_<project>.sh`) it asks nothing. If the init skills already exist, install.sh stops before
the first question and names the flag that works (`--reconfigure` to change your answers). Ctrl-C at a question
writes nothing.

`/angon-init` then completes and installs the config and renders the full instance (`CLAUDE.md`, the rest of `.claude/`,
`tasks/`, `notes/`, `docs/`). Restart Claude after that first render so the generated CLAUDE.md, agents,
skills and hooks load.

## Workflow
```
/angon-init                 angon.py init-step says the mode and the missing keys (or --regenerate)
  ├─ nothing yet            → angon-start  interview → notes/project_description.md → local repos → init
  ├─ repos with code        → angon-adopt  discover --deep + per-repo scan → notes/project_scan.md → init
  ├─ description / config   → init         only the missing keys, one at a time → draft → apply-config → render
  └─ complete               → apply-config (when a draft is pending) → render
/angon-plan-tasks <feature> sized, dependency-ordered tasks (status planned) under a parent feature task
/angon-next                 "what is next?": in-progress work + the queue (one task, or a parallel set)
/angon-new-task <id>...|next start planned task(s) (or an ad-hoc one: <type> <slug> <repos>)
```
Day to day, the user needs no command names. Every skill but `/angon-init` is triggered by plain language, in any
language: the generated CLAUDE.md has a routing table ("use it when ...") and tells the coordinator to invoke
the matching skill. For example:
- "what is next?" → `/angon-next` shows the queue, one line why each;
- "ok, do it" → `/angon-new-task` starts the proposed task(s);
- "plan this feature: ..." → `/angon-plan-tasks`; "restart the backend", "why does it crash?" → `/angon-ops`;
- "the db map is stale" → `/angon-update-db-map`; "give me a setup script for a teammate" →
  `/angon-get-setup-script`; "context is getting heavy" → `/angon-handoff`;
- closing a milestone's last task → the coordinator announces it and plans the next milestone itself;
- a fresh session → the session-start status shows the queue and newest handoffs, and `/angon-next` picks up
  from there.

The one exception is `/angon-init`: it is user-only (`disable-model-invocation`), so Claude never starts it.
Asked in plain language to set up, re-init or re-render the tooling, the coordinator only replies with the
command to type: `/angon-init` (setup, missing keys only) or `/angon-init --regenerate` (re-render as-is).
After a change it made itself (a config draft through `apply-config`, a file in `angon_local/`) the coordinator
still runs `render` on its own.

**Sharing a project:** `/angon-get-setup-script` (or `python3 angon_tooling/scripts/angon.py export-setup`)
writes `setup_<project>.sh` (it prints its own step-by-step guide; `--guide` shows it alone). A teammate
runs it to clone all repos, get angon_tooling (yours unpacked from a release archive: the same release, by `gh
release download` or else its public URL; a checkout: a clone of its origin), the project config and names-only
env files, then runs
`claude` + `/angon-init`. No secrets are in the script.

## Monorepo
Each service of a monorepo is a **part**: a plain `repos[]` entry whose `path` is a subdir of one git repo (ADR
0026). There is no extra key; angon derives the git root from the nearest `.git`. Adopt and the install wizard
propose the parts when 2 or more subdirs have their own manifest.
```json
"repos": [
  {"name": "shop-api", "alias": "api", "path": "shop/apps/api", "stacks": ["python-uv"], "test_command": "uv run pytest"},
  {"name": "shop-web", "alias": "web", "path": "shop/apps/web", "stacks": ["react-vite-ts"], "test_command": "npm test"}
]
```
- Per part: its own specialist, path rule, test and lint commands, part-scoped close gate, and contracts between
  parts (`source` and `copy` relative to the part).
- Per git root: one task branch and one PR (also for a task on two parts), one base branch (parts with different
  `base_branch` stop config load), and fresh-main, the git hooks, the session status line and the PR cache run
  once.
- Paths must not overlap: the root itself cannot be a repo next to its parts.
- v1 is sequential: the parts of one root are one busy unit, so `tasks.py next` holds a task on one part while
  another part of the same root is in progress. Parallel parts (a worktree per task) are planned after 1.0.

## Claude files inside your repos
Claude Code runs from project_dir, so a repo's own Claude files are nested ones. Probed on Claude Code
2.1.302-2.1.332:
| repo file | under angon | copy it to (the repo file stays) |
|---|---|---|
| `CLAUDE.md`, `.claude/rules/` | loads (after the agent reads a file in that repo) | nothing to copy |
| `.claude/settings.json` | not applied (hooks, env, permissions) | config `permissions`; hooks/env in a local component's `settings.json` (`angon_local/components/<name>/`) |
| `.mcp.json` | not applied | `project_dir/.mcp.json` |
| `.claude/agents/` | not applied | `angon_local/components/<name>/agents/` |

`discover` (per repo: `claude_warning`) and `render` print one warning line per repo that has any of the last three.

## Who owns what
| class | files | render | checks |
|---|---|---|---|
| generated | `CLAUDE.md`, `.claude/**`, status page, `tasks_map.json`, `tasks/ROADMAP.html`, `docs/db/README.md`, `angon-get-fresh-main.sh` | overwrites; removes what is no longer produced | session start: instance older than tooling / config / `angon_local/` |
| maps (tooling-maintained, project-owned) | `docs/project-map.md`, `docs/db/<db>/schema.*` | seeds once, never overwrites | session start: db map behind the migrations |
| project-owned | seeded `Makefile`, `setup_<project>.sh`, `CLAUDE.local.md`, `.claude/settings.local.json`, `angon_local/**`, `layout.keep_in_project_dir` entries | seeds once, never touches again | none: no age, freshness or location checks |
| project data | `tasks/`, `notes/`, other `docs/` | dirs / symlinks only | `tasks.py cleanup` lists candidates by convention |

Three render-time warnings concern project-owned files, and each one is printed once: a project file that still names
a generated file this render removed (a component's `"renamed"` map gives the new name), an `angon_local/` file
whose upstream original changed after the override was made, and one whose upstream original was removed. The maps
ADR 0014 dropped (`docs/repos/`, `docs/api-contracts.md`, `docs/change-recipes.md`) get a warning on every render
while they exist; render never deletes them.

**Where a change goes:** a bug or a convention every project needs → angon_tooling. A project change that only
sets a value, list or level → a config key (below). Behavior specific to the project → `angon_local/`. Prose
conventions → `CLAUDE.local.md` or the repo's `rules`. Host problems, harness and gh CLI quirks are out of scope.

Project knobs (all optional; every config key is listed in `options.json`, and `apply-config` rejects a key that is
not there):
- `layout.keep_in_project_dir: ["count_loc.py"]` — top-level names `tasks.py cleanup` never lists.
- `repos[].lint_command` — runs before every commit next to `test_command` (Repos table, specialists, allowlist).
- `repos[].close_checks: [{"name": "e2e", "command": "make e2e", "paths": ["src/*"]}]` (default `[]`) — extra checks
  `tasks.py close` requires (ADR 0017) when the task branch's diff matches `paths` (globs, `*` crosses `/`; no
  `paths`: any change); recorded with `tasks.py test <id> --check e2e`, skipped with `--skip e2e --reason`. Name
  `[a-z][a-z0-9-]{0,30}`, unique per repo, not a built-in check name (`angon.tasks.gate.RESERVED`).
- `repos[].test_paths: ["tests/*", ...]` (default: `tests/`, `test/`, `test_*`, `*_test.*`, `*.test.*`, `*.spec.*`,
  `__tests__/` at any depth) — what counts as a test path for the close gate's `test-paths` check (a code change
  needs a test change); `[]` turns the check off.
- `models: {"coordinator": "opus", "specialists": "sonnet", "helpers": "haiku"}` (the defaults) — the coordinator
  session (`model` in `.claude/settings.json`; `null` leaves it to the user), the repo + db specialists, and the
  code searcher + log reader. Aliases follow the newest model of a family; a `claude-...` ID pins one. One person
  overrides the coordinator in `.claude/settings.local.json` or with `/model`; `repos[].model` puts one repo's
  specialist on another model.
- `repos[].spec: "openspec" | "speckit"` — the repo is spec-driven (discover detects it; session-status flags drift).
  The specialist reads the specs and reports the spec delta; the `openspec` component adds the full change flow.
- `conventions.git: "ask" | "commit" | "push"` (default `commit`) — the project's git level, asked by the wizard;
  `repos[].git` overrides it for one repo.
- `repos[].git: "ask" | "commit" | "push"` (default `conventions.git`) — how much git the agents do without asking:
  nothing (`ask`: every commit and push is asked); commit green steps on the task branch, push and PR asked
  (`commit`); or also push the task branch and open the PR (`push`). Never merge, never force-push the base
  branch (git-guard). With the `permissions` component the level is enforced by rendered `ask`/`allow` rules for
  `git -C <repo> commit|add|push`, `gh pr create` (strictest level of all repos) and `ask` rules for the cwd forms
  `git commit|push` (never allowed: they run in any directory), so Claude Code prompts even in auto or bypass
  mode (ADR 0005, 0008). Not time-boxed: change it when the
  project phase changes.
- `tasks: {"roadmap_html": true | false}` (default `true`) — whether `tasks.py build-map` writes `tasks/ROADMAP.html`; `false` stops writing it and leaves an existing file alone.
- `core: {"claude_md_words_soft_limit": 3000}` (default `3000`) — a soft word limit for the rendered `CLAUDE.md` (lines starting with `@` not counted): above it, render prints one warning with the count and the three largest sections, so you can review what could move to path-scoped rules or skills (`angon_local/`). Never fails the render; a value that is not a positive integer stops render and `apply-config`.
- `hud: {"max_tasks": 2}` (default `2`) — with the `hud` component: how many in-progress tasks the status line lists (lowest id first), then `+N more`; a large value lists all. Not a schema key: read from the config when the status line runs.
- `contracts: {"<id>": {"type", "provider", "source", "generate", "consumers": [{"repo", "copy", "codegen"}]}}` (optional, ADR 0013) — the registry of contract files: which file a provider repo exports (`source`, made by `generate`) and which consumer repos keep a byte copy (`copy`, types made by `codegen`). `type` is `openapi` (JSON) or `file` (any single file, compared by hash); the removed `narrative` type stops render and `apply-config` with the steps to migrate (ADR 0014); repos by name or alias; paths relative to the repo, no `..`; id `[a-z][a-z0-9-]{0,40}`. Render and `apply-config` list every invalid entry at once. Library: `angon/contracts/registry.py`.
- `env: {"access": "forbidden" | "local" | "allowed"}` (default `forbidden`) and `repos[].env_access` (per-repo
  override) — what the env guard opens (ADR 0007): nothing (`forbidden`); only the repo's top-level gitignored
  `.env.local`, which `envrun` loads over `.env` (`local`); or the repo's env files, dumps and names (`allowed`).
  The project default also covers the process env and env files outside the repos; a target the guard cannot
  place in one repo (a relative env path in a line with `cd`, a search above the repos) takes the strictest mode.
  An invalid value is rejected by `apply-config`/`render`. Do not choose `local` for a repo whose framework already
  uses `.env.local` for real local secrets (Vite, Next.js): the agent would read them; use `forbidden` there.

## Project-local tooling (`angon_local/`) and forks
`angon_tooling/` is the upstream starting point; a project session never edits it (the core `tooling_guard`
hook blocks writes there; read-only git, `fetch` and `checkout`/`switch` of a release tag stay allowed, so the
instance can be pinned). Project-specific changes live in `project_dir/angon_local/`, with the same layout:
```
angon_local/stacks/fastapi.md                           replaces the upstream stack (or adds a new one)
angon_local/components/tasks/skills/angon-new-task/SKILL.md replaces one file of an upstream component
angon_local/components/team/{component.json,skills/...}    a whole new component (enable it in `components`)
```
`render` overlays it (local file wins, new files are added; a local `component.json` replaces the upstream one
whole) and validates the merged tree (ADR 0011); `session-status` flags a changed overlay;
`export-setup` ships it to teammates. Ideas for everyone go to `notes/angon_feedback.md`.
Your own fork: set `"tooling": {"editable": true}` in the config to edit `angon_tooling/` directly.

## Your own skills
A repeated command or an MCP server you use a lot can become a project skill: build it in `angon_local/` (a local
component), no fork needed. The how-to is [docs/how-to/own-skill.md](docs/how-to/own-skill.md); ready skeletons are
in [recipes/](recipes/README.md) (`command-skill`, `mcp-skill`). The package `adaptation` (in `recommended`) notices
repeated commands and MCP use and proposes a skill at session start; you answer now, not now or never, and nothing
is built without your now. A `never` stays in `notes/angon_patterns.json`; `patterns.py show` lists what you decided.

## Updating
The instance is regenerated, never patched. A new release replaces `angon_tooling/` as a whole, in project_dir:
```bash
mv angon_tooling angon_tooling.old && tar xzf angon_tooling-<version>.tar.gz   # testers: the -tester archive
python3 angon_tooling/scripts/angon.py render   # or /angon-init --regenerate
python3 angon_tooling/scripts/angon.py doctor   # read-only check: each problem with one fix line
rm -rf angon_tooling.old
```
Nothing of yours lives in `angon_tooling/` (your overrides are in `angon_local/`, and a guard blocks edits
there), so replacing it loses nothing, and files upstream deleted do not linger. The session status says
`angon_tooling 0.12.0 → 0.13.0` until you render; a git checkout says how many commits it moved. After a change to
`.claude/angon.config.json` or `angon_local/`, run the same render. A new minor version can need config or
`angon_local/` edits: read the CHANGELOG "Migration from ..." of the version first (a git checkout can pin a
release tag: `git -C angon_tooling checkout vX.Y.Z`). Every generated file is recorded in `.claude/angon/manifest.json`. Files no longer produced (e.g. from a
disabled component) are removed. Pre-existing files are never overwritten silently: `render` refuses, and
`--adopt` backs them up to `notes/angon_backup/` first. Your own overrides go in `.claude/settings.local.json`
and `CLAUDE.local.md`, which are never touched.

## Uninstall
Run from project_dir:
```bash
./angon_tooling/uninstall.sh          # prints the plan: every path it would remove or restore; changes nothing
./angon_tooling/uninstall.sh --yes    # does it (= python3 angon_tooling/scripts/angon.py uninstall --yes)
```
It deletes every file render generated (the manifest lists them), the generated task views (status page,
`tasks/tasks_map.json`, `tasks/ROADMAP.html`; not when `tasks/` lives in a repo through `layout.home`) and
`.claude/angon/`, removes our git hooks from your repos (a hook of yours that ours chained, `<name>.angon-orig`, is
restored) and restores the files `render --adopt` took over (your `CLAUDE.md`, `.claude/settings.json`: the newest
copy in `notes/angon_backup/`, only where nothing else is at that path). Nothing else in your repos is touched.
`.claude/settings.json` is wholly generated, so it goes; your own settings belong in `.claude/settings.local.json`.

What stays: `tasks/`, `notes/` (with `notes/angon_backup/`), `docs/` (also the seeded `docs/project-map.md`),
`angon_local/`, `.claude/angon.config.json`, a `Makefile` from `/angon-ops-setup` (its targets call
`.claude/angon/bin/envrun`), `CLAUDE.local.md` and `.claude/settings.local.json`. With the config kept,
`./angon_tooling/install.sh` later installs again without questions. The last line of the output is the one step
left to you, `rm -rf angon_tooling`: the tool never deletes itself.

## Network
angon sends no data to us or to any third party: no telemetry, and `/angon-feedback export` only writes a local
file. Its outbound calls all go to services you configured, with your own credentials:

| call | when | target |
|---|---|---|
| `git push`, `gh pr create` | git level `push` only | your remote |
| `git fetch --prune` | `angon-get-fresh-main.sh` (`make fresh-main`) | your remote |
| `gh pr list` | in the background, for the HUD and the session status | GitHub, read-only |
| `gh pr view` | `tasks.py pr-state`, `prchecks` | GitHub, read-only |
| `git ls-remote`, `git clone` | the setup script `setup_<project>.sh` | the remotes in your config |
| `gh release download`, else `curl` | a setup script made from a release archive | the angon_tooling release |
| TCP connect, DNS lookup | component `db`: is the database port open | your database (from your env) |
| `curl` health probe | `make status` (component `ops`) | your local services |

The HUD's usage numbers come from Claude Code's status line input, not from a request. Claude Code itself sends
your conversation context to Anthropic, as always; that is outside angon. In the source repo,
`tests/test_network_allowlist.py` pins every network import and every program angon starts.

## Components
Each component in `components/<name>/` is self-contained and optional (`core` is always on); the config keys
`packages` and `components` select the enabled ones (Packages, below):

| component | provides |
|---|---|
| `core` | coordinator `CLAUDE.md` (Layout rendered from `layout`; role, routing and hard rules under a word budget; render warns above `core.claude_md_words_soft_limit`), path-scoped `.claude/rules/angon-tooling.md` (how to change the project's tooling), `angon-code-searcher` agent (helper model), `angon-init` (dispatcher), `angon-start` (new project interview), `angon-adopt` (scan existing repos), `angon-get-setup-script` (shareable `setup_<project>.sh` for teammates), `angon-feedback` (your own feedback entries and the local export, nothing sent), `angon-tips` + generated `.claude/angon/tips.mk` (`make -f .claude/angon/tips.mk [m=<component>]`: what each enabled component offers and what triggers it) — always on |
| `tasks` | `angon-next` + `angon-new-task` + `angon-plan-tasks` skills (planned tasks with dependencies; `tasks.py next` with a parallel set; closing reports a finished parent), `./angon-get-fresh-main.sh` (repos on a fresh base branch), `bin/prchecks` (waits for a PR's CI checks), `tasks.py` (task.json with an optional `model` per task, generated `tasks/tasks_map.json` + status page, `cleanup` candidates, read-only `stats` metrics, `pr-state` branch/PR/CI state), `roadmap.py` (roadmap view: milestones, one milestone, backlog, ideas; box or md, html writes `tasks/ROADMAP.html`), generated `tasks/ROADMAP.html` (one auto-refreshing page, written by `build-map`), memo template, path-scoped `.claude/rules/angon-tasks.md` (task workflow rules), SubagentStop hook `report_capture.py` (a subagent's final report into the task's `reports/`; close checks the specialist's, ADR 0018) |
| `tmp-guard` | PreToolUse hook blocking writes to `/tmp`/`$TMPDIR` — task scratch stays traceable in the task dir |
| `handoff` | UserPromptSubmit hook warning at context sizes (default 200k and 400k tokens) + `angon-handoff` skill |
| `maps` | `docs/project-map.md` (@imported: product, request flow, local run) + `angon-update-project-map` skill; `bin/code_index.py` (deterministic code index: `build`, `query`, `explain`; ADR 0014) |
| `specialists` | `angon-<alias>-specialist` agent per repo + path-scoped `.claude/rules/angon-repo-<alias>.md`, built from the repo's stacks (`repos[].stacks`): stack rules and `repos[].rules` go only into the repo rule (it loads for any agent that reads the repo's files; the agent points to it), stack knowledge only into the agent |
| `git-guard` | Git hooks installed by render in every repo with task branches: `pre-push` (L2: rejects pushes that update or delete the base branch) `commit-msg` (on a task branch `{type}/{NNNN}-...`, rejects a subject that does not match `conventions.commit_format`; merge/revert/fixup subjects pass; a format with no known pattern is not checked) and, with the `tasks` component, `pre-commit` (ADR 0019: on a task branch the commit's tree needs a green `tasks.py test` record of test and lint; off with `git_guard.commit_gate: false`; a commit in a linked worktree (`isolation: "worktree"`) matches no configured repo path and passes, a known limit). All apply to human commits and pushes too, `--no-verify` is the human way out; an existing hook is chained, `core.hooksPath` skips them with a warning, trunk repos get none. Plus a PreToolUse hook: no PR merges (`gh pr merge`, `gh api` REST/GraphQL; plus `permissions.deny` rules for `gh pr merge`), no switching off the pre-push hook (`--no-verify` / `core.hooksPath` on a push that may reach the base, `core.hooksPath` writes, `send-pack`, `http-push`) or the commit hooks (`git commit --no-verify` / `-n`, `-c core.hooksPath` on a commit), no local moves of the base branch (merge, rebase, cherry-pick, commit, reset, `branch -f`; trunk repos exempt), no pushes that update or delete it (trunk repos: no force-push or deletion of it), no Claude co-author trailers and hides Claude Code attribution (both off with `git_guard.hide_attribution: false`); it also looks behind wrappers, `VAR=` prefixes, one level of `sh -c` / `eval` and xargs; plausible mistakes only, what it cannot read passes (ADR 0004) |
| `permissions` | allowlist: read-only git per repo, `tasks.py`, each repo's test command; the git level as `ask`/`allow` rules for commit, push and `gh pr create` (ADR 0005); plus `permissions.allow/ask/deny` from the config |
| `session-status` | SessionStart hook: in-progress tasks (+ newest handoff), the queue, standing orders of in-progress milestones, another coordinator session active in the last 10 min, repo branches (trunk repos may be dirty), stale database maps, stale instance |
| `hud` | opt-in status line (`statusLine` entry + `bin/statusline.py`, ADR 0012): in-progress task(s) with the next unchecked step of the memo's Plan, model, context % (yellow 70, red 85), branch of the task's repos (`*` dirty, `≠` wrong branch), 5h / weekly usage when Claude Code sends it, plus a `UserPromptSubmit` hook that warns before the 5h limit; never fails, fits `COLUMNS`; `hud.max_tasks` sets how many tasks it lists. Needs `tasks` |
| `feedback` | the coordinator logs tooling friction to `notes/angon_feedback.md` by itself (package `feedback`, off in `recommended` except in the tester archive; your own entries: `/angon-feedback`, always on) |
| `db` | `angon-db-specialist` with a private Postgres MCP server per database (`angon-<db>_ro` restricted; `angon-<db>_rw` only for a local read_write DB, every write asks the user), `bin/dbmcp` (URI built from env var names, never printed), deterministic schema maps `docs/db/<db>/schema.md|json` + `/angon-update-db-map`, stale-map check at session start. Needs `env` and a `databases` config map |
| `ops` | project-owned `Makefile` in project_dir (up/down/restart/logs/ps/status/test/fresh-main, written by `/angon-ops-setup`; includes the generated tips, `make tips`), `/angon-ops` for day-to-day service control, `make roadmap`, `angon-log-reader` (helper model) summarizes logs. Needs `env` + `tasks` |
| `env` | local values only in each repo's gitignored `.env` (from `.env.example`); remote resources as `system_env` key → system env var NAME (exported by the user); `envrun <repo> -- <cmd>` (loads `.env`, then an optional `.env.local`), `--names/--check/--sync/--prune <repo>`, `--system`; guard hook keeps values out of the agent's context and files, per repo env access mode (`env.access`, `repos[].env_access`: forbidden / local / allowed) |
| `openspec` | opt-in, for repos with `"spec": "openspec"`: a behavior-changing task is one OpenSpec change (`new change` → artifacts as the plan → `validate --strict` → `archive` on the task branch), `/angon-openspec`, read-only CLI calls allowlisted. Needs the user-installed `openspec` CLI (`openspec.command`). Without it, spec repos are still detected (discover, session-status drift + active changes) and respected (specialist reads the specs, reports the spec delta) |
| `patterns` | PostToolUse hook (`Bash\|mcp__.*`, `hooks/pattern_count.py`, ADR 0025): counts repeated Bash command prefixes (`npm run`, `make test-api`) and MCP servers (`mcp__playwright`) with their distinct sessions in `.claude/angon/state/patterns.json`; argument-light keys (a plain second token is kept, so it may name a host or a file; no further arguments, paths, env values, output); shell basics and keywords, generic install keys, git, angon's own and the keys of the repos' test/lint commands are not counted; never prints. At session startup one `Pattern:` line proposes the top key over its threshold as a project skill (recipe path); `bin/patterns.py decide <key> now\|not-now\|never` records the user's answer in `notes/angon_patterns.json`, `show` lists counters and decisions; `tasks.py stats --json` exports the counters reduced to program-level keys. Needs `session-status` |
| `docs` | versioned docs convention: per-repo `docs/` (README, architecture, ADRs), project-wide hub (`layout.home`), ADR/docs templates, when a decision needs an ADR (written in the task, checked at close), features (`docs/features/<capability>.md`: requirements + GIVEN/WHEN/THEN scenarios in OpenSpec format; planning drafts the delta, the delivering task writes it, specialists report "Feature impact"), no user quotes in tracked docs; the full rules in path-scoped `.claude/rules/angon-docs.md` |

Stacks live in `stacks/` (see its README): a repo lists its stacks in `repos[].stacks`; `repos[].tech` holds the
detected technology tokens that `discover` matches against each stack's `tech_tokens` to suggest them. Maps are in `docs/`, not `.claude/`, because Claude Code
asks for approval on every agent write under `.claude/`.

### Packages and presets
`packages.json` groups the components into packages (what a user needs) and packages into presets (ADR 0021):

| package | components |
|---|---|
| `tasks` | tasks, handoff, session-status |
| `guards` | git-guard, tmp-guard, permissions |
| `specialists`, `maps`, `docs`, `openspec` | the component of the same name |
| `environment` | env |
| `services` | ops |
| `databases` | db (needs a `databases` map in the config) |
| `statusline` | hud |
| `adaptation` | patterns |
| `feedback` | feedback (in `recommended` only in the tester archive) |

The one preset, `recommended`, is tasks, guards, specialists, maps, docs, environment, services and adaptation. In the config:
```json
"packages": ["recommended", "databases"],
"components": ["journeys"]
```
- `packages` is required (it may be `[]`); it takes package and preset names. `components` (optional) adds single
  components, e.g. a local one from `angon_local/components/`. `core` is always on.
- The config is a set: render adds every `requires`, then orders the result canonically (`core`, the
  `packages.json` order, local components by name). Any spelling of the same set renders the same.
- Packages are only a way to write the config: the manifest's `components` is what an instance has, and every
  check works on components. `requires` may cross packages (`guards` needs the `tasks` component); `discover`
  reports each package's `needs`.
- Presets and packages are resolved at every render: render prints `components changed: +x, -y` when an upgrade
  or a config edit changes the set. To leave out one component of a preset, name packages or components instead.

Component layout (all parts optional except `component.json`):
```
component.json   {"description": ..., "requires": [...], "skills": {"<skill>": "use it when ..."},
                  "renamed": {...}, "templates": {"<file>": {"dest": ..., "kind": "managed|seed"}},
                  "state": ["<file under .claude/angon/state/>"]}
                 (schema: ADR 0011, checked at render; skills → the routing table in CLAUDE.md, every skill needs
                 an entry, a test checks it; every file under templates/ is declared; render deletes state files
                 no enabled component declares, ADR 0022)
templates/<src>  every file to copy, at its declared "dest" (relative to project_dir, may hold __repo__):
                 managed -> copied byte for byte on every render, manifest-tracked (the exec bit comes along;
                            e.g. .claude/angon/templates/memo.md, angon-get-fresh-main.sh)
                 seed    -> written once if missing (.md rendered), then project-owned; never overwritten
                            (e.g. docs/project-map.md, Makefile)
claude.md        fragment appended to the generated CLAUDE.md ({{var}} placeholders rendered)
                 (in every rendered text, {{#<component>}}...{{/<component>}} is kept only when that component is
                 enabled, ADR 0022)
skills/<name>/   -> .claude/skills/<name>/   (.md rendered)
agents/*.md      -> .claude/agents/           (rendered)
rules/*.md       -> .claude/rules/            (rendered)
bin/, hooks/     -> .claude/angon/bin|hooks/  (copied)
settings.json    deep-merged into .claude/settings.json
```
A `__repo__` in a file path renders that file once per repo, named by the repo alias, with extra variables:
`repo_name`, `repo_alias`, `repo_path`, `repo_description`, `repo_tech`, `repo_test_command`,
`repo_stacks`, `repo_stacks_rules`, `repo_stacks_knowledge`, `repo_extra_rules`, `repo_workflow`, `repo_spec`,
`repo_spec_line`, `repo_feature_line` (and `specialist_model` with the repo's own `model`).
Template variables: `project_name`, `project_description`, `language`, `base_branch`, `task_types`,
`commit_format`, `components`, `repos_table`, `layout_section`, `git_levels`, `env_access_list`, `docs_hub`, `repos_layout`, `specialists_list`,
`specialist_model`, `helper_model`, `openspec_command`, `openspec_repos`, `handoff_warn_at`, `rendered_at`, `skills_routing`; with `db` enabled also `db_names`, `db_list`,
`db_mcp_servers`.
An unknown variable is an error.

## Development
Where each thing lives, how to add a component or a stack, how to test (suite, local matrix, golden, fixture,
evals) and how to build the release archives: `docs/developer.md` in the source repo (the release archives carry
no developer files).

### Versions and releases
- `VERSION` holds the bare version (`0.1.0`); `angon.py --version` and `python3 -m angon --version` print it, and the manifest of a rendered
  instance records it as `tooling_version` next to `tooling_commit`.
- `CHANGELOG.md` lists the changes per release; tags are `vX.Y.Z` on `main`.
- Before a release, `python3 scripts/test_matrix.py` (in the source repo) on a clean tree writes
  `dist/test-matrix-v<version>.json` (version, commit, counts per Python). The release is made only when it says
  `ok: true`, and the file is attached to the GitHub release (ADR 0002).
- A release ships two archives, each with a `.sha256`, top dir `angon_tooling/` and no development files (tests,
  fixtures, evals, ADRs, dev scripts): `angon_tooling-<version>.tar.gz` (the normal release) and
  `angon_tooling-<version>-tester.tar.gz` (adds `TESTER.md`, and the `recommended` preset also turns on package
  `feedback`, so agents log friction by themselves). Unpack one in project_dir, then run `./angon_tooling/install.sh`.

The structure maps onto a Claude Code plugin; packaging as a (private) plugin is planned.

Ideas and planned future work live in `BACKLOG.md` in the source repo.

Not done yet, by design:
- **Task archive.** Done task dirs stay, because dependencies and the status page resolve them. `cleanup`
  prunes their `tmp/` instead.
- **Several people writing tasks.** Sequential `NNNN` ids and the generated map would conflict in git once
  several people create tasks in a shared `tasks/`. Ticket ids (`tasks.py new --ticket 3241`, children `3241-1`) avoid
  it for work that comes from a board; local ids still need a per-author or date-based form.

## License
MIT, see [LICENSE](LICENSE).
