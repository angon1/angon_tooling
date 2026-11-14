## Git guard
A hook enforces the git rules. It blocks:
- `gh pr merge`;
- `git merge` while the base branch is checked out;
- pushes that update or delete the base branch, or whose target it cannot resolve (trunk repos: only force-pushes and deletions of it);
- commit messages with a Claude/Anthropic `Co-Authored-By` trailer (unless `git_guard.hide_attribution` is false).

Commits carry no AI attribution unless `git_guard.hide_attribution` is false. If the guard blocks something the user explicitly wants, tell them and let
them run it themselves (`! <command>`). Don't work around it.
