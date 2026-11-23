---
name: angon-update-project-map
description: Regenerate the project map (docs/project-map.md) — product, cross-service request flow, local run. Use after the cross-service flow or the local run changed, or when asked to map the project.
argument-hint: "[optional focus, e.g. a service or a flow]"
---

# angon-update-project-map

Refresh `docs/project-map.md`. Optional focus: `$ARGUMENTS`.

## Inputs
- The code, only to find the cross-service edges.
{{#tasks}}
- The contract registry: `python3 .claude/angon/bin/contracts.py list` and `who-consumes <id>`.
{{/tasks}}
- This skill never reads or writes `tasks/`: the map describes the base branches, not planned work.

## Steps
1. Locate, per service, its outbound calls (HTTP clients, base-URL env vars, queue producers) and the routes they
   hit: delegate to **angon-code-searcher**. Match each call to the route that serves it.
2. Update the three sections, changing only what differs:
   - **Product** — what the system does, a few lines;
   - **Request flow** — an ASCII diagram of who calls whom (contract ids on the edges). Cross-service rules,
     proxies (nginx, ingress) and caller/callee mismatches: one line each under the diagram. Never "fix" a
     mismatch in the map;
   - **Local run** — how the stack starts locally (make targets, ports).
3. Structure only: no `file:line` pointers, no task or roadmap state. Keep it under ~80 lines: it is loaded into
   every coordinator session. Set `Updated:` to today.
4. Report a short diff (edges added, removed or changed) and any mismatches found.
