#!/usr/bin/env python3
"""Deterministic code index of the project's repos: build, query, explain; usage: `code_index.py --help` (logic: angon/maps/code_index.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.maps.code_index import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
