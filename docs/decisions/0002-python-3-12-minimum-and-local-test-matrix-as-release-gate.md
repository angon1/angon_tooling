# 0002 — Python 3.12 minimum and the local test matrix as the release gate

- **Status:** accepted
- **Date:** 2026-11-15
- **Decided by:** project owner, 2026-11-15, task #0020

## Context
angon_tooling is stdlib-only Python. v0.1.0 declared Python >= 3.9, and CI ran the tests on 3.9 and 3.13.

- Python 3.9 is end of life: it gets no security fixes, and keeping it supported holds back the language
  features the scripts and hooks may use.
- The GitHub Actions jobs do not start on the current plan (billing message on the pull requests), so CI
  cannot decide whether a commit is releasable.
- Releases are semver tags on `main` with a GitHub release after each milestone. A release needs a record of
  which commit was tested on which Python, with what result.

## Options
1. **Keep 3.9 and rely on CI.** No change to the supported platforms. CI does not run, so nothing gates a
   release, and an end-of-life Python stays in the matrix.
2. **Raise the minimum to 3.12 and gate releases on a local matrix.** One command
   (`scripts/test_matrix.py`) runs the test suite with uv on every supported Python (3.12, 3.13) and writes a
   JSON result (version, commit, counts per Python) that is attached to the GitHub release. Users on 3.9–3.11
   must upgrade.
3. **Raise the minimum, keep CI as the gate and pay for runners.** A real gate on every push, at a running cost
   for a project with one maintainer.

## Decision
Option 2. The minimum is Python 3.12; the supported versions are 3.12 and 3.13. A release is made only from a
commit whose `scripts/test_matrix.py` result is `ok: true` on a clean tree, and that result file is attached to
the release. CI keeps the same matrix and the same command as an extra signal, not as the gate.

## Consequences
- Easier: one command answers "is this commit releasable"; the release carries its own test evidence; the code
  may use 3.10–3.12 features.
- Harder: the release gate depends on the maintainer running the matrix locally (uv downloads a missing Python
  on first use); a supported Python added later must be added to `PYTHONS` in the script and to the CI matrix.
- `install.sh` and the generated setup script refuse Python < 3.12.
- Revisit when: CI runs again on the hosting plan (it can become the gate), or a new Python release becomes
  the oldest one in security support.
