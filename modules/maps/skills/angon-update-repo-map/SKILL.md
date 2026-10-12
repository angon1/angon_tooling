---
name: angon-update-repo-map
description: Regenerate the map of one or more repos (docs/repos/<alias>.md) from the current code. Use after structural changes to a repo (new modules, endpoints, models, env vars, commands), when a map looks stale, or when asked to map a repo.
argument-hint: "<repo alias | all>"
---

# angon-update-repo-map

Refresh repo maps from live code. Target: `$ARGUMENTS` (a repo name/alias from the Repos table in CLAUDE.md,
several comma-separated, or `all`). If it is empty, ask which repo.

## Steps
1. Resolve the target repos from the Repos table.
2. For each repo, delegate the mapping to a subagent. Use its `angon-<alias>-specialist` if one exists, otherwise a
   general-purpose subagent. **Run repos in parallel** — they are independent.
   Agents load at session start, so right after a render in this session the specialists are not available
   yet. Don't try them and fail: use general-purpose subagents and put the body of
   `.claude/agents/angon-<alias>-specialist.md` (below the frontmatter) at the top of each brief, so the
   mapper still gets the repo's profile rules.

   Brief for each subagent (fill in the paths):
   > Map the repo at `<repo path>/` into `docs/repos/<alias>.md`. Read the current map first and
   > keep its section structure: Purpose, Entry points, Layout, Key modules / components, Data models,
   > Interfaces, Failure paths, Invariant guards, Config, Commands, Gotchas (add a missing section).
   > **Verify every claim against the code — don't trust the old map.** Collect:
   > - entry point(s) and the listen port;
   > - top-level source dirs, with a one-line note each for non-obvious ones;
   > - key modules/components;
   > - data models/schemas (where they live, main entities);
   > - interfaces: HTTP routes exposed (method + path + handler), outbound calls to other services
   >   (target + where in code), events; a proxy/gateway config in this repo (nginx, ingress): its routes and
   >   limits (body size, buffering, timeouts), even when they are the defaults;
   > - failure paths: per job, outbound call and external dependency, what happens on error (status code,
   >   retry, fallback);
   > - invariant guards: each invariant that matters → the test that guards it;
   > - env var NAMES from settings/.env.example (never values);
   > - commands: install/run/test/lint/migrate, from pyproject/package.json/Makefile/CI;
   > - gotchas worth knowing.
   >
   > **Structure only, current state only:**
   > - pointers are `file` + `symbol` (grep-able), never `path:line`; a row that covers several files names
   >   each symbol with its own file, so nobody guesses which file holds it;
   > - no task history (`#NNNN did`, "since", "planned", "was added in"), no roadmap or milestone state, no
   >   volatile facts (test counts). At most one line "not built yet: <area> (see roadmap)";
   > - table cells under ~250 chars, the whole map ideally under ~150 lines. Spend bytes on what crosses
   >   repos (who calls this, what it calls, shared names); a single-area detail the repo README already
   >   holds gets one pointer.
   > Set `Updated:` to today and `Mapped at commit:` to `<short sha> (<branch>)` with a plain sha (no
   > backticks), from `git -C <repo path> rev-parse --short HEAD` and `git -C <repo path> branch --show-current`.
   > If `docs/change-recipes.md` exists: verify every step of it in this repo against the code (file, symbol,
   > order) and report corrections — don't edit that file yourself.
   > Run `python3 .claude/angon/bin/check_maps.py docs/repos/<alias>.md` and fix what it reports.
   > Work file by file and save as you go, so a relaunch can continue from disk.
   > If the repo is empty, say so in Purpose and leave the other sections as "(empty repo)".
   > Reply with 3–6 bullets: what changed compared to the previous map, plus the recipe corrections.
3. Collect the replies. Apply the recipe corrections to `docs/change-recipes.md` yourself (one writer). If any
   repo's interfaces changed (routes, outbound calls), tell the user that
   `/angon-update-project-map` should follow, and offer to run it.
4. Report per repo: the map path and the change bullets.
