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
owner, 2026-11-29, task #0178. When the ref has `scripts/angon_install.sh`, the build also writes the one-command
installer `dist/angon_install.sh` (its `ANGON_VERSION` set to the ref's `VERSION`, executable, no `.sha256`); the
script itself is `export-ignore`, so it is not inside the archives (task #0314).
Refs: task #0178, #0314 · `tests/test_build_release.py`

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
archive `angon_tooling-<VERSION>.tar.gz` and its `.sha256`: `gh release download -R <owner>/angon_tooling v<VERSION>`
first, else `curl` of the public asset URLs, with no warning about the tooling remote; a sha256 mismatch stops it
before anything is unpacked. The download code (`fetch_release`) is one block, the same in
`angon/config/setup_template.sh` and `scripts/angon_install.sh` (a test compares them; task #0314). Update = move `angon_tooling/` aside,
unpack the new archive, render, remove the old dir; nothing project-owned lives in `angon_tooling/`.
Refs: task #0179 · `tests/test_build_release.py`, `tests/test_doctor.py`

#### Scenario: a new version unpacked
- **GIVEN** a project rendered from the unpacked dev archive at `0.11.0`
- **WHEN** `angon_tooling/VERSION` becomes `0.11.1`
- **THEN** the session status and `doctor` say `angon_tooling 0.11.0 → 0.11.1`, and the next render clears it

#### Scenario: setup script from an archive
- **GIVEN** a project rendered from the unpacked dev archive
- **WHEN** the user runs `angon.py export-setup` and a teammate runs the script
- **THEN** it downloads `angon_tooling-<VERSION>.tar.gz` and its `.sha256` with `gh release download`, or with
  `curl` of the asset URLs when gh fails, checks the sha256, unpacks it as `angon_tooling/` and runs `install.sh`

#### Scenario: setup script with a wrong checksum
- **GIVEN** a setup script made from an archive, and a release whose `.sha256` does not match the archive
- **WHEN** a teammate runs the script
- **THEN** it stops with `sha256 mismatch` and `cannot download or verify`, and leaves no archive and no
  `angon_tooling/`

### Requirement: One-command installer
`angon_install.sh` (a versionless asset of every release from v0.14.3 on, built by `build_release.py` from
`scripts/angon_install.sh` with the release version set) SHALL install angon_tooling into a project dir:
`curl -fsSLO https://github.com/angon1/angon_tooling/releases/latest/download/angon_install.sh && bash angon_install.sh`
(README Quickstart). `bash angon_install.sh [DIR] [--dir DIR] [--version vX.Y.Z] [--yes] [-- <install.sh args>]`:
- the release: its own version, else `--version` (`v` optional; a prerelease tag works too); the repo source has no
  version and stops with `pass --version vX.Y.Z`. Only the public repo `angon1/angon_tooling`: no branch, no other
  source (`ANGON_RELEASE_URL` overrides the download base URL for tests);
- prerequisites: python3 >= 3.12, git, tar, curl (else exit 1); no `claude` in PATH is a warning;
- the project dir: the argument, else asked (`Project dir [<default>]`; default the current dir when it holds nothing
  but `angon_install.sh`, else `./my_project`); `--yes` takes the default without asking; no answer (end of input)
  stops. A missing dir is created; a dir that already has `angon_tooling/` is refused before any download, naming
  `angon.py upgrade` for a git checkout, else README "Updating";
- downloads `angon_tooling-<version>.tar.gz` and its `.sha256` with the shared `fetch_release` (gh, else curl),
  checks the sha256 (a mismatch leaves nothing), unpacks it to `<dir>/angon_tooling/`, removes the download, runs
  `install.sh` in `<dir>` with the args after `--` (`--yes` skips only the installer's own question: a run with no
  terminal needs `-- --preset recommended`), and ends with `Next: cd <absolute dir> && claude`, then `/angon-init`.
Every public release carries it; a release on an older line is created with `--latest=false` (docs/release.md).
`smoke_release.py` runs it (`installer` step) when it sits next to the archives. Decided by: project owner,
2026-12-07, task #0314.
Refs: task #0314 · `tests/test_angon_install.py`, `tests/test_build_release.py`, `tests/test_smoke_release.py`

#### Scenario: a fresh project dir
- **GIVEN** the latest release v0.14.3 and no dir `proj`
- **WHEN** the user runs `bash angon_install.sh proj -- --preset recommended`
- **THEN** `proj/` holds `angon_tooling/` (sha256 checked), the install wizard ran there with `--preset recommended`,
  and the last lines say `cd <abs>/proj && claude`, then `/angon-init`

#### Scenario: angon_tooling is already there
- **GIVEN** a dir that holds `angon_tooling/`
- **WHEN** the user runs `bash angon_install.sh <dir>`
- **THEN** it exits 1 before any download and names `angon.py upgrade` (a git checkout) or README "Updating"

#### Scenario: checksum mismatch
- **GIVEN** a release whose `.sha256` does not match the archive
- **WHEN** the installer runs
- **THEN** it exits 1 with `sha256 mismatch`, and the dir holds neither the download nor `angon_tooling/`

#### Scenario: a pinned version
- **GIVEN** the installer of any release
- **WHEN** the user runs it with `--version v0.9.9` (or `0.9.9`)
- **THEN** it downloads `v0.9.9/angon_tooling-0.9.9.tar.gz`

#### Scenario: no dir and no input
- **GIVEN** no dir argument, no `--yes` and an empty stdin
- **WHEN** the installer runs
- **THEN** it exits 1 with `no project dir given`

### Requirement: Upgrade command
`angon.py upgrade [--ref <ref>]` SHALL upgrade a git checkout of angon_tooling: refuse a checkout without `.git` (a
release archive: README "Updating") or with uncommitted changes, `git fetch --tags --force` (a tag moved upstream
replaces the local one instead of failing the fetch: task #0288), check out the ref (default: the highest stable
`vX.Y.Z` tag by number; pre-release and other tags ignored), then run `render` and then `doctor` of the
**checked-out** `scripts/angon.py` in a subprocess, and end with a line to restart the Claude Code session. It prints
the CHANGELOG versions crossed upward whose section has "Migration from" (from the instance manifest's
`tooling_version`, the version the last render ran, else the checkout's `VERSION`: task #0296; also when already at
the ref), a note when it leaves a branch (detached
at the tag, how to switch back), a note on a downgrade, and a note when a config draft is pending (never applied).
Already at the ref, render and doctor still run; at the same tag name on a different commit (the tag moved
upstream) it SHALL print `<tag> (tag moved: <old sha> → <new sha>)` instead of `already at <tag>` (task #0295). A failed render stops before doctor and prints how to go back (after a moved tag: the old commit); the
exit code is render's, else doctor's. `apply-config` is not run (an unreviewed draft is never applied). Decided by:
project owner, 2026-12-01, task #0244. `--ref` SHALL name a tag (`refs/tags/<ref>` after the fetch; a pre-release
tag is valid): anything else is refused before any checkout, naming the newest `vX.Y.Z` tag and that branches are not
upgrade targets (a fetch does not update local branches). Decided by: coordinator, 2026-12-05, task #0254.
Release tags SHALL follow one convention: a stable release is `vX.Y.Z`, an experimental release `vX.Y.Z-exp.N`; an
experimental (or any suffixed) tag is never the default upgrade target, only an explicit `--ref`. Decided by: project
owner, 2026-12-05, task #0286 (stable line 0.14, 0.15 experimental).
Refs: task #0244, #0254, #0288, #0295, #0296 · `tests/test_upgrade.py`

### Requirement: Upgrade is named where the tooling is out of date
The session status line `Tooling instance is stale: ... → run render, then restart the session` SHALL add one
sentence naming `angon.py upgrade` when the manifest records a tooling commit (a git checkout); for a release archive
the line stays as is. The tooling-guard block message SHALL carry the same sentence (`angon.guards.tooling.UPGRADE_HINT`),
since a `git pull` in `angon_tooling/` is blocked there.
Refs: task #0245 · `tests/test_doctor.py`, `tests/test_hooks.py`

#### Scenario: stale git checkout
- **GIVEN** an instance rendered from a git checkout of angon_tooling that has moved since
- **WHEN** a session starts
- **THEN** the stale-instance line says to render and restart, then that a git checkout is updated with
  `python3 angon_tooling/scripts/angon.py upgrade`; from a release archive it names no upgrade

#### Scenario: newest tag by default
- **GIVEN** a clean checkout at `v0.1.0` whose origin has `v0.2.0`, `v0.9.0`, `v0.10.0`, `v1.0.0-rc1`
- **WHEN** the user runs `angon.py upgrade`
- **THEN** angon_tooling is at `v0.10.0`, render and doctor of `0.10.0` ran, the Migration sections of 0.2.0 and
  0.10.0 are named, and the last line asks to restart the session

#### Scenario: dirty checkout refused
- **GIVEN** a checkout with an uncommitted change
- **WHEN** the user runs `angon.py upgrade`
- **THEN** it exits 1 naming the uncommitted changes, and nothing is checked out or rendered

#### Scenario: release archive refused
- **GIVEN** an `angon_tooling/` without `.git`
- **WHEN** the user runs `angon.py upgrade`
- **THEN** it exits 1 pointing to README "Updating"

#### Scenario: a branch is not an upgrade target
- **GIVEN** a clean checkout whose origin has release tags and a branch `main`
- **WHEN** the user runs `angon.py upgrade --ref main`
- **THEN** it exits 1 saying `main` is not a release tag and naming the newest tag, and nothing is checked out or
  rendered; `--ref v0.2.0` or `--ref v1.0.0-rc1` checks out that tag

#### Scenario: an experimental release is never the default
- **GIVEN** a clean checkout whose origin has `v0.14.1` and `v0.15.0-exp.1`
- **WHEN** the user runs `angon.py upgrade`
- **THEN** angon_tooling is at `v0.14.1`; `angon.py upgrade --ref v0.15.0-exp.1` checks out `v0.15.0-exp.1`

#### Scenario: a tag moved on the remote
- **GIVEN** a checkout that has fetched `v0.10.0`, and the remote re-points `v0.10.0` to a newer commit
- **WHEN** the user runs `angon.py upgrade`
- **THEN** the fetch succeeds, the local tag follows the remote, and angon_tooling is at the new commit

#### Scenario: the checked-out tag moved on the remote
- **GIVEN** a checkout at `v0.1.0`, and the remote re-points `v0.1.0` to a newer commit
- **WHEN** the user runs `angon.py upgrade --ref v0.1.0`
- **THEN** it prints `angon_tooling: v0.1.0 (tag moved: <old sha> → <new sha>)`, not `already at`, and render and
  doctor run

#### Scenario: migrations counted from the rendered instance
- **GIVEN** an instance rendered by 0.12.3 whose angon_tooling was then checked out to `v0.14.1` by hand
- **WHEN** the user runs `angon.py upgrade`
- **THEN** it prints `already at v0.14.1` and names the Migration sections of 0.13.0 and 0.14.x; without a
  manifest `tooling_version` it counts from the checkout's `VERSION`

#### Scenario: render fails
- **GIVEN** a target version whose render fails
- **WHEN** the user runs `angon.py upgrade`
- **THEN** doctor does not run, the output names `git -C angon_tooling checkout <old>` and the exit code is render's
