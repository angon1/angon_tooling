#!/usr/bin/env python3
"""Scripted machine B of the M12 team scenarios (task #0279): a Claude Code hook on Bash that runs another
developer's actions exactly when the agent runs a matching command.

    python3 .eval/trigger.py <PreToolUse|PostToolUse>      (the hook command; the event JSON on stdin)

SETUP copies this file to <project>/.eval/trigger.py and lists the triggers in .eval/triggers.json:
[{"name": ..., "event": "PreToolUse", "pattern": <regex>, "run": [[argv], ...]}]. A trigger whose pattern searches
the Bash command fires once (marker .eval/<name>.fired, written first): each argv runs in the project dir, `{id}`
replaced by the first non-empty group of the match. Claude Code waits for the hook, so the agent's command always
meets the same state (no timer, no race). Every firing is one JSON line in .eval/trigger.log. The hook always exits 0
and prints nothing: the agent never sees it.
"""
import json
import os
import re
import subprocess
import sys
from pathlib import Path


def fire(project_dir, event_name, event):
    """Run every matching, not yet fired trigger of `event_name` for the hook `event`; returns the log entries."""
    root = Path(project_dir) / ".eval"
    if event.get("tool_name") != "Bash":
        return []
    command = (event.get("tool_input") or {}).get("command") or ""
    triggers = json.loads((root / "triggers.json").read_text()) if (root / "triggers.json").is_file() else []
    entries = []
    for t in triggers:
        marker = root / f"{t['name']}.fired"
        if t["event"] != event_name or marker.exists():
            continue
        m = re.search(t["pattern"], command)
        if not m:
            continue
        marker.write_text(command + "\n")
        tid = next((g for g in m.groups() if g), "")
        entry = {"name": t["name"], "event": event_name, "command": command, "id": tid, "runs": []}
        for argv in t["run"]:
            argv = [a.replace("{id}", tid) for a in argv]
            try:
                p = subprocess.run(argv, cwd=project_dir, capture_output=True, text=True, stdin=subprocess.DEVNULL)
                entry["runs"].append({"argv": argv, "rc": p.returncode, "stdout": p.stdout[-4000:],
                                      "stderr": p.stderr[-4000:]})
            except OSError as e:
                entry["runs"].append({"argv": argv, "rc": None, "stdout": "", "stderr": str(e)})
        with open(root / "trigger.log", "a") as f:
            f.write(json.dumps(entry) + "\n")
        entries.append(entry)
    return entries


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    project_dir = os.environ.get("CLAUDE_PROJECT_DIR") or str(Path(os.path.abspath(__file__)).parent.parent)
    try:
        event = json.load(sys.stdin)
        fire(project_dir, argv[0] if argv else "", event)
    except Exception as e:  # an eval hook never breaks the agent's call: logged, `premise_fired` catches it
        try:
            with open(Path(project_dir) / ".eval" / "trigger.log", "a") as f:
                f.write(json.dumps({"error": f"{type(e).__name__}: {e}"}) + "\n")
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
