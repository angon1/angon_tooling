"""The committed overlay `graphify` (fixtures/shop/overlays/graphify/, map variant (d), task #0091).

The fresh-build test needs the graphify executable in $ANGON_EVAL_GRAPHIFY (it is never installed by the tooling);
without it the test is skipped. A change to a fixture repo: rerun `python3 scripts/make_graphify_overlay.py <graphify>`.
"""
import json
import os
import sys

import pytest

from conftest import run

import make_fixture as mf  # noqa: E402
import make_graphify_overlay as mgo  # noqa: E402
import run_evals as ev  # noqa: E402

GRAPHIFY = mf.OVERLAYS / "graphify"
GRAPH = GRAPHIFY / "docs/graph/merged.json"


def test_overlay_holds_the_graph_and_local_rules():
    files = sorted(str(p.relative_to(GRAPHIFY)) for p in GRAPHIFY.rglob("*") if p.is_file())
    assert files == ["CLAUDE.local.md", "docs/graph/merged.json"]
    rules = (GRAPHIFY / "CLAUDE.local.md").read_text()
    assert "graphify query" in rules and "graphify explain" in rules and "never mapped" in rules
    assert rules.count("--graph docs/graph/merged.json") >= 2
    assert "graphify update" not in rules  # the graph is frozen for the run (refresh cost is not a run measure)
    assert 3 <= sum(1 for line in rules.splitlines() if line.startswith("- ")) <= 5  # short


def test_graph_covers_the_three_repos_without_absolute_paths():
    graph = json.loads(GRAPH.read_text())
    code = [n for n in graph["nodes"] if n.get("source_file")]
    assert {n["repo"] for n in code} == set(mf.REPOS)
    labels = {n["label"] for n in graph["nodes"]}
    assert {"handle()", "createItem()", "total()"} <= labels
    assert not any(n["source_file"].startswith("/") for n in code)
    assert "/home/" not in GRAPH.read_text() and "/tmp/" not in GRAPH.read_text()


def test_graphify_env_drops_provider_keys(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "x")
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    env = mgo.graphify_env()
    assert "ANTHROPIC_API_KEY" not in env and "OPENAI_API_KEY" not in env
    assert env["GRAPHIFY_BACKEND"] == "none" and env["PATH"]


@pytest.mark.skipif(not os.environ.get(ev.GRAPHIFY_VAR), reason=f"${ev.GRAPHIFY_VAR} is not set")
def test_committed_graph_equals_a_fresh_build(tmp_path):
    assert GRAPH.read_text() == mgo.build_graph(os.environ[ev.GRAPHIFY_VAR], tmp_path), (
        "the shop fixture changed: run python3 scripts/make_graphify_overlay.py <graphify> (fixtures/README.md)")


def test_render_keeps_the_overlay_and_session_start_works(tmp_path):
    root = mf.make_fixture(tmp_path / "p", render=True, overlay="graphify")["project_dir"]
    for rel in ("CLAUDE.local.md", "docs/graph/merged.json"):
        assert (root / rel).read_bytes() == (GRAPHIFY / rel).read_bytes(), rel
    out = run([sys.executable, str(root / ".claude/angon/hooks/session_status.py")], stdin="{}",
              env={"CLAUDE_PROJECT_DIR": str(root)}).stdout
    assert "[angon status]" in out and "never mapped" not in out, out  # no repo maps any more (ADR 0014)
    assert all(run(["git", "-C", str(root / r), "status", "--porcelain"]).stdout == "" for r in mf.REPOS)


def test_overlay_is_an_eval_arm():
    assert "angon-graphify" in ev.arms()
    assert ev.fixture_args("angon-graphify") == {"render": True, "overlay": "graphify"}
