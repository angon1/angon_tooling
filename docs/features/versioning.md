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
`.claude/angon/manifest.json`. `tooling_commit` and `tooling_dirty` are null when angon_tooling has no `.git` (a
release archive), even inside another git repo.
Refs: task #0020, task #0179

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

#### Scenario: tester archive to the first export
- **GIVEN** the tester archive unpacked next to the bare shop fixture
- **WHEN** the user runs `install.sh --preset recommended`, `apply-config`, `render`, `tasks.py new` and
  `feedback export`
- **THEN** the export has every `FORM_HEADINGS` section (the test logs the elapsed seconds), and a second install
  with the same preset writes a byte-identical `.claude/angon.config.json` (task #0181)

### Requirement: Install and update from the archive
An instance rendered from an unpacked release archive (no `.git` in `angon_tooling/`) SHALL work like one from a
checkout. The session status and `doctor` report it stale as `angon_tooling <rendered version> → <VERSION>` when
`VERSION` differs from the manifest's `tooling_version`; a checkout stays commit-based (`angon_tooling moved <old> →
<new> (<n> commit(s))`). `export-setup` from an archive writes a script that downloads the same release, the dev
archive `angon_tooling-<VERSION>.tar.gz`: `gh release download -R <owner>/angon_tooling v<VERSION>` first, else
`curl` of the public asset URL, with no warning about the tooling remote. Update = move `angon_tooling/` aside,
unpack the new archive, render, remove the old dir; nothing project-owned lives in `angon_tooling/`.
Refs: task #0179 · `tests/test_build_release.py`, `tests/test_doctor.py`

#### Scenario: a new version unpacked
- **GIVEN** a project rendered from the unpacked dev archive at `0.11.0`
- **WHEN** `angon_tooling/VERSION` becomes `0.11.1`
- **THEN** the session status and `doctor` say `angon_tooling 0.11.0 → 0.11.1`, and the next render clears it

#### Scenario: setup script from an archive
- **GIVEN** a project rendered from the unpacked dev archive
- **WHEN** the user runs `angon.py export-setup` and a teammate runs the script
- **THEN** it downloads `angon_tooling-<VERSION>.tar.gz` with `gh release download`, or with `curl` of the asset URL
  when gh fails, unpacks it as `angon_tooling/` and runs `install.sh`
