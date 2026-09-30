---
description: Python project managed with Poetry (pyproject + poetry.lock)
stack_tokens: poetry
---
## Rules
- Dependencies: `poetry add <pkg>` / `poetry add --group dev <pkg>` / `poetry remove <pkg>`. Never edit `poetry.lock` by hand; never `pip install` into the project env.
- Run tools through the env: `poetry run pytest`, `poetry run <linter>`.
- Commit `pyproject.toml` and `poetry.lock` together.
- Use whatever linter/formatter the repo already configures. Don't introduce a different one unasked.

## Knowledge
- Poetry 2 supports the standard `[project]` table; older repos use `[tool.poetry.dependencies]`. Follow the style the repo already uses.
- `poetry install --sync` makes the env match the lock exactly. `poetry lock` refreshes the lock (Poetry 2 no longer updates dependencies unless asked; `poetry update <pkg>` bumps).
- Dependency groups: `[tool.poetry.group.dev.dependencies]`. For production installs use `poetry install --only main`.
- Check the Poetry version with `poetry --version`; commands differ slightly between 1.x and 2.x (e.g. `poetry shell` became a plugin in 2.x).
