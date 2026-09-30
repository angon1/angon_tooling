---
description: FastAPI service (Pydantic v2, async, httpx TestClient)
stack_tokens: fastapi
---
## Rules
- Keep the layers apart:
  - routers (`APIRouter`, one per resource) only parse and validate input and call services;
  - business logic goes in services;
  - persistence goes in repositories/models.
- Request/response bodies are Pydantic v2 models (`model_config`, `model_validate`, `model_dump`), never raw dicts. Declare `response_model` on the route, or use a return annotation.
- Version public routes under a prefix (e.g. `/api/v1`). Changing an existing request/response shape means a cross-service contract change: stop and tell the coordinator.
- Every new endpoint gets a test via `TestClient` (sync) or `httpx.AsyncClient` with `ASGITransport` (async).
- Config comes from env vars through `pydantic-settings` (`BaseSettings`), never hard-coded.

## Knowledge
- Wire dependencies with `Depends` (DB session, settings, clients), so tests can use `app.dependency_overrides`.
- Use startup/shutdown via `lifespan` (the async context manager passed to `FastAPI(lifespan=...)`). `@app.on_event` is deprecated.
- In `async def` endpoints never call blocking I/O (sync DB drivers, `requests`); use async clients (`httpx.AsyncClient`), or declare the endpoint `def` so FastAPI runs it in a threadpool.
- `TestClient` needs `httpx` installed (dev dependency).
- Run locally: `fastapi dev app/main.py`, or `uvicorn app.main:app --reload`. Production: `uvicorn app.main:app --host 0.0.0.0 --port 8000` (or `fastapi run`).
- Health endpoint convention: `GET /health` → `{"status": "ok"}`, with no DB call (liveness).
- Raise `HTTPException(status_code=..., detail=...)` for expected errors. Don't catch-and-swallow.
