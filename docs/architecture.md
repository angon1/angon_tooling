# angon_tooling architecture

## Purpose
A layer over a project's repositories for Claude Code: a coordinator, one specialist agent per repo, tasks,
a project map with a code index, and guards. It is rendered into a project directory from a config and never writes tracked files into the repos.

## Structure
What is where on one page, and how to add a component or a stack: [developer.md](developer.md).

- `install.sh` — the install wizard (`angon.py wizard`: the config draft), then the init-phase skills.
- `scripts/angon.py` — the public CLI command, a launcher (repo root on `sys.path`, then `angon.cli.main`; ADR
  0010 step 2, task #0135). The same CLI runs as `python3 -m angon`. The logic lives in `angon/config/` (`base`:
  shared paths and constants; `load`: config validation and migration; `discover`; `wizard`; `init_step`: the
  init mode and the missing keys; `export_setup` with its `setup_template.sh`, which is not shipped to instances) and `angon/render/` (`overlay`: components over
  `angon_local/`; `githooks`; `context`; `settings`; `plan`; `commands`: `render`, `apply-config`, `bootstrap`).
  `render` generates `CLAUDE.md` and `.claude/` of a project from the enabled components and records what it wrote
  in a manifest (with the tooling commit and the `VERSION`). With git-guard enabled it also installs the git
  `pre-push` hook (L2, ADR 0001 / 0003), the `commit-msg` hook (commit subject format, ADR 0006) and, with the
  `tasks` component, the `pre-commit` commit gate (green `tasks.py test` record at the committed tree, ADR 0019) into
  `.git/hooks` of every repo that takes task branches; `.git/hooks` is local and untracked.
- `scripts/test_matrix.py` — runs the tests on every supported Python and writes the result attached to a
  release (the release gate, ADR 0002).
- `angon/` — the library (ADR 0010): importable stdlib-only Python, new code goes here; `python3 -m angon`
  (`cli.py`). Render copies it whole to `.claude/angon/lib/angon/` in every instance. `angon/tasks/` is the task
  logic (`store`, `graph`, `mapfile`, `ops`, `gate` (the close gate, ADR 0017), `reports` (subagent report capture and its format gate, ADR 0018, 0020), `stats`, `cleanup`, `roadmap` + `roadmap_render`, `cli` (the
  `tasks.py` and `roadmap.py` commands), `fresh_main`, `prchecks`, and the shared task layer of ADR 0031: `team` (the sync
  adapter interface and the transaction), `team_git` (the git backend), `team_drive` (the drive backend), `team_merge` (task.json field rules of the
  merge driver), `team_setup` (`tasks.py team init|join`); `angon/render/team.py` clones and checks the team repo, or links the drive folder). Since task #0129 the library holds the logic of
  every instance script and hook (ADR 0010 step 1): `guards/` (`tooling`, `tmp`, `env`, `git`, `worktree`, `owner`:
  the PreToolUse guards, and `shell`: the shlex splitting shared by env, tmp and tooling; each guard imports only its own
  module plus `shell`, so a tool call pays for one or two small imports), `status` (SessionStart),
  `context` (context monitor), `usage_guard`, `patterns` (PostToolUse pattern counter, ADR 0025), `hud` (also the statusLine entry), `overlay` (the `angon_local/`
  digest), `env/envrun`, `db/` (`mcp`: dbmcp, `dbmap`), `maps/code_index`. The repo root must come first on
  `sys.path`, because `scripts/angon.py` (the launcher) is also importable as `angon`. Hooks never import
  `angon.render` or `angon.config` (tested).
- `angon/contracts/` — the contract registry (ADR 0013): `registry` (config key `contracts`, validation, graph,
  pairing rule of `next`), `openapi` (operation table, additive/breaking classification), `check` (binding check,
  state file, close checks, freeze), `cli`. `components/tasks/bin/contracts.py` is its thin CLI; the binding check
  writes `.claude/angon/state/contracts.json` in the instance.
- `angon/maps/code_index.py` — the deterministic code index (ADR 0014): `build` writes
  `docs/index/code-index.json` from the repos' tracked files and the contract registry, `query` / `explain` read it.
- `components/<component>/` — one directory per component (ADR 0010): `component.json` (ADR 0011, validated by
  `angon/components.py` at render), its `CLAUDE.md` fragment, skills, agents, rules, entry scripts in `bin/` and
  `hooks/`, and every file to copy in `templates/` (declared in `component.json` with its destination and kind:
  `managed` is overwritten on every render, `seed` is written once and then belongs to the project). An entry script is only the path bootstrap (`../lib` from its own location) and one
  call into the library (`tests/test_entry_scripts.py` enforces the shape); render copies it to the stable instance
  path `.claude/angon/bin|hooks/<file>`.
  `state` lists the runtime files the component's code writes under `.claude/angon/state/`; render deletes every
  file there that no enabled component declares, and per-session files after 7 days (ADR 0022). Rendered text may
  hold `{{#<component>}}…{{/<component>}}` sections, kept only when that component is enabled; `{{#team}}…{{/team}}`
  is kept only with the `team` config key (`CONFIG_SECTIONS` in `angon/render/context.py`, the ADR 0022 rule applied
  to a config key).
