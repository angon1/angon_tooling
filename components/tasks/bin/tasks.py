#!/usr/bin/env python3
"""Task bookkeeping for an angon project_dir; usage: `tasks.py --help` (logic: angon/tasks/cli.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.tasks.cli import tasks_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(tasks_main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
