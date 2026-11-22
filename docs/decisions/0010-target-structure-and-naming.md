# 0010 — Target structure and naming

- **Status:** accepted. Amended 2026-11-22 by task #0128 (decided by: project owner, 2026-11-22, task #0128):
  step 3 row 1 (`modules/` -> `components/`) ran before steps 1-2, because the rename touches about 15 lines of
  `scripts/angon.py` and the logic extraction then writes thin entry scripts on their final paths
- **Date:** 2026-11-16
- **Decided by:** project owner, 2026-11-16, task #0057

## Context
Today the repo has three places for logic and no importable code:
- `scripts/angon.py` (1712 lines): config, render, discover, export-setup, git hook install, the whole CLI;
- `modules/<m>/bin/` and `modules/<m>/hooks/` (about 4000 lines): instance scripts and Claude Code hooks, mixed
  with prompts. Render copies them byte-for-byte to `.claude/angon/bin|hooks/`, so they cannot share code:
  `session_status.py` and `dbmcp` load a sibling script by file path, `overlay_digest` exists twice, and
  `session_status.py`, `tasks.py stats` and the eval checks each read `tasks/*/task.json` themselves;
- `modules/<m>/` also holds three kinds of files to copy (`templates/`, `seed/`, `root/`), and `profiles/` sits
  beside it without being a module.

M3 (contracts) and the single task API need a library that tests can import without Claude Code. M2 creates the
place for new code and moves nothing; the moves are M5. This ADR fixes the target, the names and the move order,
so tasks #0058-#0061 and M5 build towards one layout. The `component.json` schema is ADR work of task #0061 and
is only referenced here.

Facts that shape the decision (checked in the code, not only in the docs):
- an instance has no installed tooling: scripts run as `python3 .claude/angon/bin/<file>`, hooks as
  `python3 "$CLAUDE_PROJECT_DIR/.claude/angon/hooks/<file>"`. These paths are in rendered permission rules,
  `settings.json`, skills and `CLAUDE.md`;
- `python3 angon_tooling/scripts/angon.py <command>` is the public command (README, `install.sh`, skills, the
  rendered `CLAUDE.md`);
- a project overrides upstream files by path in `angon_local/modules/<m>/...` and `angon_local/profiles/`;
- stdlib only, Python >= 3.12, no `pip install`, no `pyproject.toml`.

## Options
1. **Keep the layout, share code through one extra helper file per module.** No move at all. Scripts still load
   each other by path, logic stays untestable without rendering a project, `angon.py` keeps growing, and M3 adds a
   fourth pile.
2. **One `angon/` library, shipped whole into the instance; thin entry scripts keep their instance paths.** New
   code is importable and unit-testable; nothing a user or a prompt refers to changes path. Cost: one new instance
   directory, a three-line path bootstrap in every entry script, and a rule to keep the library import cheap.
3. **Installable distribution (`pyproject.toml`, console script `angon`, `pip`/`uv tool install`).** The
   standard Python answer and the cleanest imports. It adds an install step and a second source of the version,
   lets the installed library and the rendered instance drift apart, and needs an environment that hooks can
   reach on every tool call. Against "stdlib only, clone and run".

## Decision
Option 2.

### Target tree
```
angon_tooling/
  install.sh  README.md  CHANGELOG.md  VERSION  BACKLOG.md
  angon/                  the library: all logic, stdlib only, importable without Claude Code
    __init__.py           empty: importing `angon` imports nothing else
    __main__.py  cli.py   the CLI (`python3 -m angon`, and the launcher below)
    tasks/                task store, ids, queue, stats: the only task API (M2, #0059)
    config/  render/      from scripts/angon.py (M5)
    guards/               git, env, tmp, tooling decisions (M5)
    contracts/  maps/  db/   M3 and later
  components/<name>/      content for Claude Code plus thin entry scripts
    component.json        schema: ADR of task #0061
    claude.md  settings.json  skills/  agents/  rules/
    bin/  hooks/          entry scripts only: path bootstrap + one call into angon/
    templates/            every file to copy; seed or managed is declared in component.json
  stacks/                 per-technology knowledge (today profiles/)
  packages.json           packages (user needs) -> components; presets
  scripts/                angon.py (launcher) and dev-only scripts
  tests/  evals/  fixtures/  docs/  dist/ (gitignored)
```

### Names
| term | meaning | replaces |
|---|---|---|
| **component** | one unit of rendered tooling: `components/<name>/` with `component.json`. What render enables, orders and owns files for | module (`modules/<m>/`, `module.json`) |
| **package** | a user need ("databases", "secrets and environment") that maps to a list of components in `packages.json`. What the installer and the config talk about | — |
| **preset** | a named set of packages in `packages.json` (`recommended`, `full`) | — |
| **stack** | a knowledge file for one technology, `stacks/<name>.md` (`## Rules`, `## Knowledge`) | profile (`profiles/<name>.md`) |
| **profile** | retired. No new code, doc or config key uses it | — |
| **library** | the Python package `angon/`. Never called "package" in docs, to keep that word for user needs | — |

"Module" stays valid only for the existing `modules/` dir and `module.json` until M5 moves them.

### Where the library ships and how scripts import it
- Render copies `angon/**/*.py` whole to `.claude/angon/lib/angon/`, byte-for-byte, manifest-tracked like `bin/`
  and `hooks/`. No subset per enabled component: one rule, and the library is small.
- Instance paths `.claude/angon/bin/<file>` and `.claude/angon/hooks/<file>` stay the stable interface. An entry
  script finds the library from its own location, never from the cwd or an environment variable:
  ```python
  sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
  from angon.tasks import ...
  ```
  `bin/` and `hooks/` are both one level under `.claude/angon/`, so the line is the same in every script.
