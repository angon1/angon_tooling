#!/usr/bin/env python3
"""PostToolUse hook: count repeated Bash command prefixes and MCP servers (logic: angon/patterns.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.patterns import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
