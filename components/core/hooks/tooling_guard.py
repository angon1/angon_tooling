#!/usr/bin/env python3
"""PreToolUse hook: project sessions do not edit angon_tooling/ (logic: angon/guards/tooling.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.guards.tooling import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
