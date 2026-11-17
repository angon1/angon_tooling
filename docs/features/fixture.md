# fixture

## Purpose
A small, offline multi-repo project (`fixtures/shop/`) and the command that builds it, used for demos and evals.

## Requirements

### Requirement: One command builds the fixture
`scripts/make_fixture.py <target>` SHALL create the api, web and worker repos in an empty target dir, each a git
repo with one commit by a fixed author at a fixed date, and install the tooling with `install.sh`. It MUST NOT
change the user's git config.
Refs: task #0033

#### Scenario: build into an empty dir
- **GIVEN** an empty or absent target dir
- **WHEN** `make_fixture.py <target>` runs
- **THEN** `api`, `web` and `worker` are clean git repos with one commit, `.claude/skills/angon-init` exists and a second build gives the same commit shas

#### Scenario: non-empty target
- **GIVEN** a target dir with files in it
- **WHEN** `make_fixture.py <target>` runs
- **THEN** it exits 1 and writes nothing

### Requirement: Optional render
With `--render` the script SHALL also render the shipped config; without it the project stays as after `install.sh`.
Refs: task #0033

#### Scenario: rendered fixture
- **GIVEN** a fixture built with `--render`
- **WHEN** `angon.py render` runs again
- **THEN** it reports 0 written/updated, 0 removed

### Requirement: Bare variant
`make_fixture.py <target> --bare` SHALL create the same three repos (same commit shas) with no `angon_tooling` link,
no `.claude/` and no `CLAUDE.md`; `--bare` with `--render` SHALL be rejected.
Refs: ADR 0009, task #0036

#### Scenario: bare build
- **GIVEN** an empty target dir
- **WHEN** `make_fixture.py <target> --bare` runs
- **THEN** the target holds only `api`, `web` and `worker`, with the same commit shas as a full build

### Requirement: Overlay variants
`make_fixture.py <target> --overlay <name>` SHALL copy the tree `fixtures/shop/overlays/<name>/` over the project dir
after `install.sh` and before render, keep its files byte for byte through render, and leave the repo commit shas as
in a build without it; an unknown name SHALL be rejected before anything is written. An overlay MAY replace
`.claude/angon.config.json`.
Refs: task #0053

#### Scenario: overlay survives render
- **GIVEN** an overlay with map files and a fixture built with `--render --overlay <name>`
- **WHEN** `angon.py render` runs again
- **THEN** it reports 0 written/updated, 0 removed, the overlay's files are unchanged and the repo shas equal a plain build

#### Scenario: unknown overlay
- **GIVEN** no dir `fixtures/shop/overlays/nope/`
- **WHEN** `make_fixture.py <target> --overlay nope` runs
- **THEN** it exits 2 and the target is not created

#### Scenario: overlay replaces the config
- **GIVEN** an overlay that carries `.claude/angon.config.json`
- **WHEN** the fixture is built with it and `--render`
- **THEN** the project's config is the overlay's and the render follows it

### Requirement: Contract copy equals its source
In a fresh fixture `web/openapi/api.openapi.json` SHALL equal `api/openapi.json` byte for byte, `web`'s types SHALL be
generated from the copy, and the `--check` commands SHALL exit 1 on drift.
Refs: task #0033

#### Scenario: api route changes
- **GIVEN** a fresh fixture and a changed route in `api/app.py`
- **WHEN** `export_openapi.py --check` runs, then `sync_contract.py --check`, then `gen_types.py --check`
- **THEN** each exits 1 until the previous step's output was regenerated or copied, and all exit 0 afterwards

### Requirement: Offline, stdlib only
Building the fixture and running its tests SHALL need no network and no packages beyond the Python standard library.
Refs: task #0033

#### Scenario: repo tests
- **GIVEN** a fresh fixture
- **WHEN** `python3 -m unittest discover -s tests -t .` runs in each repo
- **THEN** all tests pass