- `packages.json` and `angon/packages.py` — packages (named groups of components) and presets (named groups of
  packages), validated on every render (ADR 0021). The config's `packages` and `components` resolve to a set of
  components (`angon/render/overlay.py` adds `requires` and orders it canonically: `core`, `packages.json` order,
  local components by name). The manifest records the resolved list as `components`; instance code reads it through
  `angon/manifest.py` (status, close gate, report format gate), never the config's `packages`.
- `stacks/` — per-technology knowledge (`stacks/<name>.md`) given to repo specialists through `repos[].stacks`.
- `fixtures/shop/` and `scripts/make_fixture.py` — a dev asset (not rendered into instances): a three-repo sample
  project and the one command that builds it into a dir, for demos and evals.
- `scripts/run_evals.py` and `evals/` — dev only: runs eval scenarios with headless Claude Code on the fixture,
  k runs per arm, and writes rates, models, versions and cost (ADR 0009). `scripts/make_playground.py` builds the
  same map arms from a pristine copy of a real project (`pg_*` scenarios: throwaway postgres, supervisor loop).
- `scripts/golden.py` and `tests/golden/` — dev only: text snapshots of the rendered shop fixture and a
  playground-shaped project (`tests/golden/playground/`): `render_<case>/` holds every rendered file as normalised text,
  `render_<case>_copies.txt` lists the files that are verbatim copies of a tooling source (library, entry scripts,
  managed templates, fixture repo files). `tests/test_golden_render.py` fails on a missing, extra or changed file with
  a unified diff; an intended change is re-recorded and reviewed in the git diff.
  `scripts/golden.py record tasks` is the behavior golden of `tasks.py`: `TASK_STEPS` on a copy of
  `tests/golden/tasks_project/` (a synthetic project shaped like a real task graph), recorded in
  `tests/golden/tasks_cli.json` and compared by `tests/test_tasks_golden.py`.
- `tests/` — pytest suite; it renders throwaway projects and runs hooks and scripts against them.

## Data flow
`.claude/angon.config.json` of a project → `render` → generated instance files in that project. At run time
Claude Code calls the instance's hooks (guards, session status, context monitor, report capture) and skills, and the skills
call the instance's scripts (`tasks.py` and others). Project-specific changes live in `angon_local/` and
replace upstream files at render.

