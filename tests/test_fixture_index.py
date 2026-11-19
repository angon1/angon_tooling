"""The committed overlay `indexed` (fixtures/shop/overlays/indexed/, map variant (c), task #0090).

Strict like the `mapped` sha test: a change to a fixture repo changes the index, and
test_committed_index_equals_a_fresh_build fails until `python3 scripts/make_indexed_overlay.py` is rerun.
"""
import json
import sys

import pytest

from conftest import run

import make_fixture as mf  # noqa: E402
import make_indexed_overlay as mio  # noqa: E402
import run_evals as ev  # noqa: E402

INDEXED = mf.OVERLAYS / "indexed"
INDEX = INDEXED / "docs/index/code-index.json"


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return mf.make_fixture(tmp_path_factory.mktemp("indexed") / "p", render=True, overlay="indexed")


def code_index(root, *args):
    return run([sys.executable, str(root / ".claude/angon/bin/code_index.py"), *args], cwd=root, check=False)


def test_overlay_holds_index_narrative_and_local_rules():
    files = sorted(str(p.relative_to(INDEXED)) for p in INDEXED.rglob("*") if p.is_file())
    assert files == ["CLAUDE.local.md", "docs/index/code-index.json", "docs/index/narrative.md"]
    rules = (INDEXED / "CLAUDE.local.md").read_text()
    assert "code_index.py query" in rules and "explain" in rules and "docs/index/narrative.md" in rules
    assert 3 <= sum(1 for line in rules.splitlines() if line.startswith("- ")) <= 5  # short


def test_committed_index_equals_a_fresh_build(tmp_path):
    assert INDEX.read_text() == mio.build_index(tmp_path), (
        "the shop fixture changed: run python3 scripts/make_indexed_overlay.py (fixtures/README.md)")


def test_narrative_is_the_mapped_overview():
    text = (INDEXED / "docs/index/narrative.md").read_text()
    assert text == mio.narrative()
    assert [line for line in text.splitlines() if line.startswith("## ")] == [f"## {s}" for s in mio.SECTIONS]


def test_index_sees_the_three_repos_and_the_contract():
    idx = json.loads(INDEX.read_text())
    assert sorted(idx["repos"]) == ["api", "web", "worker"] and all(r["head"] for r in idx["repos"].values())
    (c,) = idx["contracts"]
    assert c["id"] == "items" and [o["operation"] for o in c["operations"]] == ["list_items", "create_item", "get_item"]


def test_render_keeps_the_overlay_and_session_start_works(built):
    root = built["project_dir"]
    for rel in ("CLAUDE.local.md", "docs/index/code-index.json", "docs/index/narrative.md"):
        assert (root / rel).read_bytes() == (INDEXED / rel).read_bytes(), rel
    # the repo maps are render's unfilled seeds (arm (c) carries no LLM maps): session start names them as
    # never mapped, and CLAUDE.local.md tells the agent to ignore that
    out = run([sys.executable, str(root / ".claude/angon/hooks/session_status.py")], stdin="{}",
              env={"CLAUDE_PROJECT_DIR": str(root)}).stdout
    assert "[angon status]" in out and "api: never mapped" in out, out
    assert "never mapped" in (root / "CLAUDE.local.md").read_text()


def test_instance_answers_from_the_committed_index(built):
    root = built["project_dir"]
    out = code_index(root, "query", "list items")
    assert out.returncode == 0 and out.stderr == "", out.stderr  # not stale: the index is at the fixture HEAD
    assert "web/src/client.ts:" in out.stdout and "api/openapi.json:" in out.stdout
    out = code_index(root, "explain", "createItem")
    assert out.returncode == 0 and "calls: create_item  operation  api/openapi.json:" in out.stdout
    assert "contract items: api/openapi.json -> web/openapi/api.openapi.json" in code_index(
        root, "explain", "create_item").stdout


def test_overlay_is_an_eval_arm():
    assert "angon-indexed" in ev.arms()
    assert ev.fixture_args("angon-indexed") == {"render": True, "overlay": "indexed"}
