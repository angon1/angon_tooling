# 0013 — Contract model

- **Status:** accepted; narrowed by [0014](0014-map-form.md) (`docs/api-contracts.md` dropped; section 6 prose
  moves to the narrative page or the registry); partly superseded by [0016](0016-contract-model-amendments.md)
  (section 3 "a missing `contract_ref` never pairs", the "base or none" rows of the section 4 table)
  and, for worktree-enabled git roots only, by [0029](0029-parallel-work-on-git-worktrees-per-task.md)
  (section 3, the busy-repo rule)
- **Date:** 2026-11-17
- **Decided by:** project owner, 2026-11-17, task #0077

## Context
Vision principle 3: agents in repos that interact work at the same time only on a contract that is fixed and
stored as an artifact; repos without a shared contract are independent. Today the tooling knows no contract:
- `docs/api-contracts.md` is LLM prose ("verify against the code"); the map skill rewrites it from current code,
  so a planned, unimplemented contract disappears at the next refresh (F10), and five prompt files tell agents to
  "update `docs/api-contracts.md`" while two others say only the map skill writes it (F12(1));
- `tasks.py next` pairs any two ready tasks with disjoint repos; it ignores contracts and `in_progress` tasks;
- specialists start in parallel without a frozen artifact, and nothing checks provider and consumer at close (F11);
- `done` is a plain `update --status done`; no check can block it.

The real project (playground, read only) already solved the hard part by hand (Y2): each provider commits a
generated `openapi.json` (CI regenerates and diffs), consumers keep byte copies, web generates types from its copy.
Three OpenAPI copies, one corpus file, one vendored package, all byte-identical to their source. What is missing is
the tooling's knowledge of *which file is a contract, who provides it and who holds a copy*. Every source is JSON.

M3 tasks #0078–#0087 build on this ADR. The single readiness function (task #0076) is the place the gate plugs in.

## Options
1. **Extractor + sidecar** (synthesis WP-2 steps 1–2): parse provider code into `docs/contracts/<id>.json|md`.
   A second description of what the provider already exports; per-language extractors; sidecar and map can still
   disagree. Rejected by Y2.
2. **Registry of existing files, hash checks, planned contract frozen in the task dir** (blueprint M3 item 0).
   The provider's own exported file is the contract; the tooling only names it, copies it and compares hashes.
   Stdlib only, language-neutral, matches the playground's practice.
3. **Option 2 plus every blueprint extra** (`sync` command per consumer, `jsonschema` type with its own `show`
   and classifier, a generated endpoint block inside `api-contracts.md`, a schema version bump with a migration,
   a separate `freeze` command, a new `contracts` module). Each extra is a concept with no current user.
4. **Option 2, trimmed** (chosen): the extras of option 3 are cut or folded into existing steps; see Decision.

## Decision
Option 4. Five parts: registry, contract tasks, the `next` gate, `close` with checks, and the place of prose.

### 1. Registry (config key `contracts`, optional)
```json
"contracts": {
  "items": {
    "type": "openapi",
    "provider": "api",
    "source": "openapi.json",
    "generate": "python3 export_openapi.py",
    "consumers": [{"repo": "web", "copy": "openapi/api.openapi.json", "codegen": "python3 gen_types.py"}]
  },
  "proxy": {"type": "narrative", "provider": "infra", "consumers": [{"repo": "web"}, {"repo": "api"}]}
}
```
- Types: `openapi` (JSON only), `file` (any single file, compared by hash; a YAML spec is a `file`), `narrative`
  (prose in `docs/api-contracts.md`; no file, no check, no gate).
- `provider`, `consumers[].repo`: repo name or alias (stored as names, like task repos). `source`, `copy`: paths
  relative to the repo, no `..`, not absolute; required for every type except `narrative`. `generate` (provider)
  and `codegen` (consumer) are optional shell commands run in the repo (section 4).
- Id: `[a-z][a-z0-9-]{0,40}`. Validation lists every finding at once: unknown repo, provider listed as its own
  consumer, duplicate consumer, missing `source`/`copy`, unknown key, unknown type.
- The `provides`/`consumes` graph is derived from the registry, never stored.
- No `schema_version` bump: the key is optional and old configs stay valid. CHANGELOG entry, installer config
  register entry. Same for the two new optional `task.json` keys below: no migration.
