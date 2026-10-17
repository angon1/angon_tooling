---
description: SQLAlchemy 2.x ORM + Alembic migrations on PostgreSQL
stack_tokens: sqlalchemy, alembic, postgres
---
## Rules
- Use the SQLAlchemy 2.0 style only:
  - `DeclarativeBase`, `Mapped[...]` and `mapped_column(...)`;
  - `select(...)` with `session.execute` / `session.scalars`.
  - No legacy `session.query`.
- Every schema change is an Alembic migration. Generate it with `alembic revision --autogenerate -m "<what>"`, **review the generated file**, and apply it with `alembic upgrade head`. Never edit a migration that is already on the base branch; add a new one.
- The DB URL comes from env (e.g. `DATABASE_URL=postgresql+psycopg://...`), never hard-coded.
- Tests touching the DB run against a real Postgres (docker/service container), not SQLite. Postgres-specific types and behavior differ.

## Knowledge
- Driver: `psycopg` (v3) with the URL scheme `postgresql+psycopg://`. For async, use `create_async_engine` + `AsyncSession` with the same psycopg driver (or asyncpg: `postgresql+asyncpg://`).
- Session per request via a FastAPI dependency (`yield session`). Commit in the service layer, not in repositories.
- `alembic/env.py` must import the models' `Base.metadata` as `target_metadata`, or autogenerate sees nothing. It reads the URL from the same settings as the app.
- Autogenerate misses some changes (renames look like drop + add; server defaults, enum changes). Always read the diff.
- Upserts: `sqlalchemy.dialects.postgresql.insert(...).on_conflict_do_update(index_elements=[...], set_={...})`.
- Useful Postgres types: `JSONB`, `ARRAY(String)` (e.g. skills/tags), `TIMESTAMP(timezone=True)`. Add GIN indexes for array/JSONB filtering.
- Test pattern: create the schema once per session (run migrations), wrap each test in a transaction and roll back.
