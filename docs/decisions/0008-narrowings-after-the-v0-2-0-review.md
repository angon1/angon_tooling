# 0008 — Narrowings of ADR 0005, 0006 and 0007 after the v0.2.0 review

- **Status:** accepted
- **Date:** 2026-11-16
- **Decided by:** project owner, 2026-11-16, task #0050
- **Narrows:** [0005](0005-git-level-as-rendered-permission-rules.md) (cwd forms),
  [0006](0006-commit-subject-format-commit-msg-hook.md) (subject of a `#` format),
  [0007](0007-env-access-modes-per-repo.md) (glob words, targets the guard does not follow, `.env.local` in
  framework repos)

## Context
A review of the work since v0.1.1 found places where ADRs 0005-0007 promise more, or other, than the code does:
- 0005: the cwd forms `git commit|add|push` were rendered as `allow` rules when the strictest level allowed them.
  They run in any directory, also in a repo that is not in the config and has no pre-push hook, so a single-repo
  project at level `push` let `cd <any repo> && git commit -am x && git push` run without a prompt.
- 0006: "the subject is the first line that is neither empty nor a `#` comment" contradicts the `hash-id` format
  (`#{task_id}: ...`, pattern `^#[0-9]+[: ]`): every commit in such a project was rejected.
- 0007: glob words (added in task #0049 without an ADR) were expanded on the filesystem by the hook: unbounded
  `**` walks, and a glob in a line with `cd` was expanded in the wrong directory. And "a target it cannot place in
  one repo → the strictest mode" is not true for commands that read elsewhere (`find`, `fd`, `xargs`, `env -C`).
- `local` mode opens `<repo>/.env.local`, which Vite and Next.js use for real local secrets.

Accepted ADRs are not rewritten, so the corrections are recorded here.

## Options
1. **Fix the code to match the ADRs everywhere** (follow `find`/`xargs` targets, expand globs safely). Grows the
   guard's shell handling, against ADR 0004.
2. **Narrow the ADRs to what the code does after small fixes**, and list the rest as known limits.

## Decision
Option 2.
- **0005, cwd forms:** `git commit`, `git add`, `git push` without `-C` are only `ask` rules (when the strictest
  level of all repos asks) and never `allow` rules; `allow` is written only for `git -C <repo> ...`.
  `gh pr create` has no `-C` form and keeps following the strictest level, `allow` included.

  | strictest level | cwd `ask` rules | cwd `allow` rules |
  |---|---|---|
  | ask | `git commit`, `git push`, `gh pr create` | — |
  | commit | `git push`, `gh pr create` | — |
  | push | — | `gh pr create` |

- **0006, `#` formats:** when the subject pattern starts with `^#`, the subject is the first non-empty line
  (comment lines are not skipped). Known limit: git runs the hook on the raw message and strips `#` lines
  afterwards, so in editor mode a `#12: x` subject is lost unless `core.commentChar` is changed; use `-m` or `-F`.
- **0007, glob words:** a Bash word with glob characters is judged by its name, never expanded. When its last part
  has a literal character and can match an env file name, it takes the mode of its literal directory prefix; a
  glob in the directory part, or a relative glob word in a line with `cd`, takes the strictest mode. Only
  `allowed` opens it (`local` opens only `.env.local` named literally).
- **0007, placement:** "a target it cannot place → the strictest mode" covers only the listed cases (`cd` in the
  line, Grep/Glob above the repos, an unparseable command, `compose config` outside a repo). A bare env name is
  placed at the cwd (or the `git -C` dir); commands that read elsewhere (`find <dir> -name .env -exec cat`,
  `find . -name .env | xargs cat`, `fd`, `env -C <dir> cat .env`) are not followed. With the default `forbidden`
  they are blocked; with an open project default and a closed repo they pass. Known limit, no code.

## Consequences
- An agent at level `push` that runs `cd <repo> && git push` gets the mode's normal prompt in default mode; the
  skills already say `git -C <repo> ...`. In auto or bypass mode the cwd forms run as before ADR 0005.
- Every known commit format is checked by a hook-level test.
- The env guard does no filesystem walk: a glob costs nothing. Lost case: a glob whose last part has no literal
  character (`cat config/*`) passes even when it would hit `config/prod.env`.
- `local` mode: do not choose it for a repo whose framework already uses `.env.local` for real local secrets
  (Vite, Next.js): the agent would read them; use `forbidden` there.
- Revisit when an agent is seen reading env files through `find`/`xargs` in a mixed-mode project.
