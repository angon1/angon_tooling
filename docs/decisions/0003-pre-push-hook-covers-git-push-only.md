# 0003 — The pre-push hook (L2) covers `git push` only; plumbing pushes and hook switches stay in L1

- **Status:** accepted
- **Date:** 2026-11-15
- **Decided by:** project owner, 2026-11-15, task #0017
- **Narrows:** [0001](0001-three-layers-of-base-branch-protection.md) (its L2 section and two consequences)

## Context
ADR 0001 made the git `pre-push` hook (L2) authoritative for class A (a push that updates the base ref) and
said: "Git itself gives the hook the list of refs a push will update, so nothing is parsed and it does not
matter how the push was started". It also gave every repo a per-repo opt-out key in the config, with a
migration and a changelog entry.

Task 0017 tested the claim before building L2 (git 2.34.1, a throwaway repo with a bare local remote and a
minimal pre-push hook that rejects `refs/heads/main`):

| push form | hook ran | remote base moved |
|---|---|---|
| `git push origin feature/x:main`, also through `bash -c`, a Python `subprocess`, a git alias | yes | no |
| `git push origin --delete main`, `--all`, `--mirror`, `:` (matching), plain `git push` on main | yes | no |
| `git push --no-verify …` | no | **yes** |
| `git -c core.hooksPath=/dev/null push …` | no | **yes** |
| `git send-pack <path> HEAD:refs/heads/main` (also with `--force`) | no | **yes** |

`git send-pack` is plumbing: it talks to the remote directly and never runs `pre-push`. `git http-push` is
plumbing of the same kind (not tested: it needs an HTTP remote). So the claim holds for `git push`, from any
caller, while hooks are enabled. It does not hold for plumbing pushes or for a push that switches hooks off.

L2 also cannot stop a command that deletes or rewrites `.git/hooks/pre-push` itself.

No project has asked for a per-repo opt-out. The escape hatches that exist without a new key: `workflow: trunk`,
disabling the git-guard module, or `core.hooksPath` (render then installs nothing and warns).

## Options
1. **Keep ADR 0001's wording.** Simplest, and it promises a guarantee the experiment disproves.
2. **Narrow L2 to `git push` and keep the bypass forms in L1.** The documentation matches what git does; L1
   keeps four literal checks that are cheap and reliable for the plain spellings.
3. **Make L2 cover plumbing too** (e.g. a wrapper around `git`, or a server-side hook). Not available locally
   without patching git or the PATH, and L3 already is the server-side layer.

## Decision
Option 2.
- **L2 is authoritative for class A pushes made with `git push`** (porcelain, from any caller: shell, script,
  interpreter, alias) while hooks are enabled in the clone.
- **Plumbing pushes (`git send-pack`, `git http-push`) and hook switches (`git push --no-verify`, a
  `core.hooksPath` override or write) stay in L1.** The trim of L1 to its core checks keeps these four.
- **Deleting or overwriting `.git/hooks/pre-push`** is a documented limit of L2. No new guard check.
- **No per-repo opt-out key for now.** Render installs the hook in every repo that takes task branches, and
  removes it (restoring a chained original) when a repo becomes `trunk`, leaves the config, or the git-guard
  module is disabled. A key can be added later, additively, when a project needs one.

## Consequences
- Replaces in ADR 0001: the sentence "it does not matter how the push was started (shell, script, alias,
  another tool)" now reads "for `git push`, it does not matter how it was started"; the L2 install rule "a repo
  can opt out in the config" and the consequence "the config gets a per-repo opt-out key, with a migration and a
  changelog entry" are dropped. The rest of ADR 0001 stands.
- The table of layers in ADR 0001 stays, with this note: class A via plumbing or with hooks switched off is
  covered by L1 only (best effort).
- Easier: no config key, no migration; L2 documentation states exactly the forms it sees.
- Harder: L1 cannot drop its `send-pack` / `http-push` / `--no-verify` / `core.hooksPath` checks.
- Revisit when: git runs `pre-push` for plumbing pushes; a project needs to keep task branches without the
  hook; or L3 becomes available for the project.
