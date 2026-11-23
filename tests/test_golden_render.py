import json

import pytest

import golden


@pytest.mark.parametrize("case", golden.CASES)
def test_render_matches_the_text_snapshot(case, tmp_path):
    """Re-record after an intended change: python3 scripts/golden.py record (docs/developer.md, "Test")."""
    problems = golden.compare_render(golden.render_case(case, tmp_path / "p"), golden.snapshot_dir(case),
                                     golden.copies_file(case))
    assert not problems, "\n".join(problems)


def _project(root, files):
    for rel, text in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text)
    return root


def test_a_changed_line_fails_with_a_text_diff(tmp_path):
    snap, copies = tmp_path / "snap", tmp_path / "copies.txt"
    old = {"CLAUDE.md": "golden one\ngolden two\n", ".claude/x.md": "golden x\n"}
    new = {"CLAUDE.md": "golden one\ngolden TWO\n", ".claude/y.md": "golden y\n"}
    golden.record_render(_project(tmp_path / "a", old), snap, copies)
    assert (snap / "_CLAUDE.md").read_text() == "golden one\ngolden two\n" and (snap / "_.claude/x.md").is_file()
    problems = golden.compare_render(_project(tmp_path / "b", new), snap, copies)
    text = "\n".join(problems)
    assert "changed: CLAUDE.md" in text and "-golden two" in text and "+golden TWO" in text
    assert "missing: .claude/x.md" in text and "extra: .claude/y.md" in text


def test_verbatim_copies_are_listed_and_compared_with_their_source(tmp_path):
    src = golden.ROOT / "angon" / "usage.py"
    rel = ".claude/angon/lib/angon/usage.py"
    project = _project(tmp_path / "p", {rel: src.read_text(), "own.md": "golden rendered\n"})
    snap, copies = tmp_path / "snap", tmp_path / "copies.txt"
    golden.record_render(project, snap, copies)
    assert copies.read_text() == f"{rel} = angon/usage.py\n"
    assert sorted(p.name for p in snap.rglob("*") if p.is_file()) == ["own.md"]
    assert golden.compare_render(project, snap, copies) == []
    (project / rel).write_text("changed\n")
    assert golden.compare_render(project, snap, copies)[0].startswith(f"changed: {rel} (copy of angon/usage.py)")


def test_snapshot_does_not_depend_on_the_render_date(tmp_path):
    a, b = tmp_path / "a", tmp_path / "b"
    for d, day in ((a, "2030-01-02"), (b, "2031-05-06")):
        d.mkdir()
        (d / "map.md").write_text(f"Updated: {day}\n")
    assert golden.snapshot(a, today="2030-01-02") == golden.snapshot(b, today="2031-05-06")


def test_shop_renders_the_same_from_packages_or_its_components_reversed(tmp_path):
    """ADR 0021 (task #0137): the config is a set; packages are sugar for the components they hold."""
    import subprocess
    import sys
    from make_fixture import make_fixture
    a = golden.render_case("shop", tmp_path / "a")
    b = make_fixture(tmp_path / "b")["project_dir"]
    path = b / ".claude/angon.config.json"
    cfg = json.loads(path.read_text())
    assert cfg["packages"] == ["tasks", "guards", "specialists", "maps", "docs"] and "components" not in cfg
    enabled = json.loads((a / ".claude/angon/manifest.json").read_text())["components"]
    path.write_text(json.dumps({**cfg, "packages": [], "components": enabled[::-1]}))
    subprocess.run([sys.executable, str(golden.ROOT / "scripts/angon.py"), "--project-dir", str(b), "render"],
                   check=True, capture_output=True)
    snap_a, snap_b = golden.snapshot(a), golden.snapshot(b)
    assert snap_a.pop(".claude/angon.config.json") != snap_b.pop(".claude/angon.config.json")
    assert snap_a == snap_b