- Hashes are SHA-256 of the file bytes as committed (`git show <ref>:<path>`), never the working tree, so a check
  reads what a PR will merge.

### 2. Binding and planned contract; contract tasks
- **Binding contract** = `source` on the provider's base branch (`repos[].base_branch` or
  `conventions.base_branch`), local ref, no fetch. As fresh as the local base (`angon-get-fresh-main.sh`).
- **Planned contract** = the output of a **contract task**: a task on the provider repo whose branch carries the
  changed signatures (stubs) and the regenerated `source`. It is a normal task type (no new type) marked in
  `task.json` by `"contract": {"<id>": null}` (set at planning; new-batch key `"contract": ["<id>"]`).
- **Freezing happens in `close`** of the contract task (no separate command): after its checks pass, close writes
  `git show <task branch>:<source>` to `tasks/NNNN_slug/contract/<id><source suffix>` and the hash into
  `"contract": {"<id>": "<sha256>"}`. A done contract task's frozen copy is immutable; a further change is a new
  contract task.
- **`contract_ref`** on a dependent task: `"contract_ref": {"<id>": "<contract task id>" | "base"}`.
  - `"<task id>"`: the task builds against that frozen copy. Setting it also adds the task to `depends_on`
    (`new`, `new-batch` with plan refs, `update --contract-ref`), so readiness needs no new rule. Validation: the
    referenced task has `contract.<id>`.
  - `"base"`: the task works against the binding contract and does not change it. Close verifies that claim.
  - A task may not hold both `contract.<id>` and `contract_ref.<id>`.
- A contract task is done when frozen, not when merged. A provider implementation task starts from the contract
  task's branch while that branch is unmerged (stacked PR, the existing rule in `angon-new-task` §7); the consumer
  copies the frozen file into its `copy` path (a byte copy, no `sync` command) and runs its `codegen`.
- When the contract task's PR merges, the stacked implementation PR is retargeted to the base branch at once
  (a child merged into an already merged parent branch never reaches the base; seen in the real project).

