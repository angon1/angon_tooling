# shop — Project Map (routing index)

> Token-dense routing doc. Paths are relative to project_dir. Maintained by `/angon-update-project-map`.
> Updated: 2026-11-18.

## Product
Fixture project: api with a committed openapi.json, web with a copy of it and generated types, a trivial worker.

## Repos / services
| repo | path | stack | port | state | run |
|---|---|---|---|---|---|
| api | `api/` | python (stdlib) | none (no server; `app.py` `handle` is a pure function) | in-memory `ITEMS` | none; `python3 export_openapi.py` regenerates the contract |
| web | `web/` | python scripts + uncompiled TS | none | stateless | `python3 scripts/sync_contract.py`, `python3 gen_types.py` |
| worker | `worker/` | python (stdlib) | none | stateless | none (library `worker.total`) |

Test command in every repo: `python3 -m unittest discover -s tests -t .` (from the repo root). No lint configured.

## Request flow
```
contract pipeline (build time, contract `items`):
  api/app.py ROUTES+SCHEMAS
    └─ export_openapi.py ─▶ api/openapi.json (committed)
          └─ web/scripts/sync_contract.py ─▶ web/openapi/api.openapi.json
                └─ web/gen_types.py ─▶ web/src/api/schema.d.ts

runtime (declared, nothing listens):
  web/src/client.ts listItems  ── GET  {base}/items ──▶ api app.py handle
  web/src/client.ts createItem ── POST {base}/items ──▶ api app.py handle ─▶ ITEMS (memory)

worker/worker.py total(items) ── no calls; reads Item.price by convention only
```

## Local run
Nothing to run: no servers, no DB, no env vars. Repos must be siblings in project_dir (web sync reads
`../api/openapi.json`).

## Details
- Per-repo maps: `docs/repos/<alias>.md`
- Contract shapes: `.claude/angon/bin/contracts.py list` / `show <id>`; rules across services: `docs/api-contracts.md`
- Cross-repo step lists: `docs/change-recipes.md`
