# Fixtures

`shop/` is a tiny multi-repo project that mirrors the pattern of real projects with a contract between repos:

- `api/` — route table in `app.py`, `export_openapi.py` generates the committed `openapi.json`
- `web/` — a byte-identical copy of that contract (`openapi/api.openapi.json`) and types generated from the copy
  (`gen_types.py` -> `src/api/schema.d.ts`); `scripts/sync_contract.py` copies the contract (`--check` finds drift)
- `worker/` — trivial, no contract
- `angon.config.json` — the config rendered for the fixture (git level `commit`)

Build it into an empty dir: `python3 scripts/make_fixture.py <target> [--render | --bare]`. Each repo gets one commit
(fixed author and date, so shas are stable), `angon_tooling` is symlinked, `install.sh` runs. `--render` also
renders the shipped config (no `/angon-init` interview); that is the state eval scenarios start from.
`--bare` creates the three repos only (same shas, no `angon_tooling`, no `.claude/`): the baseline arm of the evals
(`scripts/run_evals.py`, `evals/README.md`).
The fixture's own tests use plain `unittest` (`python3 -m unittest discover -s tests -t .` in a repo).

Realism that is lost on purpose: everything is stdlib Python and works offline. There is no TypeScript toolchain
(no `tsc`, `openapi-typescript`, `vitest`); `schema.d.ts` comes from a small Python generator and is never
type-checked. Evals therefore check artifacts (contract bytes, the types file, git history), not a TS build.
