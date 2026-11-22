#!/usr/bin/env python3
"""angon_tooling CLI launcher: `python3 angon_tooling/scripts/angon.py <command>` (logic: angon/cli.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1]))
from angon.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
