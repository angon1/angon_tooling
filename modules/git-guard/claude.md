## Git guard
A hook enforces the git rules. It blocks:
- PR merges in any form: `gh pr merge` (also via a gh alias, `xargs`, `bash -c`), `gh api` REST or GraphQL
  merges and server-side writes of the base branch (`gh pr merge` is also denied by `permissions.deny`);
- commands that move the local base branch (merge, pull of another branch, rebase, cherry-pick, commit, reset to
  another commit on it; `branch -f`, `update-ref`, `checkout -B` naming it), also after a switch earlier in the
  same line; syncing it with its upstream is allowed, and trunk repos are exempt. A blocked `reset` goes to the
  user: show them the commands it lists;
- pushes that update or delete the base branch, or whose target it cannot resolve (trunk repos: only force-pushes and deletions of it);
- switching off the pre-push hook: `git push --no-verify`, a `core.hooksPath` override or write, `git send-pack`;
- in a repo on the base branch, a command it cannot read (`bash -c "$CMD"`, `eval "$X"`, `$(...) merge x`);
- commit messages with a Claude/Anthropic `Co-Authored-By` trailer (unless `git_guard.hide_attribution` is false).

Render also installs a git `pre-push` hook in every repo with task branches: git itself rejects a push that
updates or deletes the base branch (`angon pre-push: blocked`). Do not work around it; tell the user.

It looks behind shell keywords, `VAR=` prefixes, wrappers (`env`, `time`, `timeout`, `xargs`, ...), `sh -c`, `eval`
and git aliases: spell commands out plainly.

Commits carry no AI attribution unless `git_guard.hide_attribution` is false. If the guard blocks something the user explicitly wants, tell them and let
them run it themselves (`! <command>`). Don't work around it.
