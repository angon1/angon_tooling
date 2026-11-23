#!/usr/bin/env python3
"""Put the project's repos on a fresh base branch; usage: `fresh_main.py --help` (logic: angon/tasks/fresh_main.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.tasks.fresh_main import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
