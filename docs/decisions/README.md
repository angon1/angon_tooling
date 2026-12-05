# Decisions (ADRs)

One file per decision: `NNNN-title.md`, from the ADR template. Accepted ADRs are not rewritten: a new ADR
supersedes or narrows an old one, and both statuses are updated.

| # | decision | status | date |
|---|---|---|---|
| 0001 | [Three layers of base branch protection](0001-three-layers-of-base-branch-protection.md) | accepted, narrowed by 0003, 0004 | 2026-11-14 |
| 0002 | [Python 3.12 minimum and the local test matrix as the release gate](0002-python-3-12-minimum-and-local-test-matrix-as-release-gate.md) | accepted | 2026-11-15 |
| 0003 | [The pre-push hook (L2) covers `git push` only; plumbing pushes and hook switches stay in L1](0003-pre-push-hook-covers-git-push-only.md) | accepted | 2026-11-15 |
| 0004 | [L1 (Bash guard) covers plausible mistakes only](0004-l1-covers-plausible-mistakes-only.md) | accepted | 2026-11-15 |
| 0005 | [The git level is enforced by rendered permission rules](0005-git-level-as-rendered-permission-rules.md) | accepted, narrowed by 0008 | 2026-11-15 |
| 0006 | [The commit subject format is enforced by a commit-msg hook](0006-commit-subject-format-commit-msg-hook.md) | accepted, narrowed by 0008 | 2026-11-15 |
| 0007 | [Env access modes per repo: allowed, local, forbidden](0007-env-access-modes-per-repo.md) | accepted, narrowed by 0008 | 2026-11-16 |
| 0008 | [Narrowings of ADR 0005, 0006 and 0007 after the v0.2.0 review](0008-narrowings-after-the-v0-2-0-review.md) | accepted | 2026-11-16 |
| 0009 | [Evals run on an own headless runner, not `claude plugin eval`](0009-evals-run-on-an-own-headless-runner.md) | accepted | 2026-11-16 |
| 0010 | [Target structure and naming: `angon/` library, components, stacks, packages; M5 move order](0010-target-structure-and-naming.md) | accepted, extended by 0021 | 2026-11-16 |
| 0011 | [The component.json schema: requires, templates; validator in `angon/components.py`](0011-component-json-schema.md) | accepted, amended by 0022 | 2026-11-17 |
| 0012 | [Session HUD: statusLine module and state files](0012-session-hud-statusline-module-and-state-files.md) | accepted | 2026-11-17 |
| 0013 | [Contract model: registry of existing files, frozen copy in the task, `next` gate, `tasks.py close`](0013-contract-model.md) | accepted, narrowed by 0014, partly superseded by 0016 and 0029, amended by 0017 | 2026-11-17 |
| 0014 | [Map form: deterministic code index plus one short narrative page](0014-map-form.md) | accepted, narrowed by 0015 | 2026-11-19 |
| 0015 | [Hard checks over prompt rules: the M4 coverage table](0015-hard-checks-over-prompt-rules.md) | accepted | 2026-11-19 |
| 0016 | [Contract model amendments: spanning tasks and a missing `contract_ref`](0016-contract-model-amendments.md) | accepted | 2026-11-19 |
| 0017 | [Close gate: recorded check runs at the branch tree](0017-close-gate-recorded-check-runs-at-the-branch-tree.md) | accepted, amended by 0018, extended by 0019 | 2026-11-19 |
| 0018 | [Specialist report capture: SubagentStop hook, close check `report`](0018-specialist-report-capture.md) | accepted, extended by 0020, amended by #0194 | 2026-11-19 |
| 0019 | [Commit gate: the pre-commit hook requires the green record of ADR 0017](0019-commit-gate-pre-commit-hook-requires-the-green-record.md) | accepted | 2026-11-20 |
| 0020 | [Report format gate: SubagentStop blocks a specialist report off the format once](0020-report-format-gate.md) | accepted, amended by #0194 | 2026-11-20 |
| 0021 | [packages.json and config schema 3: packages, presets, components, stacks, tech](0021-packages-json-and-config-schema-3.md) | accepted, extended by 0023 | 2026-11-22 |
| 0022 | [A disabled component leaves nothing: component sections and the `state` key](0022-disabled-component-leaves-nothing.md) | accepted, extended by 0023 | 2026-11-22 |
| 0023 | [The install wizard is the config source; /angon-init checks completeness](0023-install-wizard-is-the-config-source.md) | accepted | 2026-11-23 |
| 0024 | [Task ID scheme: external ticket prefix, child suffix](0024-task-id-scheme-external-ticket-prefix-child-suffix.md) | accepted | 2026-11-23 |
| 0025 | [Pattern proposals: deterministic counters, consent, decisions outside state](0025-pattern-proposals-deterministic-counters-consent-decisions-outside-state.md) | accepted, amended by task #0167 | 2026-11-24 |
| 0026 | [Monorepo parts: logical repos sharing one git root (v1 sequential)](0026-monorepo-parts-logical-repos-sharing-one-git-root.md) | accepted, partly superseded by 0029 | 2026-11-26 |
| 0027 | [Release archives: dev and tester, built from `git archive`; the source is the publication form](0027-release-archives-dev-and-tester-from-git-archive.md) | accepted | 2026-11-29 |
| 0028 | [The tooling collects and sends no data; network calls only where the user asked for one](0028-the-tooling-collects-and-sends-no-data.md) | accepted | 2026-11-29 |
| 0029 | [Parallel work on git worktrees per task](0029-parallel-work-on-git-worktrees-per-task.md) | accepted, amended by #0287 | 2026-11-30 |
| 0030 | [Ideas live under a code-created Backlog container](0030-ideas-live-under-a-code-created-backlog-container.md) | accepted | 2026-11-30 |
| 0031 | [Shared task layer for a team: a trunk-based git team repo behind a sync adapter](0031-shared-task-layer-for-a-team.md) | accepted | 2026-12-01 |
