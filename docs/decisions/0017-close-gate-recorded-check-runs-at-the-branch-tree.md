# 0017 — Close gate: recorded check runs at the branch tree

- **Status:** accepted; amends [0013](0013-contract-model.md) section 4 (close always gates, also without a
  registry; `generate`/`codegen` run only in repos with a diff). Amended by task #0114: uncommitted work on a task
  branch fails close (`uncommitted`), `test` and `lint` are no longer skippable, an abandoned task is refused; the
  "green first time" metric is not computed yet (deferred M5)
- **Date:** 2026-11-19
- **Decided by:** project owner, 2026-11-19, task #0106

## Context
Before this ADR `tasks.py close` checked contracts only. Whether the tests ran, which command ran, and on which code,
was prose in the memo: agents composed the test command themselves, skipped lint, or reported a green run of an
older commit. Close could not tell. Slow suites (e2e) must not run inside close, and an agent should not re-run the
suite only because it committed after a green run.

## Options
1. Close runs the test and lint commands itself. Slow, needs the right HEAD and a clean tree, and fails on suites
   that cannot run in one Bash call.
2. A separate recorder (`tasks.py test`) runs the configured commands verbatim and records each run; close runs
   nothing and only compares the records with the committed branch. Matching by `head_sha` forces a re-run after
   every final commit; matching by the **tree** of the working tree at run time accepts "test, then commit".
3. Keep the prose rule.

## Decision
Option 2, matched by tree.
- **Record.** `tasks.py test <id> [--repo R] [--check NAME]` runs `test_command`, `lint_command` (default both) or a
  `repos[].close_checks` entry verbatim in the repo (through envrun when shipped) and appends
  `{repo, check, cmd, head_sha, tree, ok, at, env?}` to `task.json` `test_runs`. `tree` is the tree sha of the working
  tree (HEAD plus uncommitted and untracked, non-ignored files; a temporary index). One line goes under the memo's
  `## Tests`, the output to `logs/test_<alias>_<check>.log`.
  Note (2026-11-29, task #0215): `env` added, only when set: the path in `VIRTUAL_ENV`, else `CONDA_PREFIX` (no
  other env value); the memo line then ends with `` in env `<env>` ``.
- **Diff.** Per task repo: `git diff --name-only <base>...<task branch>` of the local committed refs (uncommitted work
  is not delivered work). No branch ref, no repo dir: no diff. A trunk repo has no reliable diff: its `touched`
  paths under the repo path count.
- **Gate.** For each repo with a diff, close requires the newest record of each required check to be green with a
  tree equal to the committed tree of the task branch (trunk: base). Required: `test` (when `test_command`),
  `lint` (when `lint_command`), each `close_checks` entry whose `paths` globs match a changed path (no `paths`: any
  change). No `test_command` means no test check.
- **Companion paths.** When a changed path is code (not a test path, not `*.md`, not under `docs/`): a repo with a
  test command needs a changed path matching `repos[].test_paths` (default list for Python, JS/TS and Go;
  `[]` turns it off) — check `test-paths`; an `openspec` repo needs an `openspec/` change, a `speckit` repo a
  `specs/` change — check `spec`.
- **Contracts.** The ADR 0013 checks still run with a registry; `generate`/`codegen` only in repos with a diff (also
  `contracts.py check --task`). Without a registry the gate runs alone.
- **Escapes.** `--skip <check> --reason` per check name (`test`, `lint`, `test-paths`, `spec`, `generate`,
  `codegen`, a close_check name), applying in every repo of the task, stored in `close_skipped`; a name that
  matches no row is refused. Containers and abandoned tasks: no gate.

## Consequences
- Close is fast and deterministic: git reads plus the contract commands. The test record is made where the tests run
  (specialists run `tasks.py test` themselves).
- A commit after the run that changes content makes the record stale; a commit of exactly the tested tree does not.
- Limits: a stale local base adds paths to the diff (refresh it with `angon-get-fresh-main.sh`); the trunk gate is
  only as good as `touched`; a long suite still runs inside one Bash call of `tasks.py test` (use
  `run_in_background`, keep e2e as a separate close_check). Config/CI-only changes hit `test-paths`: skip it with a
  reason.
- `test_runs` keeps the history: the "green first time" metric (task #0113) reads it.
