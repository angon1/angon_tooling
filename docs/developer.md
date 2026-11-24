# Developer guide

Where each thing lives in this repo, and how to add a component or a stack. Layout rationale: ADR
[0010](decisions/0010-target-structure-and-naming.md); how the parts work: [architecture.md](architecture.md).

## What is where
| entry | what lives there |
|---|---|
| `angon/` | the library: all logic, stdlib only, importable without Claude Code; shipped whole to `.claude/angon/lib/` |
| `components/` | one dir per component: `component.json`, prompts, entry scripts, templates |
| `stacks/` | knowledge per technology, `<name>.md` ([README](../stacks/README.md)) |
| `packages.json` | packages (user needs) -> components, and presets (ADR 0021) |
| `options.json` | wizard questions per config key (ADR 0023) |
| `scripts/` | `angon.py` (public CLI, into `angon.cli`) and dev-only scripts |
| `tests/` | the pytest suite, flat; `golden/`: recorded render and `tasks.py` snapshots |
| `evals/` | headless Claude Code scenarios, manual ([README](../evals/README.md)) |
| `recipes/` | own-skill recipes ([README](../recipes/README.md)) |
| `fixtures/` | `shop/`, the small multi-repo project for demos and evals ([README](../fixtures/README.md)) |
| `docs/` | this guide, architecture, ADRs (`decisions/`), features, baselines |
| `install.sh` | the install wizard, then the init skills |
| `README.md` | user guide (install, workflow, config) |
| `CHANGELOG.md` | release changes |
| `VERSION` | the bare version |
| `BACKLOG.md` | ideas and planned work |
| `.github/` | CI workflow (not the gate) |
| `.gitignore` | `__pycache__/`, `*.pyc`, `dist/` |

### angon/
- `cli.py`, `__main__.py`: `python3 -m angon` (also `contracts ...`); `__init__.py` stays empty.
- `config/`: config load and migration, `discover`, `wizard`, `init_step`, `export-setup`.
- `render/`: `render`, `apply-config`, `bootstrap`; overlay of `angon_local/`, settings, git hooks.
- `tasks/`: the task API (store, graph, close gate, reports, stats, roadmap) behind `tasks.py`.
- `contracts/`: the contract registry and its checks (ADR 0013).
- `guards/`: the PreToolUse guards (`git`, `env`, `tmp`, `tooling`).
- `maps/`: the code index; `db/`: schema maps and the DB MCP launcher; `env/`: `envrun`.
- Flat modules: `components`, `packages`, `options` (validators), `manifest`, `overlay`, hook logic (`status`, `context`,
  `hud`, `usage_guard`) and their state (`usage`, `prs`, `sessions`).

A hook imports only its own module, never `angon.render` or `angon.config`.

## Add a component
1. `components/<name>/component.json`: `description` and `requires` (required), `skills` (skill -> "use it
   when", one entry per skill), `renamed`, `templates` (`<src>` -> `{dest, kind: managed|seed}`), `state`
   (patterns under `.claude/angon/state/` that its code writes). Unknown keys fail (ADR 0011, 0022).
2. Content by convention: `claude.md`, `skills/`, `agents/`, `rules/`, `settings.json`, `bin/` and `hooks/`
   (entry scripts only: path bootstrap plus one call into `angon/`), `templates/` (every file declared). The
   layout and template variables: README, "Components".
3. Text needed only when another component is on goes in a `{{#other}}…{{/other}}` section.
4. Add it to exactly one package in `packages.json`; its `requires` must come earlier in the declaration order.
5. Tests: logic in `tests/test_<area>.py`; update `tests/test_packages.py` (package list, pinned cross-package
   needs); `tests/test_disabled_component.py` picks it up by itself; re-record the golden (below). The README
   components table gets a row.

## Add a stack
Add `stacks/<name>.md` with frontmatter `description` and `tech_tokens` (matched against the tech that
`discover` detects), then `## Rules` (short, into the repo rule) and `## Knowledge` (into the specialist).

## Test
- Suite: `uv run --no-project --python 3.13 --with pytest pytest -q tests`. The live-Postgres test of `dbmap`
  runs only with `ANGON_TEST_PG_URI` set to a throwaway database (it drops the `public` schema).
- Matrix, the release gate (ADR 0002): `python3 scripts/test_matrix.py` (3.12, 3.13, 3.14).
- Golden: `python3 scripts/golden.py record [shop|playground|tasks]` re-records the render text snapshots (default)
  or the `tasks.py` golden; review the git diff (architecture, `scripts/golden.py`).
- Fixture: `python3 scripts/make_fixture.py <target> [--render | --bare]`.
- Evals (real model usage, by hand): `python3 scripts/run_evals.py <scenario> --out DIR`; see
  [evals/README.md](../evals/README.md).
