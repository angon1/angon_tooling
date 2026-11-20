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

`indexed` (map variant (c), ADR 0014) holds `docs/index/code-index.json` (`code_index.py build` over the fixture),
`docs/index/narrative.md` (the Product, Request flow and Local run sections of a project map, committed by hand) and
`CLAUDE.local.md` (use `code_index.py query|explain` before Glob/Grep). No model usage; one command regenerates the
index (`narrative.md` and `CLAUDE.local.md` are hand-written):
```
python3 scripts/make_indexed_overlay.py [--work DIR]    # DIR: empty or absent, default a temporary dir
```
`tests/test_fixture_index.py` keeps it strict: the committed index must equal a fresh build. The overlays `mapped`
(LLM maps) and `graphify` were retired with their eval arms (task #0115).

### After a change to a fixture repo
Any change under `shop/api|web|worker/` changes that repo's commit sha: rerun
`python3 scripts/make_indexed_overlay.py` (the fresh-build test fails until then), and update `narrative.md` by hand
when the flow it describes changed.