### 3. The `next` gate (task #0083)
After the single readiness function (#0076) gives the ready set, the parallel pick changes:
- **Busy repos first:** repos of `in_progress` tasks are taken before the pick (hard 1 agent per repo;
  `repos[].parallel: "worktree"` is M5). `next` returns the first ready task of the startable set.
- **Contract conflict:** tasks A and B (ready or in progress) conflict on a non-narrative contract C when one
  touches C's provider and the other touches a consumer of C. They may run together only when
  `A.contract_ref[C] == B.contract_ref[C]` and that value is `"base"` or a `done` task whose `contract.C` holds a
  hash. A missing `contract_ref` never pairs.
- Two consumers of one contract do not conflict. A single task spanning provider and consumer is one lane for
  `next`; inside it the new-task barrier (#0085) runs the specialists in sequence unless the task has
  `contract_ref.C`.
- Ready tasks held back get a reason in the queue (`held: {id: "contract items with 0083 (no frozen ref)"}`).
- The conflict test is a pure function in `angon/contracts/` over `(cfg, meta_a, meta_b, metas)`; `graph.queue`
  calls it. `angon.contracts.registry` imports nothing from `angon.tasks` (no cycle).

### 4. `tasks.py close` and its first checks (task #0084)
- `tasks.py close <id> [--additive <contract> --reason "..."] [--skip <check> --reason "..."]` runs the checks
  that apply, and on green sets `done` exactly as `update --status done` does today (`closed`, `after_close`).
  Red: exit 1, every failing check named with contract and repo, nothing written.
- `update --status done` is removed; `done` comes only from `close` (one path that M4 extends with tests, lint,
  maps). `abandoned` and every other status stay on `update`. Containers (milestone, roadmap) close the same way
  (no checks apply).
- Checks per task, for each non-narrative contract whose provider or consumer is in the task's repos. All hashes
  read the task's branch (trunk repos: base branch):

| task role | `contract_ref` | check |
|---|---|---|
| contract task (`contract.C`) | — | `generate` leaves no diff on the task branch; then freeze (section 2) |
| provider | task T | `generate` no diff; source hash == frozen hash, or `classify` = additive and `--additive C` given |
| provider | `base` or none | `generate` no diff; source == source on base, or additive with `--additive C` |
| consumer | task T | copy hash == frozen hash; `codegen` no diff |
| consumer | `base` or none | copy hash == provider source on base; `codegen` no diff |

- `--additive C --reason`: allowed only when `classify` returns additive; close appends an agent decision line to
  the task's `decisions.md` (contract, classification, reason). A breaking change never passes: it needs a new
  contract task.
- `--skip <check> --reason`: the one escape for a check that cannot run here (e.g. `generate` needs a service);
  stored in `task.json` `close_skipped: [{check, reason, at}]` and shown by `show`.
- "No diff" for `generate`/`codegen`: the task repo's `HEAD` is the task branch (else refuse: "check out <branch>");
  snapshot `git status --porcelain` + `git diff` before, run the command through the `envrun` loader in the repo,
  snapshot after; equal = no diff. Commands are the project's own; they run only in `close` and
  `contracts check --task`, never in a hook.

### 5. Checks, classification, state file (tasks #0080, #0081, #0086)
- **Binding check** (`contracts check`, no `--task`): for each non-narrative contract and consumer, hash of the
  copy on the consumer's base == hash of the source on the provider's base. Status per consumer: `ok`, `drift`,
  `missing` (file absent on the ref), `pending <task>` (the differing side equals a frozen copy of a contract
  task, i.e. a planned change half merged). Hash reads only, no commands: milliseconds.
- **Task check** (`contracts check --task NNNN`): the close table above, without closing.
- **Classification** (`classify(old, new)` on OpenAPI JSON; `file` type: any change is breaking):
  - breaking: an operation (method + path) removed; a required parameter added, removed or its schema changed;
    a schema in `components.schemas` removed; a property removed from `required` or its `type`/`$ref`/`format`
    changed; a new required property in a schema reachable (via `$ref`) from a request body or parameter;
  - additive: everything else (new operations, new optional fields, new required fields in response-only schemas,
    descriptions);
  - documented limits: no inline-schema comparison, no enum narrowing, no `oneOf`/`allOf` semantics.
- **`contracts diff <id> [--task NNNN]`**: provider source on base vs the task's frozen copy (or, without `--task`,
  vs the provider's current branch); prints the classification and the changed operations/fields.
- **State file** `.claude/angon/state/contracts.json` (ADR 0012 convention: atomic write, `written_at`):
  `{written_at, base_shas: {repo: sha}, contracts: {id: {consumers: {repo: status}}}}`. Written by one library
  function `angon.contracts.check.write_state`, called by `contracts check`, `close` and the session-status hook
  (binding check at session start). Readers: session status (one line per drifted contract and consumer) and the
  HUD (one section, only on drift). A reader treats the file as stale when a recorded base sha differs from the
  repo's current base sha.

### 6. Prose, maps and briefs (task #0085)
- `docs/api-contracts.md` keeps only what no spec file holds: common rules (errors, pagination, naming), enforcers,
  properties across hops (proxies), `⚠ Mismatches`, and the `narrative` contracts. Its first lines point to
  `contracts list` / `contracts show <id>` for shapes. No generated block inside it (a project-owned map does not
  mix in generated content; `show` is the summary, on demand).
- `angon-update-project-map` writes narrative only, never shapes of a registered contract, and never reads or
  writes `tasks/` (F10: a planned contract lives only in a task dir, so a map refresh cannot touch it).
- Every brief of a task with `contract_ref` carries the frozen path and the output of
  `contracts show <id> --task <T>` (F11); with `"base"` it carries `contracts show <id>`.
- The F12(1) sentences that tell a plan or a task to "update `docs/api-contracts.md`", or point agents there for
  shapes, are replaced:
  - `modules/specialists/claude.md` ("Agree the contract first (update `docs/api-contracts.md` in the plan)");
  - `modules/specialists/agents/angon-__repo__-specialist.md` (step 1 "also read `docs/api-contracts.md`";
    "Data contract ... as agreed in `docs/api-contracts.md`");
  - `modules/tasks/skills/angon-plan-tasks/SKILL.md` ("Contract first: a contract task that updates
    `docs/api-contracts.md`"; the plan example's context entry);
  - `modules/tasks/skills/angon-new-task/SKILL.md` §4 ("the data contract (...; `docs/api-contracts.md` when it
    crosses a service)");
  - `modules/maps/claude.md` ("endpoints and payloads between services: `docs/api-contracts.md`");
  - seeds `modules/maps/seed/docs/api-contracts.md` ("Verify against the code", endpoint table template),
    `change-recipes.md` ("A contract change updates `docs/api-contracts.md` before the code"), `project-map.md`;
  - `modules/maps/skills/angon-update-project-map/SKILL.md` step 3 (endpoint tables) and description;
  - stack file `profiles/react-vite-ts.md` ("types ... mirror the backend contract" → generated from the copy).
  `modules/core/claude.md` and `modules/docs/rules/angon-docs.md` ("maps only through map skills") stay: they are
  now consistent, since no task writes a contract into a map.

### 7. Code and CLI
- Library `angon/contracts/`: `registry.py` (load, validate, graph, `conflicts`; pure), `openapi.py` (`operations`,
  `classify`, show table), `check.py` (git reads, binding and task checks, freeze, state file), `cli.py`.
- Instance entry `.claude/angon/bin/contracts.py` (thin, ADR 0010), shipped by the `tasks` module (no new module:
  `next` and `close` need it anyway). In the checkout: `python3 -m angon contracts ...`.
- Commands: `list`, `show <id> [--path PREFIX] [--task NNNN]`, `who-consumes <id>`, `diff <id> [--task NNNN]`,
  `check [--task NNNN]`. `list`, `show`, `who-consumes`, `diff` and binding `check` go in the rendered permission
  allowlist (read-only); `check --task` runs project commands and stays on ask.
- `scripts/angon.py` `load_config` calls `angon.contracts.registry.validate` after
  `sys.path.insert(0, TOOLING_ROOT)` (the ADR 0010 name clash).
- Stdlib only. YAML is not parsed: a YAML spec is registered as `file`.

## Consequences
- Easier: the gate, the drift alert and the close check are hash comparisons over files projects already commit;
  agents read shapes with one command instead of another repo's code; planned contracts have one place.
- Harder: every `done` now goes through `close`; skills, `tasks/claude.md` and the golden `tasks_cli.json` change.
  `close` runs project commands (`generate`, `codegen`) and can be slow or need the repo's toolchain; `--skip`
  is the documented way out. `next` proposes less parallel work: a forgotten `in_progress` task blocks its repo.
- Documented limits: base refs are local (stale without fresh-main); no directory contracts (the playground's
  vendored package is not registered; its edge is already covered by the llm-gateway contract); narrative contracts
  neither gate nor check; classification is minimal.
- Revisit when: a project needs directory contracts or YAML specs; a non-byte copy (transformed) appears; M5
  `parallel: "worktree"` lands (the busy-repo rule then counts worktrees).

Per-task impact:
- #0078: `contracts` key + validation (all findings), fixture registry `items` (+ worker none), library
  `registry.py` with graph and `conflicts`; no schema bump, CHANGELOG + register entry; `load_config` hook-up.
- #0079: `contracts.py` entry + `list`/`show [--path] [--task]`/`who-consumes`; allowlist; `docs/features/contracts.md`.
- #0080: binding check + `check --task` table + `write_state`; statuses ok/drift/missing/pending.
- #0081: `openapi.classify` with request/response reachability; `diff <id> [--task]` (no `--against consumer`).
- #0082: `task.json` keys `contract`, `contract_ref` (+ `close_skipped`), batch/new/update flags, implied
  `depends_on`, validation; freeze function (called by close in #0084).
- #0083: busy repos of `in_progress` tasks, contract conflicts, `held` reasons; after #0076's readiness function.
- #0084: `tasks.py close` with `--additive`/`--skip`; `update --status done` removed; skills switch to close;
  freeze on close of a contract task; keep `write_roadmap_html` out of the close path or cheap.
- #0085: briefs carry frozen path + `show`; F12(1) list replaced; map skill narrative-only; F10 regression test;
  barrier for one task spanning provider and consumer.
- #0086: session-status line + HUD section from the state file; stale by base shas.
- #0087: discover proposes `openapi` contracts (same-hash copies, `generate` from CI/`--check` scripts, `codegen`
  from `package.json`); playground copy: 3 OpenAPI + corpus `file` report ok, a broken copy reports drift.
