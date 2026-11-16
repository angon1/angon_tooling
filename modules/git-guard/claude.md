## Git guard
A hook enforces the git rules. It blocks:
- PR merges: `gh pr merge` (also via `xargs`, `bash -c`), `gh api` REST or GraphQL merges and server-side writes
  of the base branch ref (`gh pr merge` is also denied by `permissions.deny`);
- commands that move the local base branch (merge, pull of another branch, rebase, cherry-pick, commit, reset to
  another commit on it; `branch -f`, `checkout -B`, `switch -C` naming it), also after a switch earlier in the
  same line; syncing it with its upstream is allowed, and trunk repos are exempt. A blocked `reset` goes to the
  user: show them the commands it lists;
- pushes that update or delete the base branch (trunk repos: only force-pushes and deletions of it);
- switching off the pre-push hook: `--no-verify` or a `core.hooksPath` override on a push that may reach the base,
  any `core.hooksPath` config write, `git send-pack`, `git http-push`;
- `git commit --no-verify` / `-n` (it skips the commit-msg hook below);
- commit messages with a Claude/Anthropic `Co-Authored-By` trailer (unless `git_guard.hide_attribution` is false);
- any git command run from `tasks/` or `notes/` (cwd or `-C`, also through a symlink into a hub repo): run git
  from project_dir as `git -C <repo> ...`.

Render also installs a git `pre-push` hook in every repo with task branches: git itself rejects a push that
updates or deletes the base branch (`angon pre-push: blocked`). Do not work around it; tell the user.
It also installs a `commit-msg` hook there: a subject off the commit format is rejected (`angon commit-msg:
blocked`); fix the subject and commit again.

It looks behind shell keywords, `VAR=` prefixes, wrappers (`env`, `time`, `timeout`, `xargs`, ...), one level of
`sh -c` / `eval` and git aliases. It is an accident guard: spell commands out plainly. What it cannot resolve (a
variable, a substitution) passes (ADR 0004); the pre-push hook still checks a push.

Commits carry no AI attribution unless `git_guard.hide_attribution` is false. If the guard blocks something the user explicitly wants, tell them and let
them run it themselves (`! <command>`). Don't work around it.
