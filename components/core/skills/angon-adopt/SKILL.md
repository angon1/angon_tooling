---
name: angon-adopt
description: Adopt an existing project — repos that already have code but no angon config — by scanning each repo (stack, commands, docs, existing Claude files, conventions inferred from git history, DB), writing notes/project_scan.md with proposed tooling, then the angon-init draft, apply and render. Use when the user runs /angon-adopt, or when angon-init dispatches here.
argument-hint: "[path to an existing description file]"
---

# angon-adopt

Bring angon tooling into a project whose repos already exist. Arguments: `$ARGUMENTS`
The tooling source is `angon_tooling/` in project_dir (it holds `scripts/angon.py`).
**Never modify anything inside the repos.** This skill only reads them.

## 1. Deterministic scan
Run `python3 angon_tooling/scripts/angon.py discover --deep`. Per repo with code it reports:
- `tech` and `suggested_stacks`;
- `deep.commits`: the commit-message pattern of the last 50 subjects (`dominant`, `proposed_commit_format`,
  examples);
- `deep.branches`: the base branch, branch prefixes (e.g. `feature`, `bugfix`) with counts, examples;
- `deep.commands`: where commands are declared (CI workflows, Make targets, npm scripts, pyproject tools);
- `spec`: a spec-driven setup (`openspec`: its capabilities, active changes, a store; `speckit`: features,
  constitution) — report only, the repo keeps its own flow;
- `deep.docs`, `deep.claude_files` (existing CLAUDE.md/.claude/AGENTS.md — report only), `db`
  (migrations dirs, DB services in compose), `deep.size`;
- `claude_warning` (only when present): the repo's `.claude/settings.json`, `.mcp.json` or `.claude/agents/`,
  which do not apply under angon, with where each goes: show the line as a finding;
- `subprojects` (a monorepo: `backend/`, `frontend/`, `apps/web`, … with their own manifests; a first-level dir
  without one is looked into one level deeper): the stack per subproject, and `deep.commands.subprojects` their
  commands. With 2 or more, `parts` proposes each as a **part** (ADR 0026): a `repos[]` entry of its own with
  `name` (`<repo>-<dir>`), `path` (`<repo>/<dir>`), `tech`, `suggested_stacks` and a guessed `test_command`
  that runs in the part's dir. A part gets its own specialist, path rule, test/lint command and contracts;
  parts of one git repo work one task at a time (v1). The repo itself is then **not** an entry: repo paths
  must not nest. `root_manifest: true` means the root has a manifest too (a workspace `package.json`, a root
  `pyproject.toml`): report that root files (CI, compose, the workspace manifest) belong to no part. A part
  may be no service at all (`docs/`, `scripts/` with a manifest): ask the user to confirm or drop each part.
  A part without a `test_command` is a finding to report. With fewer than 2 subprojects the repo stays one
  entry.
- `deep.env`: how the repo keeps its config — file names only, never contents. It reports `.env.example`,
  whether git ignores `.env`, other files (`.envrc`, …), compose `env_file:` entries, and
  `matches_default`.

If `$ARGUMENTS` names a description file, or `description_candidates` lists one, read it too: it outranks
inference for roles and intent.

`project_claude_files` lists the user's own project_dir `CLAUDE.md` (one render did not write). Read it yourself:
render will back it up to `notes/angon_backup/` and replace it, so its rules are lost unless they move.

Across repos it also reports a **proposed contract registry** (ADR 0013), top-level keys, absent when
nothing was found:
- `contracts`: files with the same committed bytes in several repos, in the config's `contracts` shape.
  An OpenAPI JSON is `openapi`, any other `.json` copy is `file`. The provider is the repo whose CI
  generates the file (`generate`, its `--check` flag dropped), else the repo that added it first.
  Consumers hold the copies; `codegen` is the package.json script that names the copy;
- `contracts_skipped`: same-hash groups left out, with the reason (same path in every repo, not `.json`,
  several copies in one repo, provider unclear). A vendored package shows up here, not as a contract.

