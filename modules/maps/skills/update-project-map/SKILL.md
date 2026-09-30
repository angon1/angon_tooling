---
name: update-project-map
description: Regenerate the project map (.claude/context/project-map.md) and cross-service contracts (.claude/context/api-contracts.md) — services, ports, request flow, who calls whom. Use after service interactions change, after repo maps were refreshed, or when asked to map the project.
argument-hint: "[optional focus, e.g. a service or a flow]"
---

# update-project-map

Refresh the project-level maps. Optional focus: `$ARGUMENTS`.

## Inputs
- The repo maps in `.claude/context/repos/*.md`. If any look stale compared to their repo's
  `git rev-parse --short HEAD`, run `/update-repo-map` for those repos first, or ask the user.
- The code, but only to verify cross-service edges. Don't re-map repos here.

## Steps
1. From the repo maps, build the services table: service, path, stack, port, state (db / queue / stateless),
   run command.
2. Map the **service interactions**. Delegate to **code-searcher** to locate, per service, the outbound calls
   (HTTP clients, base-URL env vars, queue producers) and the routes they hit. Match each outbound call to the
   route that serves it.
3. Update `.claude/context/api-contracts.md`:
   - one section per caller → callee pair, with the defining and consuming file paths;
   - a table of endpoint/message, method, request shape, response shape and purpose;
   - **mismatches** between caller and callee (wrong path, missing field) listed in a `## ⚠ Mismatches`
     section. Never silently "fix" them in the doc.
4. Update `.claude/context/project-map.md`:
   - keep its structure: Product, Repos / services, Request flow (ASCII diagram, the most valuable part —
     keep it accurate), Local run, Details;
   - change only what differs;
   - set `Updated:` to today.
   Keep it compact (this file is loaded into every coordinator session), ideally under ~80 lines.
   Detail belongs in the repo maps.
5. Report a concise diff summary (services/edges/contracts added, removed or changed) and any mismatches found.
