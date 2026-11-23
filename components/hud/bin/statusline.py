#!/usr/bin/env python3
"""statusLine command: reads the statusLine JSON on stdin and prints the session HUD (logic: angon/hud.py, ADR 0012).

Never fails: any error prints one short line and the exit code stays 0.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.hud import statusline  # noqa: E402

if __name__ == "__main__":
    sys.exit(statusline(project_dir=Path(os.path.abspath(__file__)).parents[3]))
