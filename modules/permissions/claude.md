## Permissions
Some commands run without a prompt (generated into `.claude/settings.json`):
- read-only git per repo (`git -C <repo> status|diff|log|show|branch|rev-parse ...`);
- `python3 .claude/angon/bin/tasks.py ...`;
- each repo's test command.

Each repo's git level (column `git` in the Repos table) is enforced by rules, in every permission mode:
- `git -C <repo> commit|add` run freely at `commit` and `push`; at `ask` a commit always prompts;
- `git -C <repo> push` runs freely only at `push`, otherwise it prompts;
- the cwd forms (`git commit`, `git add`, `git push`) are never allowed, only asked when the strictest level of all
  repos asks: use `git -C <repo> ...`; `gh pr create` follows the strictest level.

Everything else asks as usual. Extra rules go in `permissions.allow` / `permissions.ask` / `permissions.deny` in
`.claude/angon.config.json`, followed by a re-render.
