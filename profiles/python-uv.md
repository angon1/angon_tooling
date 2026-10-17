---
description: Python project managed with uv (PEP 621 pyproject + uv.lock), ruff, pytest
stack_tokens: uv
---
## Rules
- Dependencies: `uv add <pkg>` / `uv add --dev <pkg>` / `uv remove <pkg>`. Never edit `uv.lock` by hand, and never use bare `pip install`.
- Run everything through the project env: `uv run pytest`, `uv run ruff check .`, `uv run ruff format .`.
- After changing dependencies, commit both `pyproject.toml` and `uv.lock`.
- Before any commit: `uv run ruff check . && uv run ruff format --check . && uv run pytest`.
- Tests: pytest + pytest-mock (`uv add --dev pytest pytest-mock`). Mock through the `mocker` fixture, not
  `unittest.mock.patch` decorators. Tests live in `tests/`, mirroring the package layout (`tests/test_<module>.py`).

## Knowledge
- `uv sync` creates/updates `.venv` from the lockfile. In CI and Docker use `uv sync --locked`: it **fails if `uv.lock` is stale** relative to pyproject. (`--frozen` installs from the lock *without* checking it, so use it only where the lock was just verified.) `uv lock --upgrade-package <pkg>` bumps one package.
- The Python version is pinned by `.python-version` (`uv python pin 3.13`) and `requires-python` in pyproject. uv downloads the interpreter if needed.
- Dev dependencies live in `[dependency-groups] dev = [...]` (PEP 735). `uv sync` includes the dev group by default; use `--no-dev` for production images.
- Ruff config goes in `[tool.ruff]` in pyproject. A typical baseline: `line-length = 100`, `[tool.ruff.lint] select = ["E", "F", "I", "UP", "B"]`. Ruff replaces black, isort and flake8 — don't add them.
- Pytest config goes in `[tool.pytest.ini_options]` (`testpaths = ["tests"]`).
- Dockerfile pattern: copy `uv` from `ghcr.io/astral-sh/uv`, copy `pyproject.toml` + `uv.lock` first, run `uv sync --locked --no-dev --no-install-project` (layer cache), then copy the source and `uv sync --locked --no-dev`.
- CI: `astral-sh/setup-uv` action, then `uv sync --locked` and the same commands as locally.
