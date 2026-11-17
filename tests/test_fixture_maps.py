"""Content tests of the committed overlay `mapped` (fixtures/shop/overlays/mapped/).

They keep the maps from going stale without a model: a change to a fixture repo changes its sha and fails
test_repo_maps_are_at_the_fixture_head; the fix is in fixtures/README.md (regenerate, or verify and bump the sha).
"""
import json
import re
import sys

import pytest

from conftest import TOOLING, run

import make_fixture as mf  # noqa: E402

MAPPED = mf.OVERLAYS / "mapped"
MAPPED_RE = re.compile(r"Mapped at commit:\s*`?([0-9a-f]{7,40}|-)`?")  # as session_status.MAPPED_RE
CONFIG = json.loads((mf.SOURCE / "angon.config.json").read_text())
ALIASES = [r.get("alias") or r["name"] for r in CONFIG["repos"]]


@pytest.fixture(scope="module")
def built(tmp_path_factory):
    return mf.make_fixture(tmp_path_factory.mktemp("mapped") / "p", render=True, overlay="mapped")


def test_overlay_holds_the_maps_only():
    files = sorted(str(p.relative_to(MAPPED)) for p in MAPPED.rglob("*") if p.is_file())
    assert files == sorted(["docs/project-map.md", "docs/api-contracts.md", "docs/change-recipes.md",
                            *(f"docs/repos/{a}.md" for a in ALIASES)])


def test_check_maps_is_clean():
    out = run([sys.executable, str(TOOLING / "modules/maps/bin/check_maps.py"), "--project-dir", str(MAPPED)],
              check=False)
    assert out.returncode == 0, out.stdout + out.stderr


def test_repo_maps_are_at_the_fixture_head(built):
    for repo in CONFIG["repos"]:
        alias = repo.get("alias") or repo["name"]
        m = MAPPED_RE.search((MAPPED / "docs/repos" / f"{alias}.md").read_text())
        assert m and m.group(1) != "-", f"{alias}: no `Mapped at commit` sha"
        head = run(["git", "-C", str(built["repos"][repo["name"]]), "rev-parse", "HEAD"]).stdout.strip()
        assert head.startswith(m.group(1)), (f"{alias}: map at {m.group(1)}, fixture HEAD {head}: the fixture repo "
                                             "changed; refresh the map (fixtures/README.md)")


def test_session_status_sees_no_stale_map(built):
    root = built["project_dir"]
    out = run([sys.executable, str(root / ".claude/angon/hooks/session_status.py")], stdin="{}",
              env={"CLAUDE_PROJECT_DIR": str(root)}).stdout
    assert "[angon status]" in out
    assert "Stale maps:" not in out and "never mapped" not in out, out


def test_api_contracts_is_narrative_only():
    text = (MAPPED / "docs/api-contracts.md").read_text()
    assert "items" in text and "contracts.py" in text and "show" in text
    assert '"properties"' not in text and "```json" not in text  # ADR 0013: shapes come from contracts.py show
