# Backlog

Loose ideas for the tooling. Not planned, not scheduled. An item becomes work only when someone picks it up.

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
