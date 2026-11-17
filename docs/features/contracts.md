# Contracts

## Purpose
Names which committed file is a contract between repos, who provides it and who keeps a copy, so the tooling can
gate parallel work and check copies against their source (ADR 0013).

## Requirements

### Requirement: Contract registry
The system SHALL read the optional config key `contracts` through `angon.contracts.registry`, reject an invalid
registry at render and `apply-config` with every finding listed at once, and store repo aliases as repo names.
Refs: ADR 0013 · task #0078

#### Scenario: Valid registry loads
- **GIVEN** a config whose `contracts` has `items` (openapi, provider `api`, consumer `web` by alias)
- **WHEN** the registry is loaded
- **THEN** `items` has the provider and consumer repo names, and the derived graph shows `api` provides and `web`
  consumes `items`

#### Scenario: Invalid registry lists every finding
- **GIVEN** a contract with an unknown consumer repo, the provider as its own consumer and no `source`
- **WHEN** `angon.py render` runs
- **THEN** it exits 1, names each finding on its own line, and writes nothing

#### Scenario: Config without contracts is unchanged
- **GIVEN** a config with no `contracts` key
- **WHEN** it is validated and rendered
- **THEN** there are no findings and the render is the same as before the key existed

### Requirement: Read contracts from the command line
The system SHALL provide `contracts.py list`, `show <id> [--path PREFIX] [--task NNNN]` and `who-consumes <id>`
(instance `.claude/angon/bin/contracts.py`, checkout `python3 -m angon contracts`), read only and in the rendered
permission allowlist; `show` reads the provider's `source` from its local base branch (never the working tree),
or with `--task` the frozen copy `tasks/NNNN_*/contract/<id><suffix>`; an error goes to stderr with exit 1.
Refs: ADR 0013 · task #0079

#### Scenario: Who consumes a contract
- **GIVEN** the shop fixture, where `web` holds a copy of the `items` contract of `api`
- **WHEN** `contracts.py who-consumes items` runs
- **THEN** it prints `web`

#### Scenario: Show an OpenAPI contract
- **GIVEN** the shop fixture with `openapi.json` committed on `api`'s `main` and an uncommitted edit of it
- **WHEN** `contracts.py show items` runs
- **THEN** it prints one row per operation of the committed file (method, path, operationId, request body schema,
  response codes), sorted by path and method, and ignores the uncommitted edit

#### Scenario: Filter operations by path prefix
- **GIVEN** the shop fixture
- **WHEN** `contracts.py show items --path /items/` runs
- **THEN** only `GET /items/{id}` is listed

#### Scenario: Frozen copy of a task
- **GIVEN** a task dir `tasks/0082_items_v2/` with or without `contract/items.json`
- **WHEN** `contracts.py show items --task 0082` runs
- **THEN** it prints the operations of the frozen copy, or exits 1 naming the expected path when it is missing

#### Scenario: Unknown contract
- **GIVEN** a registry without `nope`
- **WHEN** `contracts.py show nope` or `who-consumes nope` runs
- **THEN** it exits 1 with `contracts: error: unknown contract 'nope'` and the known ids on stderr
