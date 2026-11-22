#!/usr/bin/env python3
"""UserPromptSubmit hook: warn the coordinator when session context gets heavy (logic: angon/context.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.context import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
