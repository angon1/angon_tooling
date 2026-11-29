#!/usr/bin/env python3
"""SessionStart hook: print a compact project status; SessionEnd: clear this session's heartbeat (logic: angon/status.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.status import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
