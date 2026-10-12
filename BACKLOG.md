# Backlog

Future work for the tooling. Each item has a status: **idea** (loose, not decided) or **planned** (decided,
not started). An item becomes work only when someone picks it up.

## Feature docs: living functional description (planned, 2026-10-08)
Status: planned, not started. The ADR part (when an ADR is needed, written in the task, checked at close) is
done.

**Gap:** we document where code lives (maps), structure (`architecture.md`), interfaces (`api-contracts.md`)
and decisions (ADRs). Nothing versioned says what the system *does* now: features, business rules,
scenarios. Acceptance criteria die in private task memos.

**Plan** (in the `docs` module, no external tool):
1. **Convention + template.**
   - `<repo>/docs/features/<capability>.md`; a feature that spans repos lives in the hub
     (`docs/project/features/`).
   - Template `templates/docs/feature.md`, per requirement:
     - `### Requirement: <name>` (one sentence, SHALL/MUST);
     - `#### Scenario: <name>` (Given / When / Then);
     - links to ADRs and to `task #NNNN` (no user quotes, as in all tracked docs).
   - `docs/features/README.md` is the index (capability → file, one line each).
   - The format is OpenSpec-compatible on purpose (see the item below), so it can move to `openspec/specs/`.
2. **`angon-plan-tasks` fills the features in the repo** (the planning output, not just the tasks):
   - reads the existing `features/*.md` of the touched repos first;
   - drafts the feature delta as part of the plan (`ADDED` / `MODIFIED` / `REMOVED` requirements +
     scenarios) and shows it next to the task table;
   - the acceptance criteria of the tasks come from those scenarios (each task names the scenarios it
     delivers);
   - planning creates no repo files, so `new-batch` stores the approved delta in the parent's
     `features_delta.md`. The first task that touches the repo writes it into `docs/features/` with the
     status `planned`, on its branch.
3. **`angon-new-task`:**
   - step 4 reads the repo's `features/*.md`;
   - ad-hoc tasks draft their own delta in the plan;
   - close: the scenarios the task delivered change from `planned` to current in `features/*.md`, in the
     same task. A behavior change with no features update is not done.
4. **Specialist report:** "Feature impact: none, or the requirements/scenarios that changed".
5. **`angon-adopt` / brownfield:** no upfront spec writing. `features/` grows with the tasks. Optional: an
   `analysis` task can document one capability when the team needs it.
6. **Tests:** template present, routing entries, render of the docs rule. Update the README docs row.

Open: is a scenario status needed (`planned` vs current), or is "written only at close" simpler? Decide when
it is picked up.

## External task sources: GitHub Issues/Projects, Jira, Azure DevOps (planned, 2026-10-08)
Status: planned, not started. Goal: tasks come from the team's tracker. The tooling stays light and modular.

**What exists:** `task.json` has `source` (`chat | materials | tracker`) and `external_ref`;
`tasks.py new --external-ref`; `angon-plan-tasks` keeps tracker keys.

**Plan:**
1. **Chosen at init.**
   - `angon-init` / `angon-start` / `angon-adopt` ask: "where do tasks come from?" with the options none /
     GitHub / Jira / Azure DevOps.
   - Config: `"tracker": {"kind": "github" | "jira" | "ado", ...}`, with ids and URLs only. Credentials are
     system env var NAMES (the `env` module model), never values.
2. **One module per tracker** (`tracker-github`, `tracker-jira`, `tracker-ado`), each optional and small.
   - Instructions + a thin stdlib adapter, or the tracker's own CLI/MCP when one exists (`gh` for GitHub;
     the official Atlassian / Azure DevOps MCP servers where available). No SDK dependencies.
   - A shared contract in the `tasks` module, so `tasks.py` never learns tracker specifics:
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

## Spec-driven development: OpenSpec / Spec Kit (idea, 2026-10-07)
Status: idea only, not doing it now.

Support spec-driven repos: detect them, respect them, and optionally set OpenSpec up.
Researched 2026-10-07 (OpenSpec v1.14.1, Spec Kit v1.1.1, both move fast).

**Why OpenSpec over Spec Kit:**
- delta-based (`openspec/specs/` = current behavior, `changes/<id>` = proposal, archive merges) and
  brownfield-first;
- a change is only a name, so it maps onto an angon task;
- CLI with `--json` (`new change`, `status`, `instructions`, `validate --strict`, `archive --yes`);
- Stores (beta) cover several repos.

Spec Kit (`.specify/`, `specs/NNN-feature/`, constitution → specify → plan → tasks → implement ⇄ converge)
has its own numbering and task list that compete with `tasks.py`, and no multi-repo story.

**Sketch** (a `specs` module, requires `tasks`; config `"specs": {"framework", "store", "version"}`, per repo
`"spec": "openspec" | "speckit" | "none"`):
1. **Detect** (cheap, first step).
   - `deep_scan` reports `deep.spec`:
     - OpenSpec: `openspec/config.yaml`, `openspec/specs|changes`, `.openspec-store/store.yaml`;
     - Spec Kit: `.specify/`, `.specify/memory/constitution.md`, `specs/NNN-*`.
   - `angon-adopt` records it, `session-status` shows active changes, specialist rules point at the specs.
2. **OpenSpec repo: task = change.**
   - Feature and bugfix tasks: `openspec new change <slug>`; its artifacts replace `implementation_plan.md`.
   - At close: `validate --strict` + `archive --yes`, committed on the task branch.
   - `tasks.py` stays the cross-repo queue; the change's `tasks.md` is the checklist inside one task.
3. **Spec Kit repo:** follow its own flow, link `NNNN` ↔ `NNN-feature` in `task.json`. Never install it.
4. **Brownfield repo with nothing.** `angon-adopt` *proposes* a task:
   - `openspec init --tools claude --profile core`, with telemetry off;
   - `config.yaml` `context` filled from the scan;
   - no upfront specs.
5. **New project.** `angon-start` offers OpenSpec. With several repos and `layout.home`, put an OpenSpec
   store in the docs hub, and point the code repos at it with `store:` / `references:` (once Stores leave beta).

**Constraints / open questions:**
- The tooling never writes into repos: installing OpenSpec is always a normal task (branch, user ok, commit),
  never `render`.
- `openspec init` puts its skills in `<repo>/.claude/skills/`, but the coordinator runs in project_dir.
  Check whether they load there; otherwise wrap the CLI from angon skills.
- Node >= 20.19 dependency. Pin the version in the config.

Sources: github.com/Fission-AI/OpenSpec (docs/existing-projects.md, cli.md, customization.md,
stores-beta/user-guide.md), github.com/github/spec-kit, github.github.io/spec-kit/guides/existing-projects.html.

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
