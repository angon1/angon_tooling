#!/usr/bin/env python3
"""PreToolUse hook: keep env values out of the agent's context and out of files (logic: angon/guards/env.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.guards.env import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
