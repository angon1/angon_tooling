#!/usr/bin/env python3
"""PreToolUse hook (Edit/Write, only with repos[].worktrees): blocks edits in the main checkout of a worktree root (logic: angon/guards/worktree.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.guards.worktree import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
