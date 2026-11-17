# worker — Repo Map

> Path: `worker/` · Stack: python · Maintained by `/angon-update-repo-map worker`.
> Updated: 2026-11-18. Mapped at commit: dd9bc34 (main)

## Purpose
Trivial item-total worker: a single pure function that sums item prices. No contract with the api, no I/O, no service.

## Entry points
- None executable: no `__main__`, no server, no listen port. `worker.py` is imported as a module (`import worker`).

## Layout
- `worker.py` — the whole implementation (top-level module).
- `tests/` — unittest package (`__init__.py`, `test_worker.py`); run from the repo root so `import worker` resolves.
- `README.md`, `.gitignore`. No pyproject, Makefile, CI, `.env.example` or dependencies.

## Key modules / components
| file | symbol | what |
|---|---|---|
| `worker.py` | `total(items)` | Sums `i["price"]` over `items`, rounded to 2 decimals. |

## Data models
None. `total` expects an iterable of dicts with a numeric `"price"` key (the shape is implicit, not declared or shared with the api).

## Interfaces
- HTTP routes exposed: none.
- Outbound calls: none (no api/web/DB access).
- Events: none.
- Proxy/gateway config: none.

## Failure paths
- `worker.total`: no handling. A missing `"price"` key raises `KeyError`; a non-numeric price raises `TypeError`; an empty list returns `0` (int, rounded). Errors propagate to the caller.
- No outbound calls, jobs or external dependencies, so no retry or fallback.

## Invariant guards
| invariant | test |
|---|---|
| Prices sum with 2-decimal rounding (0.5 + 0.7 == 1.2) | `tests/test_worker.py` `WorkerTest.test_total` |

Not guarded: missing/invalid price, empty list.

## Config (env var NAMES only)
None.

## Commands
- install: none (stdlib only)
- run: none (library module)
- test: `python3 -m unittest discover -s tests -t .`
- lint: none configured

## Gotchas
- Not wired to the api: it does not read `openapi.json` or call any endpoint; the item shape (`price`) is only a convention.
- Tests must run from `worker/` root (`-t .`) so the top-level `worker` module is importable.
