#!/usr/bin/env python3
"""statusLine command: reads the statusLine JSON on stdin and prints the session HUD (logic: angon/hud.py, ADR 0012).

Never fails: any error prints one short line and the exit code stays 0.
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))


def main():
    try:
        from angon import hud
        # .claude/angon/bin/statusline.py -> project_dir
        project_dir = Path(os.environ.get("CLAUDE_PROJECT_DIR") or Path(os.path.abspath(__file__)).parents[3])
        return hud.main(sys.stdin.read(), project_dir, os.environ)
    except Exception as e:
        print(f"angon hud: {type(e).__name__}")
        return 0


if __name__ == "__main__":
    sys.exit(main())
