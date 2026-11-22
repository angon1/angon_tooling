---
name: angon-start
description: Start a brand-new project from an idea, when there is no written project description and no repos yet — a short staged interview, a proposed stack and repo structure, notes/project_description.md, local repos, then the angon-init config and render. Use when the user runs /angon-start, or when angon-init dispatches here.
argument-hint: "[one-line idea]"
---

# angon-start

Turn an idea into a written project description, local repos and a rendered tooling instance.
Arguments (an optional one-line idea): `$ARGUMENTS`

The tooling source is `angon_tooling/` in project_dir (it holds `scripts/angon.py`).

## Interview rules
- **2–4 questions per message**, numbered. Never a wall of 20 questions.
- **Propose answers** wherever you can ("I suggest X because Y — ok?"). The user corrects; you do not make
  them write from scratch.
- Skip what earlier answers already settled. Keep a running list of what is decided.
- Record something as the user's decision only with the user's words quoted (verbatim, original language). Your
  proposals that the user accepted are marked "accepted proposal" (quote the acceptance).
- Talk to the user in their language. Everything you write to files is in English (verbatim user quotes excepted).

## 1. Vision
What it is and for whom; the 2–3 core user flows; what "done" looks like for the first version.

## 2. Scope
The MVP features (propose a cut: the smallest version that shows the core flows), what is explicitly out of
scope, users/auth, what data is stored, integrations.

## 3. Constraints
Required or preferred languages and frameworks, the database, the deployment target, CI/hosting (GitHub or
none — no remotes is a fine default), and existing team conventions (e.g. "work requires Poetry", a commit
message format).

## 4. Proposal (your design — the user accepts or edits it)
Present it in one message:
- **Stack** per part, with current versions. Check versions you are unsure of; do not recall them.
- **Repo structure:** mono vs multirepo, a 1–2 line rationale, and one alternative with why not. Names:
  `<project>-<role>` (e.g. `golden-thoughts-api`) with short aliases (`api`).
- **API contract sketch** (method, path, purpose) and the data model, if parts talk to each other.
- **Deployment:** a Dockerfile per app repo + compose; how to run it locally.
- **Tooling:** the angon packages to enable (default: the preset `recommended`; mention `databases` if there is
  a database) and the stacks per repo (list them with `python3 angon_tooling/scripts/angon.py discover`).
Iterate until the user accepts.

## 5. Write `notes/project_description.md`
Fill in `angon_tooling/components/core/templates/project_description.md` (same sections, all placeholders
replaced, the instruction paragraph removed). Show the user the path and a 5-line summary; apply their edits.

## 6. Scaffold
1. Create each repo locally: `git init -b <base branch> <repo-name>` (in project_dir).
2. Create remotes **only if the user explicitly asks** (`gh repo create <name> --private --source <dir>`).
   Never push without an ask.
3. Continue straight into the init path: read `.claude/skills/angon-init/SKILL.md` and follow its
   **Mode: init** with `notes/project_description.md` as the description file. Its questions step asks only
   what the description does not answer.
4. In the final report, after the restart note, offer to plan the first work with
   `/angon-plan-tasks notes/project_description.md` (skeleton + MVP) once Claude has been restarted.
