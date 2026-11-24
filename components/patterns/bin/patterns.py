#!/usr/bin/env python3
"""Pattern proposals: `decide <key> now|not-now|never`, `show` (logic: angon/patterns.py)."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.patterns import cli  # noqa: E402

if __name__ == "__main__":
    sys.exit(cli())