Team drive backend (ADR 0031 option 2, task #0267). With `team.backend` `drive`, `team.remote` is the path (absolute
or `~/`, expanded on each machine) of a folder a sync client keeps in sync, and render links `<team.path>` to it, so
`tasks/` and `notes/` are live in the drive. `tasks.py` never syncs it: `pull`, `publish` and `undo` do nothing and a
transaction runs its op once. A claim creates `<task dir>/claim.lock` with `O_EXCL` (JSON `{owner, host, at}`, `at`
in UTC with microseconds), waits `SETTLE` (15 s) for the client, then re-reads the lock and the client's conflict
copies of it (`claim*.lock`): the earliest `at` (then owner) holds on every machine, whichever version the client
kept under the plain name. A loser removes its own lock; `release` removes the lock; `--take-over` replaces it. The
owner id is the global `git config user.email`. The derived files (`tasks_map.json`, the status page, `.lock`,
`.ids/`, `tmp/`) sync through the drive as well. Every sync point (`pull`) and `sync --repair` run the conflict-copy
scanner (task #0268): a file named as a client's copy (`x (1).ext`, `x (… conflicted copy …).ext`; OneDrive's `x-<HOST>.ext` is not matched) of
a file next to it, in a task dir or `notes/` and not machine-local (`LOCAL_ONLY`; the top-level `tasks/` files are
never scanned), is the other side of a conflict under the git backend's rules: a task.json copy is merged by
`team_merge` (C3), any other copy is moved to `<dir>/.conflicts/<UTC>-<host>/` (C4), several claim locks keep the
earliest as `claim.lock` and the task's owner follows it (C1). Task dirs sharing a local id (`tasks/.ids` syncs, but two
machines can reserve one id before the client meets) keep the one created first; the others get the next id after
the highest task dir, so two machines repairing at once pick the same one. An in-progress or blocked duplicate is
flagged, not renumbered; tasks whose `parent` or `depends_on` names a renumbered id are flagged, not rewritten. Every case flags the task and logs to `conflicts.log`; scans on two machines at
once converge on the next scan (best effort).
Drive limits (task #0276, README "Limits on a drive"): all of `notes/` (scratch, feedback, backups) and each task's
`tmp/` reach every member; a `task.json` copy merge has no base (a removed key can return, the task is flagged);
`team.remote` is one value for all machines, so each machine points the same `~/<name>` symlink at its mount.
Both backends: a list union cannot express a removal, and `created`/`updated` are local wall-clock times.

## Key decisions
- [0001 Three layers of base branch protection](decisions/0001-three-layers-of-base-branch-protection.md)
- [0002 Python 3.12 minimum and the local test matrix as the release gate](decisions/0002-python-3-12-minimum-and-local-test-matrix-as-release-gate.md)
- [0003 The pre-push hook (L2) covers `git push` only; plumbing pushes and hook switches stay in L1](decisions/0003-pre-push-hook-covers-git-push-only.md)
- [0004 L1 (Bash guard) covers plausible mistakes only](decisions/0004-l1-covers-plausible-mistakes-only.md)
- [0005 The git level is enforced by rendered permission rules](decisions/0005-git-level-as-rendered-permission-rules.md)
- [0006 The commit subject format is enforced by a commit-msg hook](decisions/0006-commit-subject-format-commit-msg-hook.md)
- [0007 Env access modes per repo: allowed, local, forbidden](decisions/0007-env-access-modes-per-repo.md)
- [0008 Narrowings of ADR 0005, 0006 and 0007 after the v0.2.0 review](decisions/0008-narrowings-after-the-v0-2-0-review.md)
- [0009 Evals run on an own headless runner, not `claude plugin eval`](decisions/0009-evals-run-on-an-own-headless-runner.md)
- [0010 Target structure and naming: `angon/` library, components, stacks, packages; M5 move order](decisions/0010-target-structure-and-naming.md) (extended by 0021)
- [0011 The component.json schema: requires, templates](decisions/0011-component-json-schema.md) (amended by 0022)
- [0012 Session HUD: statusLine module and state files](decisions/0012-session-hud-statusline-module-and-state-files.md)
- [0013 Contract model: registry, frozen copy, `next` gate, `tasks.py close`](decisions/0013-contract-model.md) (partly superseded by 0016 and 0029, amended by 0017)
- [0014 Map form: deterministic code index plus one short narrative page](decisions/0014-map-form.md)
- [0015 Hard checks over prompt rules: the M4 coverage table](decisions/0015-hard-checks-over-prompt-rules.md)
- [0016 Contract model amendments: spanning tasks and a missing `contract_ref`](decisions/0016-contract-model-amendments.md)
- [0017 Close gate: recorded check runs at the branch tree](decisions/0017-close-gate-recorded-check-runs-at-the-branch-tree.md) (amended by 0018, extended by 0019)
- [0018 Specialist report capture: SubagentStop hook, close check `report`](decisions/0018-specialist-report-capture.md) (extended by 0020)
- [0019 Commit gate: the pre-commit hook requires the green record of ADR 0017](decisions/0019-commit-gate-pre-commit-hook-requires-the-green-record.md)
- [0020 Report format gate: SubagentStop blocks a specialist report off the format once](decisions/0020-report-format-gate.md)
- [0021 packages.json and config schema 3: packages, presets, components, stacks, tech](decisions/0021-packages-json-and-config-schema-3.md) (extended by 0023)
- [0022 A disabled component leaves nothing: component sections and the `state` key](decisions/0022-disabled-component-leaves-nothing.md) (extended by 0023)
- [0023 The install wizard is the config source; /angon-init checks completeness](decisions/0023-install-wizard-is-the-config-source.md)
- [0025 Pattern proposals: deterministic counters, consent, decisions outside state](decisions/0025-pattern-proposals-deterministic-counters-consent-decisions-outside-state.md)
- [0026 Monorepo parts: logical repos sharing one git root (v1 sequential)](decisions/0026-monorepo-parts-logical-repos-sharing-one-git-root.md) (decision 4 partly superseded by 0029)
- [0027 Release archives: dev and tester, built from `git archive`; the source is the publication form](decisions/0027-release-archives-dev-and-tester-from-git-archive.md)
- [0028 The tooling collects and sends no data; network calls only where the user asked for one](decisions/0028-the-tooling-collects-and-sends-no-data.md)
- [0029 Parallel work on git worktrees per task](decisions/0029-parallel-work-on-git-worktrees-per-task.md)
- [0030 Ideas live under a code-created Backlog container](decisions/0030-ideas-live-under-a-code-created-backlog-container.md)
- [0031 Shared task layer for a team: a trunk-based git team repo behind a sync adapter](decisions/0031-shared-task-layer-for-a-team.md)
