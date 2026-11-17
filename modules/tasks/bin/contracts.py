#!/usr/bin/env python3
"""Contract registry commands for an angon project_dir (ADR 0013): list, show, who-consumes.

  contracts.py list                                   id, type, provider and consumers, one contract per line
  contracts.py show <id> [--path PREFIX] [--task NNNN]
                                                      openapi: operation table of the source on the provider's
                                                      base branch (or of the task's frozen copy); file: path,
                                                      sha256, size; narrative: pointer to docs/api-contracts.md
  contracts.py who-consumes <id>                      consumer repo names, one per line
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.contracts.cli import main  # noqa: E402

if __name__ == "__main__":
    # .claude/angon/bin/contracts.py -> project_dir
    sys.exit(main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
