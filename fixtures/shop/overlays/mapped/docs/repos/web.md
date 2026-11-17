# web — Repo Map

> Path: `web/` · Stack: python · Maintained by `/angon-update-repo-map web`.
> Updated: 2026-11-18. Mapped at commit: 96b1314 (main)

## Purpose
Client side of the shop: a copy of the api contract (`openapi/api.openapi.json`), types generated from it (`src/api/schema.d.ts`), and a small fetch client using them.
No server, no UI, no listen port. The TypeScript is never compiled; the Python scripts and tests are the only executable parts.

## Entry points
- No long-running process and no port.
- `web/scripts/sync_contract.py` — script body at module level (argparse): copies the api contract.
- `web/gen_types.py` — `render()` / `__main__` block: regenerates the types.
- `web/src/client.ts` — `listItems`, `createItem`: the only consumers of the generated types.

## Layout
- `openapi/` — frozen copy of the api contract; never edit by hand.
- `src/api/` — generated output (`schema.d.ts`); never edit by hand.
- `src/` — hand-written client code (`client.ts`).
- `scripts/` — contract sync (`sync_contract.py`).
- `gen_types.py` — type generator at repo root (a stdlib stand-in for openapi-typescript); tests import it as a module.
- `tests/` — unittest suite (`test_web.py`).

## Key modules / components
| file | symbol | role |
|---|---|---|
| `scripts/sync_contract.py` | (module body) | copies `../api/openapi.json` to the local copy; `--check` exits 1 on drift, `--source <file>` overrides the source |
| `gen_types.py` | `render`, `ts_type`, `SPEC`, `TARGET` | builds `schema.d.ts` text from the copy; `--check` exits 1 when stale |
| `src/client.ts` | `listItems`, `createItem` | fetch wrappers typed with `Item`, `NewItem` |

## Data models
Owned by api; web only copies them.
- Copy: `openapi/api.openapi.json` (OpenAPI 3.1, "Shop API"), a byte-for-byte copy of `api/openapi.json`, written only by `scripts/sync_contract.py`.
- Generated: `src/api/schema.d.ts`, written only by `gen_types.py` from the copy.
- Its contents: `Item {id, name, price}`, `NewItem {name, price}`, `ItemList = Item[]`.
- It also has `Operations`: one signature per operationId (`list_items`, `create_item`, `get_item`).
- `gen_types.ts_type` handles only `$ref`, array, object and the primitives integer/number/string/boolean; any other schema type raises (KeyError).
- Pipeline: api `app.py` -> `api/openapi.json` -> `sync_contract.py` -> copy -> `gen_types.py` -> `schema.d.ts`.

## Interfaces
- Exposes: nothing (no HTTP routes, no events).
- Outbound, in `src/client.ts` (base URL is a function argument, not config):
  - `listItems` -> `GET {base}/items` (op `list_items`)
  - `createItem` -> `POST {base}/items`, JSON body `NewItem` (op `create_item`)
- `get_item` (`GET /items/{id}`) is in the contract but has no client function.
- No proxy/gateway config in this repo.

## Failure paths
- `src/client.ts` `listItems` / `createItem`: no status check, no try/catch, no retry; `res.json()` is returned as-is, so an error response is parsed and typed as `Item`/`Item[]`; network errors reject the promise.
- `scripts/sync_contract.py`: missing source file raises (uncaught `FileNotFoundError`); `--check` on drift or missing copy prints to stderr and exits 1.
- `gen_types.py`: `--check` on stale or missing target exits 1; unsupported schema type raises.

## Invariant guards
| invariant | test |
|---|---|
| contract copy parses and has `/items` | `tests/test_web.py` `WebTest.test_contract_copy_parses` |
| `schema.d.ts` equals what the generator renders from the copy | `tests/test_web.py` `WebTest.test_types_match_the_copy` |
| generated types name the schemas (`Item`) | `tests/test_web.py` `WebTest.test_types_name_the_schemas` |
| copy equals api's `openapi.json` | no test; `python3 scripts/sync_contract.py --check` (needs sibling `../api`) |

## Config (env var NAMES only)
None. No settings module, no `.env.example`. The api base URL is passed as the `base` parameter in `src/client.ts`.

## Commands
- test: `python3 -m unittest discover -s tests -t .`
- lint: none configured
- sync contract: `python3 scripts/sync_contract.py` (`--check`, `--source <file>`)
- codegen: `python3 gen_types.py` (`--check`)
- install / run / migrate: none (stdlib only; no package.json, Makefile or CI in the repo)

## Gotchas
- After an api change: sync the contract first, then regenerate types; never hand-edit the copy or `schema.d.ts`.
- `src/client.ts` is not compiled or type-checked anywhere; type drift there is not caught by tests.
- `createItem` sends no `Content-Type: application/json` header.
- Tests import `gen_types` from the repo root, so run them from `web/` with `-t .`.
- The contract default source path `../api/openapi.json` assumes the repos are siblings in project_dir.
