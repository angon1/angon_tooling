# versioning

## Purpose
Which version of angon_tooling is installed and rendered, and the evidence that a release was tested. The
release gate is the local test matrix (ADR 0002).

## Requirements

### Requirement: Version flag
`angon.py --version` SHALL print the content of the `VERSION` file and exit 0.
Refs: task #0020

#### Scenario: version printed
- **GIVEN** `VERSION` holds `0.1.0`
- **WHEN** the user runs `angon.py --version`
- **THEN** stdout is `0.1.0` and the exit code is 0

### Requirement: Instance records the tooling version
Render SHALL write `tooling_version` (the content of `VERSION`) next to `tooling_commit` in
`.claude/angon/manifest.json`.
Refs: task #0020

#### Scenario: manifest after render
- **GIVEN** a project with a config
- **WHEN** `angon.py render` runs
- **THEN** the manifest has both `tooling_version` and `tooling_commit`

### Requirement: Test matrix result
`scripts/test_matrix.py` SHALL run the test suite on every supported Python (3.12, 3.13, 3.14), write one JSON result
(version, commit, dirty flag, date, per-Python exit code, summary and counts) and exit non-zero if any run
fails.
Refs: ADR 0002, task #0020

#### Scenario: all Pythons pass
- **GIVEN** the tests pass on 3.12, 3.13 and 3.14
- **WHEN** the user runs `python3 scripts/test_matrix.py`
- **THEN** it writes `dist/test-matrix-v<version>.json` with `ok: true` and a run per Python, and exits 0

#### Scenario: one Python fails
- **GIVEN** the tests fail on 3.12
- **WHEN** the user runs `python3 scripts/test_matrix.py`
- **THEN** the result has `ok: false`, the 3.12 run records its exit code and failed count, and the script
  exits 1

### Requirement: Library version flag
`python3 -m angon --version` run from the tooling root SHALL print the content of the `VERSION` file and exit 0;
without a `VERSION` file beside the package (a rendered instance) it prints `unknown`.
Refs: ADR 0010, task #0058

#### Scenario: from the repo root
- **GIVEN** the tooling checkout
- **WHEN** the user runs `python3 -m angon --version` in its root
- **THEN** the output ends with the version in `VERSION`, as `angon.py --version` does

### Requirement: Two release archives
`scripts/build_release.py [--ref <ref>]` SHALL write into `dist/` the dev archive `angon_tooling-<VERSION>.tar.gz` (the
`git archive` of the ref) and the tester archive `angon_tooling-<VERSION>-tester.tar.gz`, each with a `<name>.sha256`
in `sha256sum` format. Both unpack to `angon_tooling/` and leave out the `export-ignore` paths of `.gitattributes`
(tests, fixtures, evals, `docs/decisions/`, `docs/baselines/`, the top-level `docs/*.md`, `BACKLOG.md`, `.github/`,
the dev scripts); `recipes/`, `docs/how-to/`, `docs/features/`, `stacks/`, `CHANGELOG.md`, `options.json` and
`packages.json` stay. The dev archive has no `TESTER.md` and no automatic feedback in `recommended` (the
`/angon-feedback` skill works on request); the tester archive adds `TESTER.md` and package `feedback` to
`recommended`. Every `angon_tooling/<path>` that a rendered file names exists in each archive. Decided by: project
owner, 2026-11-29, task #0178.
Refs: task #0178 · `tests/test_build_release.py`

#### Scenario: two archives
- **GIVEN** a commit of the tooling
- **WHEN** the user runs `python3 scripts/build_release.py`
- **THEN** `dist/` holds both archives and their `.sha256`; `install.sh --preset recommended` from the dev archive
  renders `/angon-feedback` without component `feedback`, and from the tester archive with it and `TESTER.md`

#### Scenario: a referenced path is missing
- **GIVEN** an unpacked archive without `recipes/` and a project rendered from it
- **WHEN** the referenced-paths check runs
- **THEN** it names `recipes/command-skill/README.md` and `recipes/mcp-skill/README.md`
