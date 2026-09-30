---
description: Python project managed with uv (PEP 621 pyproject + uv.lock), ruff, pytest
stack_tokens: uv
---
## Rules
- Dependencies: `uv add <pkg>` / `uv add --dev <pkg>` / `uv remove <pkg>`. Never edit `uv.lock` by hand, and never use bare `pip install`.
- Run everything through the project env: `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`.
- After changing dependencies, commit both `pyproject.toml` and `uv.lock`.
- Before any commit: `uv run ruff check . && uv run ruff format --check . && uv run pytest`.

## Knowledge
- `uv sync` creates/updates `.venv` from the lockfile (`uv sync --frozen` in CI and Docker, which fails if the lock is stale). `uv lock --upgrade-package <pkg>` bumps one package.
- The Python version is pinned by `.python-version` (`uv python pin 3.13`) and `requires-python` in pyproject. uv downloads the interpreter if needed.
- Dev dependencies live in `[dependency-groups] dev = [...]` (PEP 735). `uv sync` includes the dev group by default; use `--no-dev` for production images.
- Ruff config goes in `[tool.ruff]` in pyproject. A typical baseline: `line-length = 100`, `[tool.ruff.lint] select = ["E", "F", "I", "UP", "B"]`. Ruff replaces black, isort and flake8 — don't add them.
- Pytest config goes in `[tool.pytest.ini_options]` (`testpaths = ["tests"]`).
- Dockerfile pattern: copy `uv` from `ghcr.io/astral-sh/uv`, copy `pyproject.toml` + `uv.lock` first, run `uv sync --frozen --no-dev --no-install-project` (layer cache), then copy the source and `uv sync --frozen --no-dev`.
- CI: `astral-sh/setup-uv` action, then `uv sync --frozen` and the same commands as locally.
