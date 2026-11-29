---
name: angon-start
description: Start a brand-new project from an idea, materials or a git remote, when there is no written project description and no repos yet — a short staged interview, a proposed stack and repo structure, notes/project_description.md, local repos, then the angon-init draft, apply and render. Use when the user runs /angon-start, or when angon-init dispatches here.
argument-hint: "[one-line idea]"
---

# angon-start

Turn an idea into a written project description, local repos and a rendered tooling instance.
Arguments (an optional one-line idea): `$ARGUMENTS`

The tooling source is `angon_tooling/` in project_dir (it holds `scripts/angon.py`).

## 0. How do you start?
Ask this one question first (skip it when `$ARGUMENTS` already holds the idea):
1. **Describe the idea**: the interview below, from step 1.
2. **I have materials** (a plan, docs, an architecture, any files or links): read them, draft what steps 1–3
   need, ask only the gaps (interview rules below), then continue at step 4.
3. **It is already on GitHub / a git remote**: ask for the URL(s), run `git clone <url>` in project_dir for each
   (nothing else), run `python3 angon_tooling/scripts/angon.py init-step` again (now `adopt`), then read
   `.claude/skills/angon-adopt/SKILL.md` and follow it.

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
- **Tooling:** the stacks per repo (list them with `python3 angon_tooling/scripts/angon.py discover`). The
  packages were chosen at install time: only when the stack has a database and the draft's `packages` lack
  `databases`, ask once whether to add it (its description from `angon_tooling/packages.json`).
Iterate until the user accepts.

## 5. Write `notes/project_description.md`
Fill in `angon_tooling/components/core/templates/project_description.md` (same sections, all placeholders
replaced, the instruction paragraph removed). Show the user the path and a 5-line summary; apply their edits.

## 6. Scaffold
1. Create each repo locally with a first commit on the base branch (in project_dir), so the first task has a
   base to branch from and a PR target:
   ```
   git init -b <base branch> <repo-name>
   printf '# <repo-name>\n\n<one-line purpose>\n' > <repo-name>/README.md
   git -C <repo-name> add README.md && git -C <repo-name> commit -m "Initial commit with README"
   ```
   The git guard allows the first commit of a new repo; later commits go to task branches.
2. Create remotes **only if the user explicitly asks** (`gh repo create <name> --private --source <dir>`).
   Never push without an ask: the base branch is pushed by the user (`! git -C <repo-name> push -u origin <base branch>`).
3. Write the repos (name, path, stacks) and the project description into `notes/angon.config.draft.json`, then
   read `.claude/skills/angon-init/SKILL.md` and continue at its step 2, with `notes/project_description.md` as
   the source of the facts. init-step lists only what is still open.
4. In the final report, after the restart note, offer to plan the first work with
   `/angon-plan-tasks --roadmap notes/project_description.md` (skeleton + MVP) once Claude has been restarted.
