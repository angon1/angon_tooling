# Fixtures

`shop/` is a tiny multi-repo project that mirrors the pattern of real projects with a contract between repos:

- `api/` — route table in `app.py`, `export_openapi.py` generates the committed `openapi.json`
- `web/` — a byte-identical copy of that contract (`openapi/api.openapi.json`) and types generated from the copy
  (`gen_types.py` -> `src/api/schema.d.ts`); `scripts/sync_contract.py` copies the contract (`--check` finds drift)
- `worker/` — trivial, no contract
- `angon.config.json` — the config rendered for the fixture (git level `commit`)

Build it into an empty dir: `python3 scripts/make_fixture.py <target> [--render | --bare] [--overlay NAME]`. Each repo gets one commit
(fixed author and date, so shas are stable), `angon_tooling` is symlinked, `install.sh` runs. `--render` also
renders the shipped config (no `/angon-init` interview); that is the state eval scenarios start from.
`--bare` creates the three repos only (same shas, no `angon_tooling`, no `.claude/`): the baseline arm of the evals
(`scripts/run_evals.py`, `evals/README.md`).
The fixture's own tests use plain `unittest` (`python3 -m unittest discover -s tests -t .` in a repo).

Realism that is lost on purpose: everything is stdlib Python and works offline. There is no TypeScript toolchain
(no `tsc`, `openapi-typescript`, `vitest`); `schema.d.ts` comes from a small Python generator and is never
type-checked. Evals therefore check artifacts (contract bytes, the types file, git history), not a TS build.

## Overlays (named variants)

`shop/overlays/<name>/` is a tree laid out like the project dir. `--overlay <name>` copies it over the project dir
after `install.sh` (with `--bare`: after the repos) and before render. Render seeds only missing files, so the
overlay's files stay as they are; an overlay may also carry its own `.claude/angon.config.json`, which replaces the
shipped config. Each overlay dir is also an eval arm `angon-<name>` (`evals/README.md`).

`mapped` (the maps a mature instance holds: `docs/project-map.md`, `docs/api-contracts.md`, `docs/change-recipes.md`,
`docs/repos/{api,web,worker}.md`) is generated once with the real map skills and committed; tests keep it from going
stale (`check_maps.py` clean, each repo map's `Mapped at commit` equals that repo's fixture HEAD, the session-status
hook of a fixture built with it reports no stale map, `api-contracts.md` holds no contract shape).

### Generating the `mapped` maps
Model usage (about 1-2 USD): run it by hand, never from the test suite.
1. Workspace outside any dir with `CLAUDE.md` or `.claude/` (as for evals), trusted once:
   ```
   mkdir -p ~/angon_evals_ws/mapgen && cd ~/angon_evals_ws/mapgen && claude   # accept the dialog, /exit
   ```
2. Build the rendered fixture there (it must be empty: delete the previous build first):
   ```
   python3 scripts/make_fixture.py ~/angon_evals_ws/mapgen --render
   ```
3. Run both map skills headless there, each with a budget cap (from inside a Claude Code session also unset every
   other `CLAUDE_*` var of that session, as `run_evals.child_env` does):
   ```
   cd ~/angon_evals_ws/mapgen
   common='--setting-sources project,local --strict-mcp-config --permission-mode acceptEdits --no-session-persistence'
   tools='Bash(python3 *) Bash(git *) Bash(ls *) Bash(find *) Bash(grep *) Bash(wc *)'
   env -u CLAUDECODE CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 claude -p "/angon-update-repo-map all" $common \
       --max-budget-usd 2 --allowedTools $tools
   env -u CLAUDECODE CLAUDE_CODE_DISABLE_AUTO_MEMORY=1 claude -p "/angon-update-project-map" $common \
       --max-budget-usd 1 --allowedTools $tools
   ```
   (`--allowedTools` is variadic: keep it last.) Interactive runs of the two skills work the same.
4. Check that the repos were not changed (one commit each, clean), then copy the maps only (no status page, no
   `docs/db/`, no tasks):
   ```
   mkdir -p fixtures/shop/overlays/mapped/docs/repos
   cp ~/angon_evals_ws/mapgen/docs/{project-map,api-contracts,change-recipes}.md fixtures/shop/overlays/mapped/docs/
   cp ~/angon_evals_ws/mapgen/docs/repos/{api,web,worker}.md fixtures/shop/overlays/mapped/docs/repos/
   ```
5. Review the six files by eye, fix any `check_maps.py` finding by hand, run the test suite.

`indexed` (map variant (c): no LLM maps) holds `docs/index/code-index.json` (`code_index.py build` over the
fixture), `docs/index/narrative.md` (the Product, Request flow and Local run sections of `mapped`'s project map)
and `CLAUDE.local.md` (use `code_index.py query|explain` before Glob/Grep; ignore "never mapped"). No model usage;
one command regenerates both generated files (`CLAUDE.local.md` is hand-written):
```
python3 scripts/make_indexed_overlay.py [--work DIR]    # DIR: empty or absent, default a temporary dir
```
`tests/test_fixture_index.py` keeps it strict: the committed index must equal a fresh build.

`graphify` (map variant (d)) holds `docs/graph/merged.json` (graphify AST-only graph of the three repos: each repo
extracted with `--code-only` and `GRAPHIFY_BACKEND=none` into a dir outside the repos, then `merge-graphs`; node ids
carry the repo, `source_file` is repo-relative, no absolute paths) and `CLAUDE.local.md` (the graphify rules block,
rewritten to `--graph docs/graph/merged.json`, without `graphify update`). graphify is not a dependency: install
graphifyy 0.9.112 in its own venv, outside the repos. No model usage; one command regenerates the graph
(deterministic, same code = same bytes; `CLAUDE.local.md` is hand-written):
```
python3 scripts/make_graphify_overlay.py <path to graphify> [--work DIR]
```
`tests/test_fixture_graph.py` checks the layout and the rules; its fresh-build test runs only when
`ANGON_EVAL_GRAPHIFY` names the graphify executable (skipped otherwise). `graphify query` writes
`docs/graph/cache/last_query_stamp` next to the graph (project dir, not a repo).

### After a change to a fixture repo
Any change under `shop/api|web|worker/` changes that repo's commit sha, and the `Mapped at commit` test fails on
purpose. A structural change (modules, routes, models, env vars, commands): regenerate that repo's map (steps 1-5,
`/angon-update-repo-map <alias>`; also `/angon-update-project-map` when the flow or the contract changed). Any other
change: check that the map still holds, and set its `Mapped at commit` to the new short sha (the test prints it).
Every change: rerun `python3 scripts/make_indexed_overlay.py` (also after a change to `mapped`'s project map).
Also rerun `python3 scripts/make_graphify_overlay.py <graphify>` (with `ANGON_EVAL_GRAPHIFY` set, the test checks it).
