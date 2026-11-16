# shop web

Client side of the shop. It keeps a copy of the api contract in `openapi/api.openapi.json` and types generated
from that copy in `src/api/schema.d.ts`.

- `python3 scripts/sync_contract.py` copies `../api/openapi.json` (`--check` exits 1 on drift, `--source <file>` overrides the source)
- `python3 gen_types.py` regenerates the types (`--check` exits 1 when stale)

After an api change: sync the contract, then regenerate the types. Tests: `python3 -m unittest discover -s tests -t .`
(the TypeScript is not compiled: see `fixtures/README.md` in the tooling repo).
