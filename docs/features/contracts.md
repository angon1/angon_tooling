# Contracts

## Purpose
Names which committed file is a contract between repos, who provides it and who keeps a copy, so the tooling can
gate parallel work and check copies against their source (ADR 0013).

## Requirements

### Requirement: Contract registry
The system SHALL read the optional config key `contracts` through `angon.contracts.registry`, reject an invalid
registry at render and `apply-config` with every finding listed at once, and store repo aliases as repo names.
The contract types are `openapi` and `file`; an entry of the removed type `narrative` SHALL stop render and
`apply-config` with the steps to migrate (delete the entry, describe the boundary in `docs/project-map.md`).
Refs: ADR 0013, ADR 0014 · task #0078, task #0105

#### Scenario: Narrative contract stops apply-config
- **GIVEN** a config draft with a contract `proxy` of type `narrative`
- **WHEN** `angon.py apply-config` runs
- **THEN** it exits 1 with `proxy: type 'narrative' was removed (ADR 0014)` and the steps, and installs nothing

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

### Requirement: Discover proposes a registry
The system SHALL, on `angon.py discover --deep`, propose a `contracts` registry that passes registry validation:
one contract per group of files with the same committed bytes (HEAD) in several repos; a JSON with a top-level
`openapi` key is `openapi`, any other `.json` is `file`; the provider is the only holder whose CI `run:` step
names the file (that command, `--check` dropped, is `generate`), else the holder that added its path first;
the other holders are consumers, with `codegen` = `npm run <script>` of the first root `package.json` script
naming the copy. Groups at the same path in every repo, non-`.json` groups, several copies in one repo and an
unclear provider go to `contracts_skipped` with the reason. Both keys are absent when empty. `/angon-adopt`
shows the proposal and writes the key only as the user confirmed it.
Refs: ADR 0013 · task #0087

#### Scenario: Same-hash OpenAPI copies become one contract
- **GIVEN** `api` commits `openapi.json` and its CI runs `uv run python -m api.export_openapi --check`, `web` and
  `worker` commit byte copies, and a `web` package.json script names the copy
- **WHEN** `discover --deep` runs
- **THEN** it proposes one `openapi` contract with provider `api`, `generate` without `--check`, and consumers
  `web` (with `codegen` `npm run <script>`) and `worker`

#### Scenario: A vendored file copy becomes a file contract
- **GIVEN** `ingest` added a corpus JSON before `api` and `gw` committed byte copies of it
- **WHEN** `discover --deep` runs
- **THEN** it proposes a `file` contract with provider `ingest` and consumers `api` and `gw`, and a file at the
  same path in every holding repo (e.g. `.python-version`) is listed under `contracts_skipped`

#### Scenario: Nothing to propose
- **GIVEN** repos that share no committed file
- **WHEN** `discover --deep` runs
- **THEN** the output has neither `contracts` nor `contracts_skipped`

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

### Requirement: Freezing a planned contract
`angon.contracts.check.freeze(project_dir, task_meta, contract_id)` SHALL write the provider's `source` as
committed on the contract task's branch (trunk repos: the base branch; never the working tree) to
`tasks/NNNN_slug/contract/<id><source suffix>`, store its SHA-256 in `contract.<id>` and return the path and hash.
It SHALL refuse a task without `contract.<id>`, an already frozen contract (immutable: a change is a new contract
task), a task without a `branch` on a non-trunk provider, and a source missing on the branch. `tasks.py close`
calls it (task #0084); there is no freeze command.
Refs: ADR 0013 · task #0082 · task #0080 · task #0103

#### Scenario: freeze reads the committed branch
- **GIVEN** contract task 0001 with `contract.items`, `openapi.json` changed and committed on its branch and edited
  again without a commit
- **WHEN** `freeze` runs for `items`
- **THEN** `tasks/0001_<slug>/contract/items.json` holds the committed bytes and `contract.items` their SHA-256

#### Scenario: second freeze refused
- **GIVEN** a contract task whose `contract.items` already holds a hash
- **WHEN** `freeze` runs for `items` again
- **THEN** it raises an error saying the contract is already frozen, and nothing is written

#### Scenario: Contract task without a branch
- **GIVEN** contract task 0001 on the non-trunk `api` whose `task.json` has no `branch`
- **WHEN** `freeze` runs for `items`
- **THEN** it raises an error saying the task has no branch, and nothing is written (never the base source)

### Requirement: Binding check
`contracts.py check` SHALL compare, for every contract and consumer, the SHA-256 of the consumer's
`copy` on its local base branch with that of the provider's `source` on its local base branch (committed files
only, no fetch, no commands), print one line `<id>  <consumer>  <status>` with status `ok`, `drift`, `missing`
(either file absent on its ref) or `pending <task>` (the differing side equals the frozen copy of contract task
`<task>` while a task that is not done or abandoned has `contract_ref.<id> = <task>`; otherwise the status is
`drift`), and exit 1 when any status is `drift` or `missing`. It is in the rendered permission allowlist.
Refs: ADR 0013 · task #0080 · task #0103

