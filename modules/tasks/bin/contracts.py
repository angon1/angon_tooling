#!/usr/bin/env python3
"""Contract registry commands for an angon project_dir (ADR 0013): list, show, who-consumes, diff, check.

  contracts.py list                                   id, type, provider and consumers, one contract per line
  contracts.py show <id> [--path PREFIX] [--task NNNN]
                                                      openapi: operation table of the source on the provider's
                                                      base branch (or of the task's frozen copy); file: path,
                                                      sha256, size; narrative: pointer to docs/api-contracts.md
  contracts.py who-consumes <id>                      consumer repo names, one per line
  contracts.py diff <id> [--task NNNN]                the provider's source on its base branch vs its current
                                                      branch (or the task's frozen copy): no change, additive or
                                                      breaking, and one line per change; exit 0
  contracts.py check                                  binding check: each consumer's copy vs the provider's source
                                                      on the base branches (ok, drift, missing, pending <task>);
                                                      exit 1 on drift or missing; writes
                                                      .claude/angon/state/contracts.json
  contracts.py check --task NNNN                      the close checks of a task without closing: generate/codegen
                                                      leave no diff, source/copy hashes on the task branch
"""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(os.path.abspath(__file__)).parents[1] / "lib"))
from angon.contracts.cli import main  # noqa: E402

if __name__ == "__main__":
    # .claude/angon/bin/contracts.py -> project_dir
    sys.exit(main(project_dir=Path(os.path.abspath(__file__)).parents[3]))
