#!/usr/bin/env python3
"""Regenerate the code index of the fixture overlay `indexed` (map variant (c)).

    python3 scripts/make_indexed_overlay.py [--work DIR]

Writes fixtures/shop/overlays/indexed/docs/index/code-index.json (`code_index.py build` over a fresh shop fixture).
No model usage. --work: an empty or absent dir for the throwaway fixture (default: a temporary dir). The overlay's
docs/index/narrative.md and CLAUDE.local.md are committed by hand and left alone; `narrative()` builds the
playground arm's narrative (scripts/make_playground.py).
"""
import argparse
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import make_fixture as mf

INDEXED = mf.OVERLAYS / "indexed"
CODE_INDEX = mf.TOOLING / "components" / "maps" / "bin" / "code_index.py"
SECTIONS = ("Product", "Request flow", "Local run")
HEADER = """# {name} — narrative

> Short overview for agents. Symbols, files and contract edges come from the code index:
> `python3 .claude/angon/bin/code_index.py query "<words>"` / `explain <symbol>` (`docs/index/code-index.json`).
"""


def build_index(work: Path) -> str:
    """The index JSON text of a fresh (unrendered) shop fixture built in `work`."""
    root = mf.make_fixture(Path(work) / "p")["project_dir"]
    out = Path(work) / "code-index.json"
    subprocess.run([sys.executable, str(CODE_INDEX), "--project-dir", str(root), "build", "--out", str(out)],
                   check=True, capture_output=True, text=True,
                   env={**os.environ, "PYTHONPATH": str(mf.TOOLING)})  # the checkout entry imports angon from the root
    return out.read_text()


def narrative(project_map, name) -> str:
    """HEADER plus the SECTIONS of a project map, verbatim, in that order."""
    text = Path(project_map).read_text()
    parts = [HEADER.format(name=name)]
    for section in SECTIONS:
        m = re.search(rf"^## {re.escape(section)}\n.*?(?=^## |\Z)", text, re.M | re.S)
        if m is None:
            raise ValueError(f"{project_map}: no '## {section}' section")
        parts.append(m.group(0).rstrip() + "\n")
    return "\n".join(parts)


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--work", help="empty or absent dir for the throwaway fixture (default: a temporary dir)")
    args = ap.parse_args(argv)
    if args.work:
        index = build_index(Path(args.work))
    else:
        with tempfile.TemporaryDirectory() as work:
            index = build_index(Path(work))
    dest = INDEXED / "docs" / "index" / "code-index.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(index)
    print(f"wrote {dest.relative_to(mf.TOOLING)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
