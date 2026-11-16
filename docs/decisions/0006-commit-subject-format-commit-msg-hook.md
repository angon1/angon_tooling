# 0006 — The commit subject format is enforced by a commit-msg hook

- **Status:** accepted; narrowed by [0008](0008-narrowings-after-the-v0-2-0-review.md) (subject of a format that starts with `#`)
- **Date:** 2026-11-15
- **Decided by:** project owner, 2026-11-15, task #0024
- **Relates to:** [0001](0001-three-layers-of-base-branch-protection.md), [0003](0003-pre-push-hook-covers-git-push-only.md), [0004](0004-l1-covers-plausible-mistakes-only.md) (supersedes none)

## Context
`conventions.commit_format` (default `[{task_id}] {short description}`) was only text in `CLAUDE.md`. Agents
forgot it, and commits with free-form subjects reached task branches. The subject can come from `-m`, `-F`, an
editor, `--amend`, or the most common Claude Code form `-m "$(cat <<'EOF' ... EOF)"`, which the Bash guard (L1)
cannot read (ADR 0004).

## Options
1. **Parse the message in L1** (git_guard.py). Misses heredoc substitutions, editor commits and `--amend`
   without `-m`; grows the shell parser against ADR 0004.
2. **A git `commit-msg` hook**, installed by render next to the pre-push hook (ADR 0003). Git hands the hook the
   final message file: no shell parsing at all.

## Decision
Option 2.
- `modules/git-guard/githooks/commit-msg` (POSIX sh + `grep -E`) is installed by `scripts/angon.py` `git_hooks`
  into every repo that takes task branches, with the same chaining (`commit-msg.angon-orig`), update, uninstall
  and `core.hooksPath` rules as pre-push.
- Render fills in the subject regex and the format (`@SUBJECT_RE@`, `@COMMIT_FORMAT@`): the regex of the
  `COMMIT_PATTERNS` entry whose format equals `conventions.commit_format` (`commit_pattern`). The patterns are
  written as POSIX ERE (`[0-9]`, not `\d`), valid for Python `re` too. A format with no pattern renders an empty
  regex: the hook is installed but checks nothing (it still chains a project hook).
- Subject = the first line of the message that is neither empty nor a `#` comment. Subjects git writes itself
  pass: `Merge `, `Revert "`, `fixup! `, `squash! `, `amend! ` (fixed list, no config key).
- The hook applies to every commit in the repo, the owner's own too. `git commit --no-verify` skips it; L1 blocks
  `git commit --no-verify` / `-n` for the agent, so the bypass stays a human action.
- The Claude co-author trailer check stays in L1.

## Consequences
- The format holds for any way of writing the message, without parsing it in the guard.
- Human commits in the repo are checked too; the way out is `--no-verify`.
- Known limits: trunk repos get no git hooks (as pre-push), so their subjects are not checked; the sequencer
  (`git cherry-pick`, `git revert`) does not run commit-msg (observed with git 2.34), so a picked subject is not
  checked; a repo with `core.hooksPath` gets a warning and no hook; L1 sees only a literal `--no-verify` / `-n`.
- Revisit when: trunk repos need the check, or a custom `commit_format` should get its own pattern.
