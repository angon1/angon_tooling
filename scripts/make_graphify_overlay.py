#!/usr/bin/env python3
"""Regenerate the fixture overlay `graphify` (map variant (d)): the AST-only graphify graph of the shop fixture.

    python3 scripts/make_graphify_overlay.py <graphify> [--work DIR]

<graphify> is the path to an installed `graphify` executable (graphifyy 0.9.112, in its own venv: this script never
installs it). Each repo of a fresh bare shop fixture is extracted with `--code-only` and GRAPHIFY_BACKEND=none (no
LLM, no provider key in the env), out of the repos (`<work>/g/<repo>`, so the merge tags are api/web/worker), then
`merge-graphs` writes fixtures/shop/overlays/graphify/docs/graph/merged.json. Deterministic: the same code gives
the same bytes. No model usage. --work: an empty or absent dir (default: a temporary dir). The overlay's
CLAUDE.local.md is written by hand and left alone.
"""
import argparse
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import make_fixture as mf

GRAPHIFY = mf.OVERLAYS / "graphify"
GRAPH = GRAPHIFY / "docs" / "graph" / "merged.json"


def graphify_env():
    """os.environ without provider API keys, with the LLM backend switched off."""
    env = {k: v for k, v in os.environ.items() if not k.endswith("_API_KEY")}
    return {**env, "GRAPHIFY_BACKEND": "none"}


def build_graph(graphify, work: Path) -> str:
    """The merged graph JSON text of a fresh bare shop fixture built in `work`."""
    work = Path(work)
    root = mf.make_fixture(work / "p", bare=True)["project_dir"]
    env = graphify_env()

    def g(*args):
        subprocess.run([str(graphify), *args], check=True, capture_output=True, text=True, env=env, cwd=work)
    for repo in mf.REPOS:
        g("extract", str(root / repo), "--code-only", "--out", str(work / "g" / repo))
    out = work / "merged.json"
    g("merge-graphs", *(str(work / "g" / r / "graphify-out" / "graph.json") for r in mf.REPOS), "--out", str(out))
    return out.read_text()


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("graphify", help="path to the graphify executable")
    ap.add_argument("--work", help="empty or absent dir for the throwaway fixture (default: a temporary dir)")
    args = ap.parse_args(argv)
    if args.work:
        graph = build_graph(args.graphify, Path(args.work))
    else:
        with tempfile.TemporaryDirectory() as work:
            graph = build_graph(args.graphify, Path(work))
    GRAPH.parent.mkdir(parents=True, exist_ok=True)
    GRAPH.write_text(graph)
    print(f"wrote {GRAPH.relative_to(mf.TOOLING)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
