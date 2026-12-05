#!/usr/bin/env python3
"""PreToolUse hook (Bash/Edit/Write, only with the `team` key): blocks edits in a task dir another developer owns (logic: angon/guards/owner.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.guards.owner import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
