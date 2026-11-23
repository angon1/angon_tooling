## Project map and code index
- **Project map** — product, request flow, local run. It is always loaded:
  @docs/project-map.md
{{#tasks}}
- **Contracts** — the graph: `python3 .claude/angon/bin/contracts.py list`; shapes: `show <id>`.
{{/tasks}}
- **Code** — `python3 .claude/angon/bin/code_index.py query "<words>"` or `explain <symbol>` before a broad grep
  (exit 4: no match, grep then). A missing or outdated index: `code_index.py build`.
- Refresh the project map with `/angon-update-project-map` only when the cross-service flow or the local run changes.