#### Scenario: Fixture in sync
- **GIVEN** the shop fixture, where `web`'s `openapi/api.openapi.json` equals `api`'s `openapi.json` on `main`
- **WHEN** `contracts.py check` runs
- **THEN** it prints `items  web  ok` and exits 0

#### Scenario: Broken consumer copy
- **GIVEN** a changed copy committed on `web`'s base branch
- **WHEN** `contracts.py check` runs
- **THEN** it prints `items  web  drift` and exits 1; an uncommitted change alone keeps `ok`

#### Scenario: Copy absent
- **GIVEN** the copy (or the provider's source) removed on its base branch
- **WHEN** `contracts.py check` runs
- **THEN** the consumer's status is `missing` and the exit code 1

#### Scenario: Planned change half merged
- **GIVEN** contract task 0001 froze a new `items`, task 0002 with `contract_ref.items = "0001"` is not done, and
  only one side (copy or source) on its base equals the frozen copy
- **WHEN** `contracts.py check` runs
- **THEN** the status is `pending 0001` and the exit code 0

#### Scenario: Merged contract change nothing will finish
- **GIVEN** the same frozen `items`, the source on base equals it, the copy does not, and no task with
  `contract_ref.items = "0001"` is open (none, or all done or abandoned)
- **WHEN** `contracts.py check` runs
- **THEN** the status is `drift` and the exit code 1

### Requirement: Contracts between monorepo parts
Contract files SHALL be read relative to the repo's `path`, so a provider and a consumer can be parts of one git
repo (ADR 0026): `source` and `copy` are paths inside the part, not inside the git root.
Refs: ADR 0026 · task #0173

#### Scenario: provider and consumer in one monorepo
- **GIVEN** parts `mono-api` (`mono/apps/api`, provides `items` from `openapi.json`) and `mono-web`
  (`mono/apps/web`, copy `api.json`) of git repo `mono`, both files equal on `main`
- **WHEN** the binding check runs
- **THEN** `items  mono-web` is `ok`; after a changed `apps/api/openapi.json` is committed it is `drift`

### Requirement: Contract state file
The binding check SHALL be written to `.claude/angon/state/contracts.json` as `{written_at, base_shas: {repo: sha},
contracts: {id: {consumers: {repo: status}}}}` (`base_shas`: the local base sha of every repo of a
contract, `null` when unresolvable), atomically (temp file + rename), by the one function
`angon.contracts.check.write_state`. `contracts.py check`, every `tasks.py close` and the session-status hook in a
project with a `contracts` registry write it; `check --task` does not. A reader (`angon.contracts.check.read_state`)
SHALL treat the file as absent when a recorded base sha differs from the repo's current local base sha (stale).
Refs: ADR 0012 · ADR 0013 · task #0080 · task #0084 · task #0086

#### Scenario: Check writes the state
- **GIVEN** the shop fixture in sync
- **WHEN** `contracts.py check` runs
- **THEN** the state file holds `written_at`, the base shas of `api` and `web`, and `items` → `web: ok`, with no
  temp file left beside it

#### Scenario: Stale state
- **GIVEN** a state file written before a consumer's base branch got a new commit
- **WHEN** a reader reads it
- **THEN** it gets nothing (stale); a commit on a task branch does not make it stale

### Requirement: Drift alert at session start
With a `contracts` registry, the session-status hook SHALL run the binding check at session start (hash reads only),
write the state file, and print a `Contracts` block with one line per contract and consumer that is not `ok`:
`<id> → <consumer alias>: drift | missing (<why>)`; `pending <task>` is printed as informative (a planned change
half merged), not as drift. When every consumer is `ok` it prints nothing. Without `contracts` it runs no check, prints
nothing and writes no state file. A failing check gives one `Contracts unavailable` line, never a failed status.
Refs: ADR 0013 · task #0086

#### Scenario: Drift named at session start
- **GIVEN** a registry where `web`'s copy of `items` differs from the provider's source on the base branches
- **WHEN** a session starts
- **THEN** `[angon status]` holds `  - items → web: drift (the consumer's copy differs from the provider's source)`
  and the state file says `drift`

#### Scenario: Pending is informative
- **GIVEN** the copy equals the frozen copy of contract task 0001 and an open task builds on 0001
- **WHEN** a session starts
- **THEN** the line is `  - items → web: pending 0001 (a planned contract change, half merged; informative)`

#### Scenario: No registry
- **GIVEN** a config without `contracts`
- **WHEN** a session starts
- **THEN** no `Contracts` line is printed and no state file is written

### Requirement: Task contract check
`contracts.py check --task NNNN` SHALL run the close checks of ADR 0013 section 4 for every contract
whose provider or consumer is in the task's repos, without closing, reading hashes on the task's branch (trunk
repos: the base branch), and print one row `ok|FAIL  <id>  <repo>  <check>: <detail>` per check; it exits 1 when
a row fails. Checks: `generate` (provider) and `codegen` (consumer) run in the repo through `envrun` when the
instance ships it, only on a clean tree (`git status --porcelain` empty, untracked files included; else the row
fails with "commit or stash first" and nothing runs), and leave it clean; `source` (provider, not for its contract
task) equals the frozen copy of the `contract_ref` task or, with `base` or no ref, the source on the provider's base
(a difference fails and the detail names its classification, `additive change vs ...` or `breaking change vs
...`; accepting an additive change is `close --additive`); `copy` (consumer) has the same hash as that
expected source. A task that holds the provider of a contract and has no `contract_ref` for it (a spanning task,
or a contract task listing consumers) compares its `copy` rows with the provider's source on the task branch, and
its `source` row passes a change when every consumer of the contract is in the task's repos. It SHALL refuse,
running nothing, when a repo that runs a command does not have the task branch checked out. It runs project
commands, so it stays on ask.
Refs: ADR 0013 · ADR 0016 · task #0080 · task #0081 · task #0103

#### Scenario: Contract task with a regenerated source
- **GIVEN** contract task 0001 on `api` whose branch commits `openapi.json` regenerated by `generate`
- **WHEN** `contracts.py check --task 0001` runs with that branch checked out
- **THEN** it prints `ok    items  api  generate: no diff` and exits 0; with a stale `openapi.json` the row fails

#### Scenario: Dirty tree refused
- **GIVEN** contract task 0001 whose branch commits a stale `openapi.json`, regenerated in the working tree but not
  committed
- **WHEN** `contracts.py check --task 0001` runs
- **THEN** the `generate` row fails with "working tree not clean: commit or stash first" and `generate` does not run

#### Scenario: Consumer against a frozen copy
- **GIVEN** task 0002 on `web` with `contract_ref.items = "0001"` and a copy on its branch that still equals base
- **WHEN** `contracts.py check --task 0002` runs
- **THEN** the `copy` row fails naming the frozen copy of 0001; after the frozen file is copied and committed it
  passes

#### Scenario: Provider changed against base
- **GIVEN** task 0003 on `api` with no `contract_ref` whose branch changes `openapi.json`
- **WHEN** `contracts.py check --task 0003` runs
- **THEN** the `source` row fails with "additive change vs api main" or "breaking change vs api main"

#### Scenario: One task spans provider and every consumer
- **GIVEN** task 0004 on `api` and `web` with no `contract_ref.items` whose branches change `openapi.json` and refresh
  `web`'s copy to match
- **WHEN** `contracts.py check --task 0004` runs
- **THEN** every row passes; the `source` row says "... change vs api main; every consumer is in the task"; with a
  stale copy the `copy` row fails "differs from api <task branch>"; with a consumer outside the task the `source`
  row fails as for a provider-only task

#### Scenario: Wrong branch checked out
- **GIVEN** a task whose repo has HEAD on `main`, not the task branch
- **WHEN** `contracts.py check --task NNNN` runs
- **THEN** it exits 1 with "check out <branch>" on stderr and runs no command

### Requirement: Close runs the contract checks
In a project with a `contracts` registry, `tasks.py close <id>` of a work task SHALL first run the task contract
check (after the close gate of ADR 0017, whose rows it reports together); `generate`/`codegen` SHALL run only in
the task repos with a diff (`git diff <base>...<task branch>`; trunk: `touched`), also in
`contracts.py check --task`, while the hash rows run as before. The HEAD check and the `generate`/`codegen`
commands SHALL use the task's working tree (its worktree slot when task.json records one, ADR 0029); the hash rows
read committed refs. When a row fails it SHALL exit 1 naming every failing check as `<contract> <repo> <check>: <detail>` and write
nothing (no status, no freeze, no state file). The checks run before the tasks lock is taken. On green a contract
task's contracts are frozen (`freeze`), the task becomes done and the binding check rewrites the state file.
- `--additive <contract> --reason "..."` SHALL accept a failing `source` row only when its classification is
  additive, and append an agent decision line (contract, repo, classification, reason) to the task's
  `decisions.md`; a breaking, unchanged or uncompared source is refused (a breaking change needs a new contract
  task).
- `--skip generate|codegen --reason "..."` SHALL not run that command check (its repo then needs no HEAD check)
  and append `{check, reason, at}` to `task.json` `close_skipped`, shown by `tasks.py show`. Hash checks (`source`,
  `copy`) cannot be skipped; a skip that matches no check of the task is refused.
Refs: ADR 0013 · ADR 0017 · ADR 0029 · task #0084 · task #0106 · task #0211

#### Scenario: Broken consumer copy blocks done
- **GIVEN** task 0001 on `web` whose branch commits a broken `api.json`
- **WHEN** `tasks.py close 1` runs
- **THEN** it exits 1 with `items web copy: api.json differs from svc-api main` on stderr, and `task.json`, the
  map and the state file are unchanged

#### Scenario: Commands only where the task changed something
- **GIVEN** task 0001 on `web` whose branch has no commit yet
- **WHEN** `tasks.py close 1` runs
- **THEN** only the `copy` row runs (no `codegen`, no HEAD check) and the task is done

#### Scenario: Green consumer task
- **GIVEN** task 0001 on `web` with a commit on its branch, whose copy equals the provider's base source and whose
  `codegen` leaves no diff
- **WHEN** `tasks.py close 1` runs
- **THEN** 0001 is done with `closed`, `after_close` and the `checks` rows, and the state file says `items` →
  `web: ok`

#### Scenario: Spanning task closes
- **GIVEN** a task on `api` and `web` (every consumer of `items`) with no `contract_ref.items`, whose branches change
  the source and refresh the copy
- **WHEN** `tasks.py close` runs
- **THEN** the task is done without a separate contract task

#### Scenario: Contract task freezes on close
- **GIVEN** contract task 0001 with `contract.items` whose branch commits a regenerated `openapi.json`
- **WHEN** `tasks.py close 1` runs
- **THEN** `tasks/0001_<slug>/contract/items.json` holds the committed source, `contract.items` its SHA-256, and
  0001 is done; with a stale `openapi.json` the `generate` check fails and nothing is frozen

#### Scenario: Additive change accepted
- **GIVEN** provider task 0001 whose branch adds a path to `openapi.json`
- **WHEN** `tasks.py close 1` runs, then `tasks.py close 1 --additive items --reason "new endpoint"`
- **THEN** the first call fails naming the additive change; the second closes the task and `decisions.md` holds
  an agent decision line with `items`, `additive` and the reason

#### Scenario: Breaking change refused
- **GIVEN** provider task 0001 whose branch removes an operation
- **WHEN** `tasks.py close 1 --additive items --reason "..."` runs
- **THEN** it exits 1 saying the change is breaking, and nothing is written

#### Scenario: Provider task in a worktree
- **GIVEN** provider `api` with `worktrees: 2`, contract task 0001 in slot `worktrees/api-1` with a regenerated
  `openapi.json` committed there, and the main checkout on `main`
- **WHEN** `tasks.py close 1` runs
- **THEN** the HEAD check passes and `generate` runs in the slot with no diff; an uncommitted change in the slot
  fails `generate` with `working tree not clean`

#### Scenario: Skipped command check
- **GIVEN** task 0001 on `web` whose `codegen` cannot run here
- **WHEN** `tasks.py close 1 --skip codegen --reason "needs the dev server"` runs
- **THEN** 0001 is done, `codegen` did not run, and `tasks.py show 1` lists `close_skipped` with the check, the
  reason and the time

### Requirement: OpenAPI change classification
The system SHALL classify a change of a contract source as `additive` or `breaking` (`angon.contracts.openapi.classify`
on the OpenAPI JSON; a `file` contract: any change is breaking). Breaking: an operation (method + path) removed; a
required parameter added (also an optional one made required), removed or its schema changed (a `$ref` parameter is
resolved from `components` first); a request body made required; a `type`/`$ref`/`format` change of a request body
or 2xx response schema (e.g. switched to another schema); a schema in `components.schemas` removed; a property
removed from `required`; a `type`/`$ref`/`format` change of a components schema, its array `items` or a property; a
new required property in a schema reachable via `$ref` (transitively) from a request body or a parameter; an
optional property removed from a schema reachable via `$ref` (transitively) from a response. Everything else is
additive: new operations, optional parameters and fields, new required fields in response-only schemas, optional
fields removed from request-only schemas, descriptions, formatting. Documented limits: inline schemas are compared
only by their `type`/`$ref`/`format`, no enum narrowing, no `oneOf`/`allOf`/`anyOf` semantics, a removed 2xx response code is not classified.
Refs: ADR 0013 · task #0081 · task #0104

#### Scenario: Added operation
- **GIVEN** the source on base and a version that adds `GET /tags`
- **WHEN** the change is classified
- **THEN** it is `additive` with the row `operation GET /tags added`

#### Scenario: New required field in a response-only schema
- **GIVEN** `Item` is referenced only by responses and the new version adds `sku` to its `required`
- **WHEN** the change is classified
- **THEN** it is `additive` with `Item.sku: new required property (response only)`

#### Scenario: New required field in a request schema
- **GIVEN** `Tags` is reachable from the `NewItem` request body through a nested `$ref`
- **WHEN** the new version adds `main` to the `required` of `Tags`
- **THEN** it is `breaking` with `Tags.main: new required property (request)`

#### Scenario: Request or response switched to another schema
- **GIVEN** the 2xx response of `GET /items/{id}` refers to `Item`
- **WHEN** the new version adds a schema `Item2` and points the response to it
- **THEN** it is `breaking` with `GET /items/{id}: response 200 application/json: $ref ...Item -> ...Item2` (the
  added schema stays an `additive` row)

#### Scenario: Request body made required
- **GIVEN** `POST /items` has an optional request body
- **WHEN** the new version sets `requestBody.required: true`
- **THEN** it is `breaking` with `POST /items: request body made required`

#### Scenario: Required component parameter added
- **GIVEN** `GET /items` uses parameters by `$ref` to `components.parameters`
- **WHEN** the new version adds a `$ref` to a required component parameter `sort`
- **THEN** it is `breaking` with `GET /items: required parameter query sort added`, and each `$ref` parameter is
  keyed by its resolved `in` and `name`

#### Scenario: Optional field removed from a response schema
- **GIVEN** `Item` is reachable from a response
- **WHEN** the new version removes its optional property `note`
- **THEN** it is `breaking` with `Item.note: optional property removed (response)`; the same removal from the
  request-only `NewItem` is `additive`

#### Scenario: Removed operation or changed required field
- **GIVEN** a new version that removes `GET /items/{id}`, removes a schema, adds/removes a required parameter or
  changes its schema, drops a property from `required`, or changes a property's `type`, `$ref` or `format`
- **WHEN** the change is classified
- **THEN** it is `breaking` and each change is one row

#### Scenario: File contract
- **GIVEN** a `file` contract whose source differs in any byte
- **WHEN** the change is classified
- **THEN** it is `breaking`

### Requirement: Contract diff
The system SHALL provide `contracts.py diff <id> [--task NNNN]` (read only, in the rendered permission allowlist):
the provider's `source` on its local base branch against the source committed on the provider's current branch
(HEAD, never the working tree) or, with `--task`, the task's frozen copy. It prints a header
`<id> (<type>) <provider>:<source> <base> -> <branch or frozen path>`, the classification (`no change`, `additive`,
`breaking`) and one indented row `<kind>  <change>` per change. It is informational and exits 0 whatever the
classification; a missing source or a missing frozen copy is an error (stderr, exit 1).
Refs: ADR 0013 · task #0081

#### Scenario: Diff against the provider's branch
- **GIVEN** the shop fixture with `api` on a branch that replaces `GET /items/{id}` with `DELETE /items/{id}` and
  makes `sku` required in `NewItem`
- **WHEN** `contracts.py diff items` runs
- **THEN** it prints `breaking` with the rows for the removed and the added operation and
  `NewItem.sku: new required property (request)`, and exits 0

#### Scenario: Diff against a frozen copy
- **GIVEN** task 0091 whose frozen copy adds `GET /tags`
- **WHEN** `contracts.py diff items --task 0091` runs
- **THEN** it prints `additive` and `operation GET /tags added`

#### Scenario: Nothing changed
- **GIVEN** the provider on its base branch
- **WHEN** `contracts.py diff items` runs
- **THEN** it prints `no change`

### Requirement: Where agents read contracts
The rendered prose SHALL send agents to `contracts.py show <id>` for the shape of a registered contract; no skill,
CLAUDE.md fragment, seed template or stack tells a plan or a task to write shapes into prose, and
`/angon-update-project-map` never reads or writes `tasks/` (F10).
Refs: ADR 0013, ADR 0014 · task #0085, task #0105

#### Scenario: No contradicting sentence
- **GIVEN** the prose under `components/` and `stacks/`
- **WHEN** it is searched for the sentences ADR 0013 section 6 replaces
- **THEN** none is found

#### Scenario: Map refresh leaves a planned contract untouched
- **GIVEN** the `maps` component
- **WHEN** its files are searched for `tasks/`
- **THEN** every mention forbids touching it

### Requirement: Briefs carry the contract
`/angon-new-task` SHALL give every brief of a task with `contract_ref.<id> = <T>` the frozen path and the output of
`contracts.py show <id> --task <T>` (with `"base"`: `contracts.py show <id>`), and a task whose repos hold the
provider and a consumer of one contract SHALL run the specialists in sequence, provider first, unless the task
has `contract_ref` for that contract.
Refs: ADR 0013 · task #0085

#### Scenario: Brief of a task building against a frozen contract
- **GIVEN** task 0091 with `contract_ref` `{"items": "0090"}`
- **WHEN** the coordinator briefs its specialist
- **THEN** the brief holds `tasks/0090_*/contract/items.json` and the output of `contracts.py show items --task 0090`

#### Scenario: One task spans provider and consumer
- **GIVEN** a task on `api` and `web` that changes the `items` contract and has no `contract_ref.items`
- **WHEN** it is implemented
- **THEN** the `api` specialist runs first and the `web` specialist starts after it, from the committed source
