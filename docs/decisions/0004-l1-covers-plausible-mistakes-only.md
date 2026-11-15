# 0004 — L1 (Bash guard) covers plausible mistakes only

- **Status:** accepted
- **Date:** 2026-11-15
- **Decided by:** project owner, 2026-11-15, task #0045 (variant V1 chosen in task #0044)
- **Narrows:** [0001](0001-three-layers-of-base-branch-protection.md) (its L1 section)

## Context
ADR 0001 made L1, the PreToolUse hook on Bash, a best-effort accident guard: "it covers the known variants of
A, B and C" and "a new bypass is fixed by adding a row first". In tasks 0015 and 0016, review rounds added a row,
and the code for it, for every variant they found: heredoc and stdin shells, `trap`, `find -exec`, brace lists,
variable command words, `${…}` words, "may have failed" states after `;`, gh alias files, contents and protection
APIs, `GIT_CONFIG_*` variables. `git_guard.py` grew from about 550 to 1198 lines. About 700 of them serve input an
agent does not type by mistake. A guard that fails open on a crash also gets more crash paths as it grows.

Since ADR 0003, L2 (the pre-push hook) stops a `git push` of the base however the push is written. Class B (local
moves) cannot leave the clone while pushes are stopped. Only class C (PR merge) and the four forms ADR 0003 keeps
in L1 (`send-pack`, `http-push`, `--no-verify`, `core.hooksPath`) depend on L1 alone.

Normal work also hits false positives: `git switch -c x; git commit` on the base, `git fetch origin main && git
merge FETCH_HEAD`, a push with a variable branch name, `--no-verify` on a task-branch push, `bash -c "$CMD"` on the
base.

## Options
1. **Keep L1 as it is (freeze).** No work. The size, the crash paths and the false positives stay.
2. **L1 covers plausible mistakes only.** Literal `git` / `gh` commands, behind a fixed wrapper list and one
   level of literal `sh -c` / `bash -c` / `eval` text, with `cd` / `switch` / `-C` tracked in order in a single
   state. Obfuscated forms become documented limits. About 40% less code, fewer false positives.
3. **Minimal L1.** Only `gh pr merge`, a literal push of the base and a commit or merge on the checked-out base.
   It loses `git switch main && git merge x` and the hook-switch forms ADR 0003 keeps in L1.

## Decision
Option 2.
- L1 blocks the forms an agent plausibly types: groups 1-3 of task 0044 in full (attribution trailer, a push that
  moves the base, a local move of the checked-out base), plus a literal core of the rest: `branch -f/-M/-C`,
  `checkout -B`, `switch -C` naming the base; `gh pr merge`, REST merge and base-ref writes through `gh api`,
  GraphQL merge mutations; `send-pack`, `http-push`, and `--no-verify` or a `core.hooksPath` override on a push
  that may touch the base; any `git config` write of `core.hooksPath`.
- A command L1 cannot read (a variable, a substitution, an unknown wrapper, nesting deeper than one level)
  **passes** L1. A push with an unresolvable target is left to L2. L1 is no longer fail-closed for unreadable
  text.
- A new bypass report is judged first: is it a mistake an agent plausibly makes? Only then does it get an L1
  fix. Otherwise it gets a row with its real layer (`L2`, `L3` or none) and a line in "Known limits of L1".
- Rows that stop being blocked stay in `tests/guard_variants.py` with their real layer.

## Consequences
- Replaces in ADR 0001: "It covers the known variants of A, B and C" now reads "It covers the plausible
  mistakes of A, B and C (ADR 0004)", and "A new bypass is fixed by adding a row first" now reads "A new bypass
  gets a row first; it gets an L1 fix only when it is a plausible mistake". The rest of ADR 0001 stands.
- ADR 0003 stands: its four L1 checks stay. `--no-verify` and `core.hooksPath` on a push are blocked when the push
  may touch the base (a literal task-branch push passes).
- Easier: `git_guard.py` drops from 1198 to about 730 lines, one screen per policy; fewer false positives in
  normal work.
- Harder: class B and class C have more documented gaps (listed in `docs/features/git-guard.md`). Class C in a
  private repo on the free plan still has no authoritative layer.
- Revisit when: an agent is seen making one of the documented-limit forms by accident; or L3 becomes available
  (class C can then shrink further).
