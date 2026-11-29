#!/usr/bin/env python3
"""PreToolUse hook (Bash): blocks PR merges, merges into or pushes to the base branch, switching off pre-push and Claude co-author trailers (logic: angon/guards/git.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.guards.git import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
