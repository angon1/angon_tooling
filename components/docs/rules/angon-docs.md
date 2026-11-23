---
paths:
  - "**/docs/decisions/**"
  - "**/docs/features/**"
  - "**/docs/architecture.md"
  - "docs/project/**"
---

# Versioned docs
Where docs live and the rule on user quotes and secrets: "Project docs" in CLAUDE.md. Generated files and
the maps follow "Changing the tooling" in CLAUDE.md (it lists them): never edit them by hand.

- **One repo's `docs/`:** `README.md` (what is documented where), `architecture.md` (modules, data flow, key
  decisions), `decisions/` (ADRs `NNNN-title.md` and the index `decisions/README.md`). Project-wide docs
  (architecture overview, cross-repo ADRs, roadmap, how we work, conventions) go to the hub.
- **ADRs:**
  - Start from `.claude/angon/templates/docs/adr.md`: Status, Date, Context, Options, Decision,
    Consequences.
  - Add every ADR to the index of its `decisions/`. Supersede an ADR with a new one; never rewrite an
    accepted one.
- **When a decision needs an ADR** (it is hard to reverse, or the team will ask "why is it like this?"):
  - a new technology, framework, library with wide reach, or external service;
  - structure: a new service/module, a moved boundary or responsibility between repos;
  - data model or storage choice, a migration strategy;
  - a cross-service contract or protocol (sync/async, versioning, auth between services);
  - security, auth, privacy or deployment approach;
  - reversing or narrowing an earlier ADR (a new ADR supersedes it).

  Not for naming, local refactors or choices inside one function: those go to the task's `decisions.md`
  only. When unsure, propose the ADR and let the user decide.
- **ADR flow inside a task:**
  - the plan names each ADR candidate (`ADR: <title> → <repo> | hub`);
  - the ADR is written with status `proposed` together with the plan, and becomes `accepted` when the user
    approves the plan (an accepted proposal);
  - it is committed in the same task as the code it explains. A hub ADR adds the hub repo to the task's
    repos;
  - the same task links it under "Key decisions" in that repo's `architecture.md` (the hub's overview for a
    hub ADR).
- **Features** (what the system does now, versioned next to the code):
  - `<repo>/docs/features/<capability>.md` from `.claude/angon/templates/docs/feature.md`: per requirement
    `### Requirement: <name>` (one SHALL/MUST sentence, refs to ADRs and `task #NNNN`) and its
    `#### Scenario: <name>` (GIVEN / WHEN / THEN). The index `docs/features/README.md` has one line per
    capability (template `features-README.md`). A capability that spans repos goes to the hub's
    `docs/project/features/`. The format is OpenSpec's, so it can move to `openspec/specs/` later.
  - A repo with specs of its own (`· specs:` in the Specialists list) keeps its features there; it has no
    `docs/features/`.
  - **Flow:** planning drafts the feature delta (ADDED / MODIFIED / REMOVED requirements with scenarios), and
    each task's acceptance criteria name the scenarios it delivers. The task that delivers a scenario writes
    it into `docs/features/` on its own branch: the files say what is true on that branch, nothing
    "planned".
  - Existing code: no upfront spec writing. `features/` grows with the tasks; a capability is documented
    whole only when the team asks for it (an `analysis` task).
- **Open problems** (optional): known problems accepted for now go to `open-problems.md` in the hub's
  `docs/project/` (template `.claude/angon/templates/docs/open-problems.md`).{{#tasks}} `/angon-next` and
  `/angon-plan-tasks` read it when it exists; a problem with no task is the backlog.{{/tasks}}
- **Missing docs skeleton:** a repo that has no `docs/` yet gets one inside a task, from the templates in
  `.claude/angon/templates/docs/` (`repo-README.md`, `architecture.md`, `decisions-README.md`;
  `features-README.md` when the first feature is written). The hub gets `how-we-work.md` from there too.