- In the tooling checkout the library is imported from the repo root (`tests/conftest.py` puts the root first on
  `sys.path`; `python3 -m angon` from the root). Entry scripts are tested as today: from a rendered project.
- `angon_local/` does not overlay the library. A project that needs different logic uses `tooling.editable`.
- CLI entry point: `angon/__main__.py` -> `angon.cli.main`. In M2 it carries new commands only and
  `scripts/angon.py` is unchanged. At M5 step 2 `scripts/angon.py` becomes the launcher (puts the repo root at
  `sys.path[0]`, calls `angon.cli.main`), so the public command keeps its path.
- Name clash to respect until then: `scripts/angon.py` is also importable as `angon`. Nothing may put `scripts/`
  ahead of the repo root on `sys.path` (three tests and `run_evals.py` do `sys.path.insert(0, .../scripts)`
  today; task #0058 fixes them).

### What M2 does (no moves)
`angon/` with `cli.py` and `tasks/`; render ships it to `lib/`; `modules/tasks/bin/tasks.py` becomes a thin CLI
over `angon.tasks`; `session_status.py` and the skills use the library. The golden render test's expected-change
list is exactly: new files under `.claude/angon/lib/`, and the changed bytes of `tasks.py` and
`session_status.py`.

### Move map for M5 (in order; golden render and behavior tests after every step)
| step | current path | target | note |
|---|---|---|---|
| 1 | logic in `modules/*/hooks/*.py`: `tmp_guard`, `tooling_guard`, `env_guard`, `git_guard` | `angon/guards/` | First: no rename, no config change, instance paths unchanged; the decision tables in `tests/guard_variants.py` already pin the behavior. One guard per commit, smallest first |
| 1 | logic in `session_status.py`, `context_monitor.py` | `angon/` (status, context) | Removes the duplicated `overlay_digest` |
| 1 | logic in `modules/*/bin/`: `check_maps.py`, `dbmap.py`, `dbmcp`, `envrun`, `fresh_main.py`, `prchecks` | `angon/maps/`, `angon/db/`, `angon/env/`, `angon/tasks/` | The entry scripts stay where they are, thin |
| 2 | `scripts/angon.py` | `angon/config/`, `angon/render/`, `angon/cli.py`; the file stays as launcher | Before any rename, so the renames below edit small files, and the `angon` name clash ends |
| 2 | `scripts/setup_template.sh` | next to the export-setup code in `angon/` | Moves with its only reader |
| 3 | `modules/<m>/` | `components/<m>/`, `module.json` -> `component.json` | One `git mv` commit for all (history stays readable), then the loader. `angon_local/modules/` -> `angon_local/components/`; render stops with a message on the old dir, no fallback |
| 3 | `modules/<m>/templates/`, `seed/`, `root/`, `githooks/` | `components/<m>/templates/` | Per component; destination and seed/managed come from `component.json`. Instance output identical |
| 4 | `profiles/` | `stacks/` | With the config migration `repos[].profiles` -> `repos[].stacks` (schema version bump) and `angon_local/profiles/` -> `angon_local/stacks/` |
| 5 | config key `modules` | `packages.json` + packages in the config | Last: it changes what users write, and it is the input of the M5 installer work |
| 6 | `README.md`, `docs/architecture.md`, feature docs | updated in place | "Where is what" on one page (M5 exit criterion) |

Stays where it is: `install.sh`, `README.md`, `CHANGELOG.md`, `VERSION`, `BACKLOG.md`, `docs/`, `.github/`,
`dist/` (gitignored matrix results), `tests/` (flat, no `unit/` level), `evals/` and `fixtures/` (top level:
`fixtures/shop/*/tests/test_*.py` must stay outside the `pytest tests` run, and the eval runner's paths are
recorded in baselines), `scripts/test_matrix.py`, `scripts/make_fixture.py`, `scripts/run_evals.py` (dev only).
`recipes/` is created by the milestone that needs it (M8), not by M5.

## Consequences
- Easier: logic is unit-tested by import; one task API; scripts share code without loading each other by path;
  M3 has a place (`angon/contracts/`); no path that a user, a prompt or a permission rule names changes before
  M5 step 3, and the instance paths never change.
- Harder: every instance carries the whole library, including code it never runs (config, render); a rendered
  instance is still a snapshot, so a library change needs a re-render like any other tooling change.
- A hook now pays for an import from `lib/` on every tool call: `angon/__init__.py` stays empty and a subpackage
  imports only what it needs (no `angon.render` import from a guard).
- A guard whose library is missing fails with an import error, which Claude Code treats as non-blocking, the same
  as any uncaught exception in a hook today. Render writes `lib/` and the entry scripts in one run, so this needs
  a hand-damaged instance.
- Python writes `__pycache__/` under `.claude/angon/lib/`. These files are not in the manifest; render must
  ignore them when it removes stale files and dirs (to verify in task #0058).
- Deviations from the vision's proposal, on purpose: thin entry scripts stay in the component (which entry
  scripts an instance gets is file ownership, the component's job) instead of `angon/hooks/`; `evals/` and
  `fixtures/` stay top level instead of under `tests/`; `settings.json` stays a component file.
- "Stack" now names two things until M5 step 4 settles the config keys: the knowledge files (`stacks/`) and the
  detected technology tokens in `repos[].stack`.
- M5 breaks project overrides by path (`angon_local/modules/`, `angon_local/profiles/`) and two config keys;
  each gets one migration note in the CHANGELOG and a clear render error, no compatibility layer.
