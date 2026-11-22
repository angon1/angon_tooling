#!/usr/bin/env python3
"""SubagentStop hook: save the subagent's final report to the task dir (task #0107, ADR 0018).

angon-<alias>-specialist -> tasks/NNNN_slug/reports/<alias>_<n>.md of the single in-progress task with that repo;
other agents (not angon.tasks.reports.SKIP_TYPES) -> reports/<agent_type>_<n>.md when exactly one work task is in
progress. A specialist with no target prints one `[angon report]` systemMessage. A specialist's implementation stop
with a report off the format is written, then blocked once with `{"decision": "block", "reason": ...}` (ADR 0020,
task #0114). Always exit 0; bad input or any error prints nothing and writes nothing.
"""
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))


def main():
    try:
        event = json.load(sys.stdin)
        project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or event.get("cwd") or os.getcwd())
        from angon.tasks import reports
        _, warning, block = reports.capture(project_dir, event)
        if block:
            print(json.dumps({"decision": "block", "reason": block}))
        elif warning:
            print(json.dumps({"systemMessage": f"[angon report] {warning}"}))
    except Exception:
        pass


if __name__ == "__main__":
    main()
