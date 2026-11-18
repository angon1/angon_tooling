#!/usr/bin/env python3
"""Regenerate the fixture overlay `indexed` (map variant (c)): the code index and the short narrative.

    python3 scripts/make_indexed_overlay.py [--work DIR]

Writes fixtures/shop/overlays/indexed/docs/index/code-index.json (`code_index.py build` over a fresh shop fixture)
and docs/index/narrative.md (the Product, Request flow and Local run sections of the `mapped` overlay's project
map). No model usage. --work: an empty or absent dir for the throwaway fixture (default: a temporary dir).
The overlay's CLAUDE.local.md is written by hand and left alone.
"""
import argparse
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import make_fixture as mf

INDEXED = mf.OVERLAYS / "indexed"
MAPPED_PROJECT_MAP = mf.OVERLAYS / "mapped" / "docs" / "project-map.md"
CODE_INDEX = mf.TOOLING / "modules" / "maps" / "bin" / "code_index.py"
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
                   check=True, capture_output=True, text=True)
    return out.read_text()


def narrative(project_map=MAPPED_PROJECT_MAP, name="shop") -> str:
    """HEADER plus the SECTIONS of a project map (default: the mapped overlay's), verbatim, in that order."""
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
    dest = INDEXED / "docs" / "index"
    dest.mkdir(parents=True, exist_ok=True)
    (dest / "code-index.json").write_text(index)
    (dest / "narrative.md").write_text(narrative())
    print(f"wrote {dest.relative_to(mf.TOOLING)}/code-index.json and narrative.md")
    return 0


if __name__ == "__main__":
    sys.exit(main())
