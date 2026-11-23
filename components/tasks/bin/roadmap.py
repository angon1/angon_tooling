#!/usr/bin/env python3
"""Roadmap view in the terminal: milestones, one milestone's task tree, the backlog, the ideas.

Usage: roadmap.py [--project-dir DIR] [--milestone REF] [--format box|md|html]
  (no --milestone)      milestones in roadmap order: status, done/total of their tasks, ideas, goal
  --milestone REF       one milestone: its task tree by status, attached ideas. REF = task id (0003) or label (M2, 2, M2.5)
  --milestone backlog   open work (planned / in progress / blocked) under no milestone
  --milestone ideas     every idea, grouped by the milestone it belongs to, then unassigned
  --format md           Markdown tables (no wrapping) instead of box-drawing tables fitted to the terminal
  --format html         write the full page to tasks/ROADMAP.html (as build-map does; all views, --milestone is
                        ignored) and print its path relative to the project root
Data: tasks/*/task.json through the angon.tasks library.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.tasks.cli import roadmap_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(roadmap_main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
