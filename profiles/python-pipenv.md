---
description: Python project managed with Pipenv (Pipfile + Pipfile.lock)
stack_tokens: pipenv
---
## Rules
- Dependencies: `pipenv install <pkg>` / `pipenv install --dev <pkg>` / `pipenv uninstall <pkg>`. Never edit `Pipfile.lock` by hand.
- Run tools through the env: `pipenv run pytest`.
- Commit `Pipfile` and `Pipfile.lock` together.
- Use the repo's existing lint/format setup.

## Knowledge
- `pipenv sync --dev` installs exactly what the lock says (use it in CI). `pipenv install --deploy` fails if the lock is out of date.
- The Python version comes from `[requires] python_version` in the Pipfile.
- `pipenv requirements > requirements.txt` exports the lock when a tool needs a requirements file.
