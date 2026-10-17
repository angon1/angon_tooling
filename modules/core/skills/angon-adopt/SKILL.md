---
name: angon-adopt
description: Adopt an existing project — repos that already have code but no angon config — by scanning each repo (stack, commands, docs, existing Claude files, conventions inferred from git history, DB), writing notes/project_scan.md with proposed tooling, then the angon-init config and render. Use when the user runs /angon-adopt, or when angon-init dispatches here.
argument-hint: "[path to an existing description file]"
---

# angon-adopt

Bring angon tooling into a project whose repos already exist. Arguments: `$ARGUMENTS`
The tooling source is `angon_tooling/` in project_dir (it holds `scripts/angon.py`).
**Never modify anything inside the repos.** This skill only reads them.

## 1. Deterministic scan
Run `python3 angon_tooling/scripts/angon.py discover --deep`. Per repo with code it reports:
- `stack` and `suggested_profiles`;
- `deep.commits`: the commit-message pattern of the last 50 subjects (`dominant`, `proposed_commit_format`,
  examples);
- `deep.branches`: the base branch, branch prefixes (e.g. `feature`, `bugfix`) with counts, examples;
- `deep.commands`: where commands are declared (CI workflows, Make targets, npm scripts, pyproject tools);
- `spec`: a spec-driven setup (`openspec`: its capabilities, active changes, a store; `speckit`: features,
  constitution) — report only, the repo keeps its own flow;
- `deep.docs`, `deep.claude_files` (existing CLAUDE.md/.claude/AGENTS.md — report only), `deep.db`
  (migrations dirs, DB services in compose), `deep.size`;
- `subprojects` (a monorepo: `backend/`, `frontend/`, … with their own manifests): the stack per subproject.
  `stack` and `suggested_profiles` already include them, and `deep.commands.subprojects` lists their
  commands. The repo gets one specialist with the profiles of all its subprojects. Its test command runs
  each subproject's tests in its own dir (e.g. `cd backend && uv run pytest && cd ../frontend && npm test`).
  A subproject without a test script is a finding to report.
- `deep.env`: how the repo keeps its config — file names only, never contents. It reports `.env.example`,
  whether git ignores `.env`, other files (`.envrc`, …), compose `env_file:` entries, and
  `matches_default`.

If `$ARGUMENTS` names a description file, or `description_candidates` lists one, read it too: it outranks
inference for roles and intent.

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
- **Proposed tooling:** modules (default all; `db` if a database was found — remind that it needs the `env`
  module and connection data as env var names only), repo aliases, profiles per repo, specialists, extra
  per-repo rules derived from the findings, the models, `spec` per repo (and the `openspec` module for an
  OpenSpec repo, if the team wants tasks to run as OpenSpec changes).
- **First maps:** worth running now? Based on size: small repos yes; large ones (thousands of files) — say
  what it would cost and let the user choose.
- **Questions:** only what could not be inferred, each with a proposed answer.

Show the user the path and a short summary, and ask for approval or corrections, in one message.

## 4. Init
After approval, read `.claude/skills/angon-init/SKILL.md` and follow its **Mode: init**, using
`notes/project_scan.md` as the description file: steps 1–3 then become a confirmation of the scan (ask only
what is still open), the config uses the approved conventions, and step 6 runs the first maps
(`/angon-update-repo-map all`, then `/angon-update-project-map`) if the user agreed — these skills exist only
after a restart, so offer them in the final report.
