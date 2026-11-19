# shop — narrative

> Short overview for agents. Symbols, files and contract edges come from the code index:
> `python3 .claude/angon/bin/code_index.py query "<words>"` / `explain <symbol>` (`docs/index/code-index.json`).

## Product
Fixture project: api with a committed openapi.json, web with a copy of it and generated types, a trivial worker.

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
