#!/usr/bin/env python3
"""UserPromptSubmit and PostToolUse hook: warn once per usage window near the limit (logic: angon/usage_guard.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.usage_guard import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
