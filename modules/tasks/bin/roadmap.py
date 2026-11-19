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
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.tasks import roadmap  # noqa: E402
from angon.tasks.mapfile import ROADMAP_HTML, write_roadmap_html  # noqa: E402
from angon.tasks.roadmap_render import render_md, render_text, terminal_width  # noqa: E402
from angon.tasks.store import TaskError  # noqa: E402


def default_project_dir():
    # .claude/angon/bin/roadmap.py -> project_dir
    return Path(os.path.abspath(__file__)).parents[3]


def main(argv=None):
    ap = argparse.ArgumentParser(prog="roadmap", description="Roadmap, milestone, backlog and ideas view.")
    ap.add_argument("--project-dir", type=Path, default=default_project_dir())
    ap.add_argument("--milestone", "-m", default=None, help="milestone id or label, 'backlog' or 'ideas'")
    ap.add_argument("--format", "-f", choices=("box", "md", "html"), default="box",
                    help="box: box-drawing tables fitted to the terminal (default); md: Markdown tables; html: write tasks/ROADMAP.html")
    args = ap.parse_args(argv)
    try:
        project_dir = args.project_dir.resolve()
        if args.format == "html":
            write_roadmap_html(project_dir / "tasks", project_dir)
            print(f"Roadmap generated in: tasks/{ROADMAP_HTML}")
            return
        doc = roadmap.view(roadmap.load(project_dir), args.milestone)
    except TaskError as exc:
        print(f"roadmap: error: {exc}", file=sys.stderr)
        sys.exit(1)
    print(render_md(doc) if args.format == "md" else render_text(doc, terminal_width()))


if __name__ == "__main__":
    main()
