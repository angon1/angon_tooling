# 0005 — The git level is enforced by rendered permission rules

- **Status:** accepted; narrowed by [0008](0008-narrowings-after-the-v0-2-0-review.md) (cwd forms `git commit|add|push` are never `allow` rules)
- **Date:** 2026-11-15
- **Decided by:** project owner, 2026-11-15, task #0023
- **Relates to:** [0001](0001-three-layers-of-base-branch-protection.md), [0004](0004-l1-covers-plausible-mistakes-only.md) (supersedes none)

## Context
Each repo has a git level (`repos[].git`): `ask` (the user is asked before every commit and push), `commit`
(commits on the task branch freely, push and PR are asked every time) or `push` (commit, push the task branch and
open its PR freely). Until now the level was only text in `CLAUDE.md`, the specialist prompts and the repo rule
files. Nothing stopped an agent that forgot it, and in auto or bypass mode a `git push` ran without a prompt.

Claude Code permission rules already do what is needed (verified in its docs): `deny` > `ask` > `allow`, and an
`ask` rule wins over a more specific `allow`; `ask` and `deny` are checked per subcommand of a compound line
(subshells included) and past common wrappers (`timeout`, `nice`, `nohup`, `xargs`, ...) and `VAR=` prefixes; an
`ask` rule prompts in default, acceptEdits, auto and bypassPermissions mode (dontAsk mode denies it).

## Options
1. **Keep the level as text.** No work; nothing enforces it.
2. **A guard hook that reads the level** (git-guard L1 grows a policy per repo and a grant command). More parser
   code in the guard, against ADR 0004.
3. **Render the level as permission rules** in `.claude/settings.json` (permissions module). No new code at run
   time; Claude Code itself asks.

## Decision
Option 3. Render (`scripts/angon.py` `git_level_rules`, called by `dynamic_settings` when the permissions module
is on) writes, per repo path `p` as configured:

| level | `git -C p commit`, `git -C p add` | `git -C p push`, `gh pr create` |
|---|---|---|
| ask | commit: ask (add: no rule) | ask |
| commit | allow | ask |
| push | allow | allow |

- Each rule comes in both forms, `Bash(cmd)` and `Bash(cmd *)`.
- The cwd forms (`git commit`, `git add`, `git push`, `gh pr create`) cannot name a repo, so they take the
  strictest level among all repos. In a single-repo project this is exact.
- No rules for absolute `-C` paths and no `gh -R` rules: paths stay literal, as configured.
- The default level becomes `commit` (was `ask`).
- `permissions.ask` in the config is passed through, like `allow` and `deny`.

## Consequences
- The level holds in every permission mode, also for subagents; in `claude -p` without an approver an asked
  command is denied.
- Repos without an explicit `git` key move from `ask` to `commit`.
- Known limits: `cd <repo> && git push` in a multi-repo project follows the strictest level; absolute or `./`
  paths after `-C`, and wrappers Claude Code does not strip (`npx`, `docker exec`, `direnv exec`), are not
  matched and fall back to the normal prompt rules of the mode.
- The git-guard (ADR 0001, 0004) is unchanged: it still blocks base-branch moves and PR merges at every level.
- Without the permissions module the level is text only again.
- Revisit when: Claude Code rules can match a git command per working directory, or an agent is seen working
  around the rules by accident.
