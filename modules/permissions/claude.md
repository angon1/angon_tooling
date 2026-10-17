## Permissions
Some commands run without a prompt (generated into `.claude/settings.json`):
- read-only git per repo (`git -C <repo> status|diff|log|show|branch|rev-parse ...`);
- `python3 .claude/angon/bin/tasks.py ...`;
- each repo's test command.

Everything else asks as usual. Extra rules go in `permissions.allow` / `permissions.deny` in
`.claude/angon.config.json`, followed by a re-render.
