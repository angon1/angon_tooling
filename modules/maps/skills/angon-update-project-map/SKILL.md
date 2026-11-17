---
name: angon-update-project-map
description: Regenerate the project map (docs/project-map.md), the cross-service rules and narrative contracts (docs/api-contracts.md) and cross-repo change recipes (docs/change-recipes.md) — services, ports, request flow, who calls whom. Use after service interactions change, after repo maps were refreshed, or when asked to map the project.
argument-hint: "[optional focus, e.g. a service or a flow]"
---

# angon-update-project-map

Refresh the project-level maps. Optional focus: `$ARGUMENTS`.

## Inputs
- The repo maps in `docs/repos/*.md`. If any look stale compared to their repo's
  `git rev-parse --short HEAD`, run `/angon-update-repo-map` for those repos first, or ask the user.
- The code, but only to verify cross-service edges. Don't re-map repos here.
- The contract registry: `python3 .claude/angon/bin/contracts.py list` (config `contracts`).
- This skill never reads or writes `tasks/`: a planned contract lives only in its task dir, and a map describes
  the base branches.

## Steps
1. From the repo maps, build the services table: service, path, stack, port, state (db / queue / stateless),
   run command.
2. Map the **service interactions**. Delegate to **angon-code-searcher** to locate, per service, the outbound calls
   (HTTP clients, base-URL env vars, queue producers) and the routes they hit. Match each outbound call to the
   route that serves it.
3. Update `docs/api-contracts.md`. It holds the **current rules per boundary** in prose, rewritten each time,
   never an append log, and never the shapes of a registered contract (`contracts.py show <id>` has them):
   - its first lines point to `contracts.py list` / `show <id>` for shapes;
   - one section per caller → callee pair, with the contract id (or "narrative") and the defining and consuming
     file + symbol;
   - common rules (errors, pagination, naming) and the `narrative` contracts;
   - a boundary with no registered contract: its endpoints/messages with their purpose, one line each, and a
     note that registering it (config `contracts`) gives agents its shapes;
   - **mismatches** between caller and callee (wrong path, missing field) listed in a `## ⚠ Mismatches`
     section. Never silently "fix" them in the doc;
   - **name the enforcer:** every behaviour a contract states (a filter or param, validation, a limit, "nothing
     stored") names the service + file + symbol that applies it, and what the other side only passes through;
   - a property claimed end to end lists every hop it holds at, proxies included (nginx, ingress: body size,
     buffering, timeouts). A hop nobody verified means the claim is not made;
   - no "Planned" sections, no task history, no decision trail (ADRs hold the why; link the ADR).
4. Update `docs/change-recipes.md` (seed it from the template if missing): 3–6 recipes for the changes that
   recur and cross repos. Each recipe starts with an `**Order:**` line (repo → repo, with the artifact each one
   waits for, e.g. a committed `openapi.json`; `<repo> only` for a one-repo recipe), so per-repo specialists
   keep the order. Each step is repo + file + symbol, in that order. To build or re-check a recipe, give each
   repo's specialist the same fixed anchors (the recipe names) in parallel: it reports its repo's steps
   verified in code and edits only its own map; you assemble the one file.
5. Update `docs/project-map.md`:
   - keep its structure: Product, Repos / services, Request flow (ASCII diagram, the most valuable part —
     keep it accurate), Local run, Details;
   - change only what differs;
   - structure only: no release, milestone or roadmap state beyond one line pointing at the roadmap/status;
   - set `Updated:` to today.
   Keep it compact (this file is loaded into every coordinator session), ideally under ~80 lines.
   Detail belongs in the repo maps.
6. Run `python3 .claude/angon/bin/check_maps.py` and fix what it reports in the files you wrote.
7. Report a concise diff summary (services/edges/contracts/recipes added, removed or changed) and any mismatches
   found.
