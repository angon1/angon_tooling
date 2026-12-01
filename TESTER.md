# angon_tooling — tester guide

Thank you for testing. This build is a pre-release (beta), MIT licensed (`LICENSE`).

## What to do
- Install it on one real project you work on (README "Installation") and use it for 2-4 weeks in your normal work.
  Let the coordinator plan and delegate; you do not need to learn the commands.
- Note the minutes from download to your first task, and what stopped you on the way.
- Agents log friction with the tooling to `notes/angon_feedback.md` by themselves (this archive turns that on). Add
  your own with `/angon-feedback <what happened>`: blockers, annoyances, and what worked well.
- At the end, or whenever you like, send the export (below). Once is enough; more is welcome.
- Updating: unpack the new `-tester` archive (README "Updating"). The plain archive turns the automatic
  entries off.

## What not to do
- Do not edit `angon_tooling/` (a guard blocks it) and do not fix the tooling for its own sake.
- When something blocks you, a local fix in `angon_local/` or `CLAUDE.local.md` is fine: log it as a feedback entry
  (`→ fixed locally in angon_local/...`). The export counts local changes; that count is one of the things we
  measure.
- Do not post anything you would not show publicly.

## Make and review the export
1. `/angon-feedback export` writes `notes/angon_feedback_export.md`. Nothing is sent.
2. Review it, "Feedback entries" first: the agent wrote them about your project, so they can name paths, clients
   and code fragments. Redact what you would not publish. The other sections are numbers: versions, OS, Python,
   repo count and stack tags, install-to-first-task minutes, counts. No config, repo names, task titles or
   `CLAUDE.local.md` content. Except "Patterns": it names the programs and MCP tools you repeat
   (`mcp__<server>__<tool>`; a server name can name a client or an internal system), so review it too.
3. Fill in "Your answers": a nickname (not your real name), weeks used and roughly how many sessions, minutes to
   your first task, top three pains, blockers, top positives, whether you would keep using it and why, and the
   rules or prompts you added and why. Add your Claude Code version (`claude --version`). Tick the checklist.

## Send it
The feedback repo https://github.com/angon1/angon-beta-feedback is PUBLIC and indexed. Editing an issue keeps the
original body in its edit history, which anyone can read: redact before you post. Only the owner can delete an
issue: if something leaked, comment "please delete" without repeating the data.
- Browser: New issue → "Beta feedback", paste each section into its field.
- Terminal (you run it; angon never does):
  ```bash
  gh issue create --repo angon1/angon-beta-feedback --title "[beta] <nickname>" --body-file notes/angon_feedback_export.md
  ```
- Or a pull request that adds the file as `exports/<nickname>-<YYYY-MM-DD>.md`, e.g. when it is over GitHub's
  issue limit of 65,536 characters.

One problem mid-beta (a blocker, say) need not wait for the export: New issue → "Beta: problem", same
redaction rules.

Something you cannot post publicly at all: the repo's Security tab → "Report a vulnerability" if it is enabled,
otherwise ask the owner for another channel.

## Network
angon sends no data to us or to any third party: no telemetry, and `/angon-feedback export` only writes a local
file. Its outbound calls all go to services you configured, with your own credentials:

| call | when | target |
|---|---|---|
| `git push`, `gh pr create` | git level `push` only | your remote |
| `git fetch --prune` | `angon-get-fresh-main.sh` (`make fresh-main`) | your remote |
| `gh pr list` | in the background, for the HUD and the session status | GitHub, read-only |
| `gh pr view` | `tasks.py pr-state`, `prchecks` | GitHub, read-only |
| `git ls-remote`, `git clone` | the setup script `setup_<project>.sh` | the remotes in your config (with `team`, also `team.remote`) |
| `git clone` | render with `team`, `tasks.py team init` or `join`, once, when the team repo is not cloned yet | your team remote (`team.remote`) |
| `git fetch`, `git push` | `tasks.py sync`, `team init` / `join`, and with `team` the sync points (session start, `next`, close, handoff) and the claim and create transactions | your team remote (`team.remote`) |
| `gh release download`, else `curl` | a setup script made from a release archive | the angon_tooling release |
| TCP connect, DNS lookup | component `db`: is the database port open | your database (from your env) |
| `curl` health probe | `make status` (component `ops`) | your local services |

The HUD's usage numbers come from Claude Code's status line input, not from a request. Claude Code itself sends
your conversation context to Anthropic, as always; that is outside angon. In the source repo,
`tests/test_network_allowlist.py` pins every network import and every program angon starts.

## Check it yourself
```bash
grep -rnE "urllib|socket|requests|curl" angon_tooling/angon angon_tooling/components
```
Expected hits: `angon/db/mcp.py` (`urllib.parse` reads the database URL, `socket` checks its port),
`angon/config/setup_template.sh` (the release download in the table), and words in rule and skill text (examples,
a stop list, the ops health probe). Nothing else.
