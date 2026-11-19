# shop — Change recipes (cross-repo)

> Read before one of the changes below. Maintained by `/angon-update-project-map`; each `/angon-update-repo-map`
> re-verifies its repo's steps. Updated: 2026-11-18.

Each step: repo + file + symbol, in the order the repos must change. A contract change starts at the
provider's source (a contract task when it is registered: contract `items`).

## New field on Item end to end
**Order:** api (commit regenerated `openapi.json`) → web → worker (only if it reads the field)
**api**
1. `app.py` `SCHEMAS` (`Item`, and `NewItem` if writable): add the property (and to `required` if mandatory).
2. `app.py` `ITEMS`: add the field to the seed items; `handle` needs no change for pass-through fields.
3. `python3 export_openapi.py`, commit `openapi.json`. Tests `tests/test_api.py`. Check: `python3 -m unittest discover -s tests -t .`.
**web** (after api's `openapi.json` is committed)
1. `python3 scripts/sync_contract.py` → `openapi/api.openapi.json`.
2. `python3 gen_types.py` → `src/api/schema.d.ts` (type must be one `gen_types.ts_type` supports).
3. `src/client.ts`: use the field if needed. Check: `python3 -m unittest discover -s tests -t .`.
**worker** (if the field is used in totals)
1. `worker.py` `total`; tests `tests/test_worker.py`.

## New endpoint
**Order:** api (commit regenerated `openapi.json`) → web
**api**
1. `app.py` `ROUTES`: add (method, path, operationId, summary, request schema, response schema); `SCHEMAS` for new schemas.
2. `app.py` `handle`: add the dispatch branch (not generated from `ROUTES`).
3. `python3 export_openapi.py`, commit `openapi.json`. Tests `tests/test_api.py`.
**web** (after api's `openapi.json` is committed)
1. `python3 scripts/sync_contract.py`, then `python3 gen_types.py`.
2. `src/client.ts`: add the fetch wrapper typed from `src/api/schema.d.ts`. Tests `tests/test_web.py`.

## Rename or remove a field / operation (breaking)
**Order:** api (commit regenerated `openapi.json`) → web → worker
**api**
1. `app.py` `SCHEMAS` / `ROUTES` and `handle`; `python3 export_openapi.py`; classify with `contracts.py diff items`.
**web** (after api's commit)
1. `scripts/sync_contract.py`, `gen_types.py`; fix `src/client.ts` `listItems` / `createItem` (not type-checked: grep it).
**worker**
1. `worker.py` `total` if `price` changed (implicit shape, no check catches it).
