# Backlog

Future work for the tooling. Each item has a status: **idea** (loose, not decided) or **planned** (decided,
not started). An item becomes work only when someone picks it up.

## External task sources: GitHub Issues/Projects, Jira, Azure DevOps (planned, 2026-10-08)
Status: planned, not started; deferred (user, 2026-10-17: not now). When picked up: GitHub first, via `gh`. Goal: tasks come from the team's tracker. The tooling stays light and modular.

**What exists:** `task.json` has `source` (`chat | materials | tracker`) and `external_ref`;
`tasks.py new --external-ref`; `angon-plan-tasks` keeps tracker keys.

**Plan:**
1. **Chosen at init.**
   - `angon-init` / `angon-start` / `angon-adopt` ask: "where do tasks come from?" with the options none /
     GitHub / Jira / Azure DevOps.
   - Config: `"tracker": {"kind": "github" | "jira" | "ado", ...}`, with ids and URLs only. Credentials are
     system env var NAMES (the `env` component model), never values.
2. **One module per tracker** (`tracker-github`, `tracker-jira`, `tracker-ado`), each optional and small.
   - Instructions + a thin stdlib adapter, or the tracker's own CLI/MCP when one exists (`gh` for GitHub;
     the official Atlassian / Azure DevOps MCP servers where available). No SDK dependencies.
   - A shared contract in the `tasks` component, so `tasks.py` never learns tracker specifics:
     `tracker list|show|link|comment|set-status`. Every adapter maps its states to ours
     (planned / in_progress / blocked / done).
3. **Flows:**
   - **import:** a tracker item → `tasks.py new --source tracker --external-ref <key>`. The item's text goes to
     `materials.md`, and `angon-plan-tasks` can decompose an epic into planned tasks linked to child items;
   - **status back:** on start / close, propose updating the item (status, a comment with the branch / PR
     link). Every write asks the user first, like the db `_rw` server;
   - **`angon-next`:** shows tracker items assigned to the user that have no task yet ("3 new items in the
     tracker");
   - **features / ADRs:** an imported story's acceptance criteria feed the feature delta (item above).
4. **Read-only default.** Writing to the tracker is opt-in in the config (`"write": true`), and each write is
   still confirmed.
5. **Tests:** contract tests with a fake adapter; no network in CI.

Open: does GitHub Projects (v2, GraphQL via `gh api`) count as a separate kind from plain Issues, or as one
`github` kind with an optional project number? Do sequential `NNNN` ids need to change once several people
import tasks (see "Several people writing tasks" in the README)?

## Spec-driven repos: what is left after detection + the openspec component (idea, 2026-10-17)
Done 2026-10-17: `discover` reports `spec`, `repos[].spec`, the specialist's spec section and report line,
session-status drift + active changes, and the opt-in `openspec` component (task = change, validate + archive at
close). Scope (user, 2026-10-17): support repos that already use it; the tooling never introduces it.
Left, only when a real project needs it:
- OpenSpec Stores (beta) for a multi-repo project: one store in the docs hub, code repos point at it.
- Spec Kit flow (beyond detect + respect): link `NNNN` ↔ `NNN-feature` in `task.json`.
- `openspec init` puts its skills in `<repo>/.claude/skills/`. The 0005 probe showed that nested skills are
  discovered for the main session but not for subagents, so the specialists depend on `/angon-openspec`,
  not on those skills.

## In-repo config: the repo carries its own angon settings (idea, 2026-10-17)
Status: idea, parked (user, 2026-10-17). Analysis + probe: `tasks/0005_backlog_analysis/analysis.md` (project
dir, not tracked here).
- Probe (Claude Code 2.1.302): a repo's `CLAUDE.md` and path rules load into the coordinator and the
  subagents only after a Read in that repo; its skills are not visible to subagents; its `settings.json`
  (hooks, env, permissions) never applies under the coordinator.
- Probe (Claude Code 2.1.332, task #0183): a repo's `.mcp.json` server is not listed and its `.claude/agents/`
  are not available from project_dir; both load when claude runs inside the repo.
- So: render reads `<repo>/.claude/angon-repo.json` (test/lint, stacks, rules, workflow, spec) and bakes
  it into the agent / rules / allowlist (precedence: project config > repo file > detection). The specialist
  gets an explicit "read these repo files" step; render warns about repo hooks that will not run; a
  `Config read:` line goes in the report. Optional `repos[].isolated` runs the specialist as `claude -p` in
  the repo.

## Map sidecars: generated tables next to the maps (idea, 2026-10-12)
Status: idea. From the playground map reviews (#0089, #0093, #0098).
Mechanical map tables (routes from openapi.json, env names from `.env.example`, symbols by script) generated into
a JSON sidecar plus a rendered MD table, like `docs/db/<db>/schema.md|json`. Checkable, no rot. Needs one
extractor per stack, so it waits until `check_maps.py` shows which tables still rot.

## `/angon-review-maps`: measured map review (idea, 2026-10-12)
Status: idea, opt-in module only. A cold agent answers ~10 realistic developer questions from the maps only,
then verifies in code (HIT / PARTIAL / MISS + where the truth is); a code-only arm next to it catches what the
maps hide (it found a real proxy-limit bug). Costs ~0.5–0.7M tokens per run, so it is never automatic: on
request, or offered at milestone close.

## Team mode leftovers (idea, 2026-12-01)
From task #0266 (ADR 0031), deferred as minor:
- `tasks.py cleanup` could list the set-aside copies under `**/.conflicts/` once read (nothing removes them now).
- A failed clone of a nested `team.path` (`shared/team`) leaves the empty parent dir behind.
- `team init` / `join` with `layout.home` links (`tasks/` in a hub repo): today refused, the content is moved by hand.
