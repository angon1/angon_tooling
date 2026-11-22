# 0016 — Contract model amendments: spanning tasks and a missing `contract_ref`

- **Status:** accepted; supersedes parts of [0013](0013-contract-model.md): the last rule of section 3 ("A missing
  `contract_ref` never pairs") and the "base or none" rows of the section 4 table
- **Date:** 2026-11-19
- **Decided by:** project owner, 2026-11-19, task #0103

## Context
The M3 review (task #0005) found two rules of ADR 0013 that work against its own intent:
- Section 4 compares a consumer's copy with the provider's source **on base** even when the same task changes the
  provider. A single task spanning provider and consumer (section 3: "one lane") could never close correctly: the
  refreshed copy failed, a stale copy passed, and a `file` source change had no escape.
- Section 3 lets a missing `contract_ref` never pair. Close treats "none" and `"base"` the same, and planners never
  set `"base"`, so in any project with a registry an ordinary provider task and an unrelated consumer task never ran
  in parallel.

## Options
1. Keep the rules and require a separate contract task for every spanning change, and `"base"` on every task.
   More ceremony for the common case; planners forget `"base"`.
2. Make the checks follow the task: a spanning task is checked against its own branch; a missing ref means base.

## Decision
Option 2.
- **Spanning task.** For contract C whose provider is in the task's repos and that has no `contract_ref.C` (also a
  contract task that lists consumers): every `copy` row expects the provider's `source` on the task's branch. The
  `source` row accepts a change against base (any classification, `file` contracts too) only when **every**
  consumer of C is in the task's repos; a partial span behaves as before (fails; `--additive` for an additive
  change). With `contract_ref.C = "base"` nothing changes: `"base"` claims no change.
- **`next` gate.** A missing `contract_ref.C` counts as `"base"`, except for a task that holds `contract.C` (it
  changes C, so it never pairs on base). Close verifies the claim; a provider change without a contract task is
  refused at close.

## Consequences
- A spanning task closes without a separate contract task; its copies must match its own provider branch.
- Ordinary provider and consumer tasks run in parallel again. If a spanning task without a ref merges first, the
  other task's close (against base at close time) and the binding check catch the stale copy.
- Unchanged from 0013: the new-task barrier (provider specialist first) for a spanning task, `--additive`,
  `--skip`, freezing and the binding check.