## 2. Per-repo reading — delegated
Launch **one general-purpose subagent per repo with code, in parallel** (a single message with several Agent
calls). This keeps your own context small. Give each the repo path, its `deep` JSON, and this brief:
> Read only what you need, never the whole repo, and change nothing. Return at most 25 lines:
> 1. one-line description of the repo's purpose;
> 2. exact test / lint / build / run commands (from the CI workflow steps, Make targets, package scripts —
>    quote the source file);
> 3. stack details the markers missed (framework versions, DB/ORM, migrations tool);
> 4. conventions visible in the code or docs (layout, naming, error handling, API prefix);
> 5. existing CLAUDE.md / .claude / AGENTS.md: a 3-line summary and any rule that would **conflict** with a
>    coordinator that delegates per repo, plans in tasks/ and never commits without being asked. That repo
>    file also loads when an agent touches the repo, so conflicts matter;
> 6. DB: engine, where models and migrations live, how migrations run;
> 7. anything surprising (generated code, vendored dirs, submodules, very large files).

For a single small repo (`tracked_files` < 200) you may read it yourself instead.

## 3. Write `notes/project_scan.md`
- **Findings per repo**: description, stack, commands (with the source), docs, conventions, existing Claude
  files and conflicts, DB, size.
- **Inferred conventions** (one table): base branch, branch naming (from `branches.prefixes`), commit
  format (from `commits.proposed_commit_format`, with 2 real examples), task types (from the branch prefixes;
  default feature | bugfix | hotfix | analysis).
- **Env model per repo** (from `deep.env`):
  - `matches_default` → the angon default: a gitignored `.env` from `.env.example`;
  - a repo with its own convention (direnv `.envrc`, a secret manager) keeps it: propose a repo rule that
    describes it. Never move a repo to `.env` unasked;
  - `.env` not ignored → flag it (values could get committed).
- **Remote resources** found in docs or config (QA/staging databases, external APIs): propose `system_env`
  keys and remote `databases` entries, with variable NAMES only.
- **Proposed tooling:** repo aliases (the short name of the repo's specialist agent and its rule file), the
  monorepo parts (one row each: name, path, stack, test command; keep or drop), stacks per repo, extra per-repo rules derived from the findings, `spec` per repo, `system_env`, and the detected
  conventions. The packages were chosen at install time: propose `+databases` (a database was found; connection
  data as env var names only) or `+openspec` (an OpenSpec repo whose tasks should run as OpenSpec changes) only
  when the draft's `packages` lack them.
- **Proposed contract registry** (only when `contracts` was reported; it tells the agents which repo owns a
  shared file and which repos copy it): one table, one row per contract
  (id, type, provider + source, consumers + copy, generate, codegen). Show `contracts_skipped` in one line
  per group. Ids are suggestions: rename them to something short (`api`, `corpus`). Mark the rows the scan
  could not settle (a provider picked by age, a `file` contract that may be a test fixture) as questions.
- **Your project CLAUDE.md** (only when `project_claude_files` lists it): its rules in a short list, each marked
  keep (moves to `CLAUDE.local.md`, which loads next to the generated CLAUDE.md), covered (angon already says
  it) or conflict (with the reason). Propose writing the kept ones to `CLAUDE.local.md`.
- **Questions:** only what could not be inferred, each with a proposed answer and half a sentence on what the
  answer decides (as for the aliases above).

Show the user the path and a short summary, and ask for approval or corrections, in one message.

## 4. Init
After approval, write the approved facts into `notes/angon.config.draft.json`: the project description, per repo
the description, alias, stacks, test and lint commands, `spec` and rules, the conventions and `system_env`, and
the package additions the user accepted. With the user's yes to the kept CLAUDE.md rules, write them to
`CLAUDE.local.md` in project_dir (append when it exists). Facts first: without them init-step reports `adopt`
again. Then read
`.claude/skills/angon-init/SKILL.md` and continue at its step 2 with `notes/project_scan.md` as the source;
init-step must now say `init` or `complete`. The code index is built in any case (`code_index.py build`, no
tokens). In the final report, offer `/angon-update-project-map` after the restart: it writes `docs/project-map.md`,
the product, request flow and local run every session loads (costs some tokens).

The `contracts` key goes into the config only as the user confirmed it (rows kept, ids renamed, corrections
applied); never write the proposal unconfirmed. Without their ok on the registry, leave the key out. After
render, run `.claude/angon/bin/contracts.py check`: every consumer should be `ok`; show any other status.
