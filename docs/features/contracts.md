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
