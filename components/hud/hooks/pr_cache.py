#!/usr/bin/env python3
"""PostToolUse(Bash) hook: after `gh pr create` (or another PR change) mark the HUD's PR cache due for refresh
(logic: angon/prs.py `hook_main`, task #0232)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.prs import hook_main  # noqa: E402

if __name__ == "__main__":
    sys.exit(hook_main())
