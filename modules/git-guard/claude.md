## Git guard
A hook enforces the git rules. It blocks:
- `gh pr merge`;
- commands that move the local base branch (merge, pull of another branch, rebase, cherry-pick, commit, reset to
  another commit on it; `branch -f`, `update-ref`, `checkout -B` naming it), also after a switch earlier in the
  same line; syncing it with its upstream is allowed, and trunk repos are exempt. A blocked `reset` goes to the
  user: show them the commands it lists;
- pushes that update or delete the base branch, or whose target it cannot resolve (trunk repos: only force-pushes and deletions of it);
- commit messages with a Claude/Anthropic `Co-Authored-By` trailer (unless `git_guard.hide_attribution` is false).

Commits carry no AI attribution unless `git_guard.hide_attribution` is false. If the guard blocks something the user explicitly wants, tell them and let
them run it themselves (`! <command>`). Don't work around it.
