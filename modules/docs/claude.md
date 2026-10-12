## Project docs (versioned)
Task files are private working notes. What the team should keep goes into versioned docs:
- **Project-wide** (architecture overview, cross-repo ADRs, roadmap, how we work, conventions) → the hub:
  {{docs_hub}}.
- **One area / one repo** → that repo's `docs/`:
  - `README.md` — what is documented where;
  - `architecture.md` — modules, data flow, key decisions;
  - `decisions/` — ADRs (`NNNN-title.md`) and the index `decisions/README.md`.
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
- **No verbatim user quotes, secrets, env values or personal data in tracked docs.** Write
  `Decided by: project owner, <date>, task #<id>`. The quote stays in the task's `decisions.md`.
- **Open problems** (optional): known problems accepted for now go to `open-problems.md` in the hub's
  `docs/project/` (template `.claude/angon/templates/docs/open-problems.md`). `/angon-next` and
  `/angon-plan-tasks` read it when it exists; a problem with no task is the backlog.
- **Missing docs skeleton:** a repo that has no `docs/` yet gets one inside a task, from the templates in
  `.claude/angon/templates/docs/` (`repo-README.md`, `architecture.md`, `decisions-README.md`). The hub gets
  `how-we-work.md` from there too.
- Docs change with the code they describe: the specialist updates its repo's docs in the same task, and
  reports it under "Map impact".
