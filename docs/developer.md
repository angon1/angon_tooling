# Developer guide

What lives where, and how to add a component or a stack. Layout rationale: ADR
[0010](decisions/0010-target-structure-and-naming.md); how the parts work: [architecture.md](architecture.md).

## What is where
| entry | what lives there |
|---|---|
| `angon/` | the library: all logic, stdlib only; shipped whole to `.claude/angon/lib/` |
| `components/` | one dir per component: `component.json`, prompts, entry scripts, templates |
| `stacks/` | knowledge per technology, `<name>.md` ([README](../stacks/README.md)) |
| `packages.json` | packages (user needs) -> components, and presets (ADR 0021) |
| `options.json` | wizard questions per config key (ADR 0023) |
| `scripts/` | `angon.py` (public CLI) and dev-only scripts |
| `tests/` | the pytest suite, flat; `golden/`: recorded render and `tasks.py` snapshots |
| `evals/` | headless Claude Code scenarios ([README](../evals/README.md)) |
| `recipes/` | own-skill recipes ([README](../recipes/README.md)) |
| `fixtures/` | `shop/`, the small multi-repo project for demos and evals ([README](../fixtures/README.md)) |
| `docs/` | this guide, architecture, ADRs (`decisions/`), features, baselines |
| `install.sh` | install wizard, then init skills |
| `uninstall.sh` | `angon.py uninstall` |
| `README.md` | user guide |
| `CHANGELOG.md` | changes |
| `VERSION` | the bare version |
| `LICENSE` | MIT |
| `BACKLOG.md` | ideas and planned work |
| `.github/` | CI workflow (not the gate) |
| `.gitignore` | `__pycache__/`, `*.pyc`, `dist/` |
| `.gitattributes` | `export-ignore`: dev files not released |
| `TESTER.md` | tester guide (tester archive only) |

### angon/
- `cli.py`, `__main__.py`: `python3 -m angon`; `__init__.py` stays empty.
- `config/`: config load and migration, `discover`, `wizard`, `init_step`, `export-setup`.
- `render/`: `render`, `apply-config`, `bootstrap`; overlay of `angon_local/`, settings, git hooks.
- `tasks/`: the task API (store, graph, close gate, reports, stats, roadmap) behind `tasks.py`.
- `contracts/`: the contract registry and its checks (ADR 0013).
- `guards/`: PreToolUse guards (`git`, `env`, `tmp`, `tooling`, `worktree`), `shell`.
- `maps/`: the code index; `db/`: schema maps and the DB MCP launcher; `env/`: `envrun`.
- Flat modules: validators (`components`, `packages`, `options`), `manifest`, `overlay`, hook logic and its state.

A hook imports only its own module, never `angon.render` or `angon.config`.

## Add a component
1. `components/<name>/component.json`: `description` and `requires` (required), `skills` (skill -> "use it
   when"), `renamed`, `templates` (`<src>` -> `{dest, kind: managed|seed}`), `state`
   (patterns under `.claude/angon/state/` that its code writes). Unknown keys fail (ADR 0011, 0022).
2. Content by convention: `claude.md`, `skills/`, `agents/`, `rules/`, `settings.json`, `bin/` and `hooks/`
   (entry scripts: path bootstrap plus one call into `angon/`), `templates/` (every file declared). Details:
   README, "Components".
3. Text needed only when another component is on: a `{{#other}}…{{/other}}` section.
4. Add it to exactly one package in `packages.json`; its `requires` must come earlier in the declaration order.
5. Tests: logic in `tests/test_<area>.py`; update `tests/test_packages.py`; re-record the golden (below). The
   README components table gets a row.

## Add a stack
Add `stacks/<name>.md` with frontmatter `description` and `tech_tokens` (matched against the tech
`discover` detects), then `## Rules` (short, into the repo rule) and `## Knowledge` (into the specialist).

## Test
- Suite: `uv run --no-project --python 3.13 --with pytest pytest -q tests`. The live-Postgres test of `dbmap`
  runs only with `ANGON_TEST_PG_URI` set to a throwaway database (it drops the `public` schema).
- Matrix, the release gate (ADR 0002): `python3 scripts/test_matrix.py` (3.12, 3.13, 3.14).
- Golden: `python3 scripts/golden.py record [shop|playground|tasks]` re-records render snapshots or the
  `tasks.py` golden.
- Fixture: `python3 scripts/make_fixture.py <target> [--render | --bare]`.
- Evals (real model usage): `python3 scripts/run_evals.py <scenario> --out DIR`; see
  [evals/README.md](../evals/README.md).

## Release
`python3 scripts/build_release.py [--ref v<version>]` writes `dist/angon_tooling-<version>.tar.gz` (`git archive`
minus `export-ignore` paths) and `-tester.tar.gz` (plus `TESTER.md`; `recommended` adds `feedback`), with `.sha256`
files. `scripts/make_beta_repo.py <dir>`: beta repo issue form and README.
