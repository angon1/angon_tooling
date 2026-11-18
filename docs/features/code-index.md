# code-index

## Purpose
A deterministic code index of the project's repos, generated from code (no model), that agents query instead of
reading a hand-written map: map variant (c) of the map eval (prototype; the form of maps is decided after the eval).

## Requirements

### Requirement: Deterministic build from code
`code_index.py build [--project-dir D] [--out FILE]` (shipped by the `maps` module as `.claude/angon/bin/code_index.py`)
SHALL write one JSON index of every configured repo's tracked files: Python modules, classes, functions and
methods (signature, first docstring line, line), UPPER_CASE constants and imports via `ast`; TS/JS exports,
imports and `fetch(` calls with a literal URL via a regex pass; each repo's HEAD sha. The same code MUST give a
byte-identical file: sorted keys, no timestamps, no absolute paths. Default output: `docs/index/code-index.json`
in project_dir (outside the repos).
Refs: task #0090

#### Scenario: same code, same bytes
- **GIVEN** two copies of a project with the same repo commits in different dirs
- **WHEN** `code_index.py build` runs in each, and once more in the first
- **THEN** the three index files are byte-identical and hold no absolute path or timestamp

#### Scenario: tracked code only
- **GIVEN** a repo with an untracked `.py` file and a tracked file under `node_modules/`
- **WHEN** the index is built
- **THEN** neither file is in the index

### Requirement: Contract edges from the registry
The index SHALL hold every registered contract (config `contracts`, read through `angon.contracts.registry`):
id, type, provider repo and source path, consumer repos and copy paths and, for an `openapi` source, its
operations (method, path, operationId, line in the source).
Refs: task #0090

#### Scenario: openapi contract
- **GIVEN** a registry entry `items` (openapi, provider api, consumer web)
- **WHEN** the index is built
- **THEN** it lists `items` with its consumer copy and the operations `list_items`, `create_item`, `get_item`

### Requirement: Query and explain from the index
`code_index.py query "<words>" [--budget N]` SHALL print the best hits, one line each
(`symbol  kind  repo/file:line  — first doc line`), at most N (default 30) and then `... truncated, M more`;
no hit exits 4. `code_index.py explain <symbol>` (`name`, `Class.name`, `repo:name` or `repo/file`) SHALL print
the symbol and its direct neighbours: module, members, imports, importers in its repo, contract edges, and for
operations and functions the matching `fetch` calls across repos; several candidates exit 3 and list them,
none exits 4. A repo whose HEAD moved since the build is named on stderr. `query` and `explain` are in the rendered
permission allowlist; `build` asks.
Refs: task #0090

#### Scenario: budget
- **GIVEN** a query with more hits than `--budget 2`
- **WHEN** it runs
- **THEN** it prints two hit lines and a `... truncated, N more` line

#### Scenario: cross-repo edge
- **GIVEN** an index with the openapi contract `items` and a web function calling `fetch(`${base}/items`, {method: "POST"})`
- **WHEN** `explain createItem` runs
- **THEN** it prints `calls: create_item  operation  api/openapi.json:<line>`, and `explain list_items` names the calling fetch

#### Scenario: ambiguous name
- **GIVEN** `handle` defined in api and in web
- **WHEN** `explain handle` runs
- **THEN** it exits 3 listing both, and `explain web:handle` exits 0

### Requirement: Indexed fixture overlay
The fixture overlay `indexed` SHALL hold the index of the shop fixture, a short narrative (`docs/index/narrative.md`:
the Product, Request flow and Local run sections of the `mapped` overlay's project map) and a `CLAUDE.local.md`
that sends agents to `query` / `explain` before Glob/Grep. `scripts/make_indexed_overlay.py` regenerates both
generated files; the committed index MUST equal a fresh build. The overlay is the eval arm `angon-indexed`.
Refs: task #0090

#### Scenario: fixture changed
- **GIVEN** a change to a shop fixture repo
- **WHEN** the test suite runs
- **THEN** the committed-index test fails until `python3 scripts/make_indexed_overlay.py` is rerun
