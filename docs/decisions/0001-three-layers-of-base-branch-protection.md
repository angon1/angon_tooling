# 0001 — Three layers of base branch protection

- **Status:** accepted; narrowed by [0003](0003-pre-push-hook-covers-git-push-only.md) (L2 covers `git push`
  only; no per-repo opt-out key) and [0004](0004-l1-covers-plausible-mistakes-only.md) (L1 covers plausible
  mistakes only)
- **Date:** 2026-11-14
- **Decided by:** project owner, 2026-11-14, task #0013

## Context
The hard git rule of angon is: changes reach the base branch only through a pull request that a human
merges. Agents never merge and never move the base branch.

In v0.1.0 one mechanism enforces it: `git_guard.py`, a PreToolUse hook that parses the Bash command line.
A probe run against v0.1.0 passed 25 of 25 bypass variants through the guard: 13 known ones (plain
`git push origin feature:main`, `git switch main && git merge x`, `gh api .../merge`, anything inside
`bash -c`) and 12 found in fifteen minutes (`git update-ref`, `git branch -f`, `git push --mirror`,
`xargs gh pr merge`, an alias defined with `-c`, a GraphQL `mergePullRequest`).

A deny list over shell text cannot be completed: a command can be hidden in an interpreter, a script file,
an alias or a variable. Fixing the listed variants is worth doing, and it is not a guarantee.

Constraints:
- the tooling does not write tracked files into project repos;
- server-side branch protection is not available for private repos on the GitHub free plan (checked: 403);
- a repo with `workflow: trunk` works directly on the base branch, so pushing it there is legitimate.

Three classes of action must be covered:
- **A. push** that updates the base ref on the remote;
- **B. local integration** that moves the base branch in the working clone (merge, pull, rebase,
  cherry-pick, reset, `update-ref`, `branch -f`);
- **C. PR merge** through the hosting service (`gh pr merge`, REST, GraphQL).

## Options
1. **Keep one layer: extend the Bash guard with every known variant.** Smallest change. The probe shows the
   list never ends, and the documentation would keep promising more than the code delivers.
2. **Three layers, each with a stated scope** (below). More moving parts, and one of them touches
   `.git/hooks`. Each class of action gets the strongest mechanism that exists for it, and the documentation
   can say exactly what is guaranteed.
3. **Rely on server-side protection only.** The only real boundary, and unavailable on the plan most private
   projects start with.

## Decision
Option 2.

**L1 — Bash guard (PreToolUse hook). Best effort, for every class.**
Gives the agent an immediate, explained refusal. It covers the known variants of A, B and C, recurses into
`sh -c` / `bash -c` / `xargs`, strips `VAR=` prefixes, and blocks the two flags that switch L2 off on a push:
`--no-verify` and `-c core.hooksPath=`. The variants live in one table (command → expected decision → layer)
that is a parametrized test. A new bypass is fixed by adding a row first. L1 is documented as an accident
guard, not a security boundary.

**L2 — git `pre-push` hook in `.git/hooks`. Authoritative for class A.**
Git itself gives the hook the list of refs a push will update, so nothing is parsed and it does not matter
how the push was started (shell, script, alias, another tool). The hook rejects any update or deletion of the
base ref. Rules for installing it:
- render installs it in every repo that takes task branches; a `trunk` repo gets none;
- an existing `pre-push` hook is kept and chained: the angon check runs first, then the original;
- when `core.hooksPath` is set (husky and similar), render does not install and prints a warning;
- a repo can opt out in the config; opting out removes the angon hook and restores the original;
- `.git/hooks` is local and untracked, so the rule "no tooling files in repos" holds.

**L3 — server-side branch protection. Authoritative for A and C where the plan offers it.**
The tooling does not configure it. It checks for it and recommends it (`doctor`, a later milestone). Until
then the documentation states the gap.

Which layer covers what:

| Class | L1 Bash guard | L2 pre-push hook | L3 server |
|---|---|---|---|
| A. push to base | best effort | **authoritative** | authoritative, when available |
| B. local move of base | best effort | not applicable; the result cannot leave the clone because of A | not applicable |
| C. PR merge | best effort, plus `permissions.deny` rules for `gh pr merge` | not applicable | **authoritative, when available** |

Stated limits, to be repeated in the user documentation:
- **Class C has no authoritative layer in a private repo on the free plan.** A merge started from inside an
  interpreter (`python -c "subprocess.run(['gh','pr','merge',...])"`) is not seen by L1.
- **Class B is best effort only.** A moved local base branch is recoverable (`git reset` to the remote ref)
  and cannot be published, because L2 rejects the push.
- L2 protects pushes made from this clone. It does not protect the remote from other clones.

## Consequences
- Easier: a push to the base is stopped regardless of how it is phrased; guard fixes become table rows with a
  named layer; the documentation can state guarantees precisely.
- Harder: render now manages a file in `.git/hooks` and must handle chaining, `core.hooksPath`, opt-out and
  removal. The config gets a per-repo opt-out key, with a migration and a changelog entry.
- Follow-up: `doctor` reports the state of L2 and L3; when the repo goes public, L3 is switched on and
  confirmed.
- Revisit when: Claude Code offers a native, non-bypassable way to deny a class of actions; or the hosting
  plan changes so that L3 is always available.
