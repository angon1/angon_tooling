import json
import shutil

import pytest

from angon.components import Component, ComponentError, load_dir, load_merged, owned_files, parse_component, validate
from conftest import TOOLING


def comp(name, requires=(), files=None):
    return Component(name, "d", tuple(requires), {}, {}, files or {})


def test_parse_minimal_and_templates():
    c = parse_component("a", {"description": "x", "requires": ["b"], "templates": {
        "t.md": {"dest": "docs/__repo__.md", "kind": "seed"}}})
    assert c.requires == ("b",) and c.skills == {} and c.renamed == {}
    assert c.files == {"docs/__repo__.md": ("seed", "templates/t.md")}


@pytest.mark.parametrize("data, text", [
    ({"description": "x"}, "requires"),
    ({"requires": []}, "description"),
    ({"description": "x", "requires": "b"}, "requires"),
    ({"description": "x", "requires": [], "bogus": 1}, "unknown key 'bogus'"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "d", "kind": "weird"}}}, "kind"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "/abs", "kind": "seed"}}}, "dest"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "a/../b", "kind": "seed"}}}, "dest"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "", "kind": "seed"}}}, "dest"),
    ({"description": "x", "requires": [], "optional_uses": []}, "unknown key 'optional_uses'"),
    ({"description": "x", "requires": [], "templates": ["t"]}, "templates must be"),
    ({"description": "x", "requires": [], "templates": {"t": "docs/t.md"}}, "templates must be"),
    ({"description": "x", "requires": [], "skills": ["a"]}, "skills must be"),
    ({"description": "x", "requires": [], "skills": {"a": 1}}, "skills must be"),
    ({"description": "x", "requires": [], "renamed": {"a": ["b"]}}, "renamed must be"),
    ({"description": "x", "requires": [], "templates": {
        "a": {"dest": "d/x.md", "kind": "seed"}, "b": {"dest": "./d/x.md", "kind": "managed"}}}, "declared twice"),
    ({"description": "x", "requires": [], "state": "a.json"}, "state must be"),
    ({"description": "x", "requires": [], "state": [1]}, "state must be"),
    ({"description": "x", "requires": [], "state": [""]}, "state pattern"),
    ({"description": "x", "requires": [], "state": ["/abs/*"]}, "state pattern"),
    ({"description": "x", "requires": [], "state": ["../x.json"]}, "state pattern"),
    ({"description": "x", "requires": [], "state": ["./x.json"]}, "state pattern"),  # render matches it as written
    ({"description": "x", "requires": [], "state": ["sessions/"]}, "state pattern"),
])
def test_parse_rejects(data, text):
    with pytest.raises(ComponentError, match=text):
        parse_component("a", data)


def test_parse_normalizes_dest_and_keeps_skills_and_renamed():
    c = parse_component("a", {"description": "x", "requires": [], "skills": {"s": "when"}, "renamed": {"o": "n"},
                              "templates": {"t": {"dest": "./d//x.md", "kind": "seed"}}})
    assert list(c.files) == ["d/x.md"] and c.skills == {"s": "when"} and c.renamed == {"o": "n"}


def test_parse_state_patterns():
    """ADR 0022: runtime files under .claude/angon/state/, `*` marks a per-session family."""
    c = parse_component("a", {"description": "x", "requires": [], "state": ["usage.json", "sessions/*"]})
    assert c.state == ("usage.json", "sessions/*")
    assert parse_component("a", {"description": "x", "requires": []}).state == ()


def test_valid_set_has_no_findings():
    assert validate({"a": comp("a", ["b"]), "b": comp("b"), "c": comp("c", ["a"])}) == []


def test_unknown_requires():
    assert "a: unknown requires 'zz'" in validate({"a": comp("a", ["zz"])})


def test_self_requires():
    assert "a: requires itself" in validate({"a": comp("a", ["a"])})


def test_cycles_show_the_path():
    two = validate({"a": comp("a", ["b"]), "b": comp("b", ["a"])})
    three = validate({"a": comp("a", ["b"]), "b": comp("b", ["c"]), "c": comp("c", ["a"])})
    assert any("requires cycle: a -> b -> a" in x for x in two)
    assert any("requires cycle: a -> b -> c -> a" in x for x in three)


def test_double_owner_and_all_findings_reported():
    f = validate({"a": comp("a", files={"x.md": ("seed", "t")}), "b": comp("b", ["zz"], files={"x.md": ("managed", "u")})})
    assert "file owned by two components: x.md (a, b)" in f
    assert "b: unknown requires 'zz'" in f


def test_normalized_dest_collides_across_components():
    a = parse_component("a", {"description": "x", "requires": [], "templates": {"t": {"dest": "./x.md", "kind": "seed"}}})
    b = parse_component("b", {"description": "x", "requires": [], "templates": {"t": {"dest": "x.md", "kind": "seed"}}})
    assert "file owned by two components: x.md (a, b)" in validate({"a": a, "b": b})


def test_repo_placeholder_dest_collides_only_when_equal():
    ok = validate({"a": comp("a", files={"d/__repo__.md": ("seed", "t")}), "b": comp("b", files={"d/x.md": ("seed", "u")})})
    assert ok == []


def make_tree(tmp_path, comps):
    for name, (data, files) in comps.items():
        d = tmp_path / name
        d.mkdir(parents=True)
        (d / "component.json").write_text(json.dumps(data))
        for rel in files:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("x")


def test_owned_files_convention_dirs_and_missing_template(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": [], "templates": {
        "t.md": {"dest": "docs/t.md", "kind": "seed"}, "gone.md": {"dest": "docs/g.md", "kind": "seed"}}},
        ["skills/s/SKILL.md", "bin/tool.py", "hooks/h.py", "templates/t.md"])})
    c = parse_component("a", json.loads((tmp_path / "a" / "component.json").read_text()))
    files, findings = owned_files([tmp_path / "a"], c)
    assert files[".claude/skills/s/SKILL.md"][0] == "managed"
    assert ".claude/angon/bin/tool.py" in files and ".claude/angon/hooks/h.py" in files
    assert files["docs/t.md"] == ("seed", "templates/t.md")
    assert findings == ["a: template 'templates/gone.md' not found"]


def test_undeclared_template_file_and_code_dir_clash(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": [], "templates": {
        "t.md": {"dest": ".claude/angon/bin/tool.py", "kind": "managed"}}},
        ["templates/t.md", "templates/extra/u.md", "bin/tool.py"])})
    c = parse_component("a", json.loads((tmp_path / "a" / "component.json").read_text()))
    _, findings = owned_files([tmp_path / "a"], c)
    assert "a: template file not declared: templates/extra/u.md" in findings
    assert "a: file owned twice: .claude/angon/bin/tool.py" in findings


def test_githooks_is_not_an_owned_dir(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": []}, ["githooks/pre-push"])})
    c = parse_component("a", {"description": "x", "requires": []})
    assert owned_files([tmp_path / "a"], c) == ({}, [])


def test_load_dir_collects_findings(tmp_path):
    make_tree(tmp_path, {
        "a": ({"description": "x", "requires": ["b"]}, ["bin/same.py"]),
        "b": ({"description": "x", "requires": ["a"]}, ["bin/same.py"])})
    with pytest.raises(ComponentError) as e:
        load_dir(tmp_path)
    assert "requires cycle" in str(e.value) and "owned by two components" in str(e.value)


def test_load_dir_ok(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": []}, []), "b": ({"description": "x", "requires": ["a"]}, [])})
    assert sorted(load_dir(tmp_path)) == ["a", "b"]


def test_owned_files_merges_roots_and_a_local_file_overrides(tmp_path):
    make_tree(tmp_path / "up", {"a": ({"description": "x", "requires": [], "templates": {
        "t.md": {"dest": ".claude/angon/templates/t.md", "kind": "managed"}}}, ["bin/x.py", "templates/t.md"])})
    make_tree(tmp_path / "local", {"a": ({"description": "x", "requires": []}, ["bin/x.py", "bin/y.py",
                                                                                 "templates/t.md", "templates/u.md"])})
    (tmp_path / "local/a/component.json").unlink()
    c = parse_component("a", json.loads((tmp_path / "up/a/component.json").read_text()))
    files, findings = owned_files([tmp_path / "up/a", tmp_path / "local/a"], c)
    assert {".claude/angon/bin/x.py", ".claude/angon/bin/y.py", ".claude/angon/templates/t.md"} <= set(files)
    assert findings == ["a: template file not declared: templates/u.md"]  # the override of bin/x.py is no finding


def test_load_merged_local_component_json_replaces_the_upstream_one_whole(tmp_path):
    make_tree(tmp_path / "up", {"a": ({"description": "up", "requires": [], "skills": {"s": "x"}}, ["skills/s/SKILL.md"]),
                                "b": ({"description": "b", "requires": []}, [])})
    make_tree(tmp_path / "local", {"a": ({"description": "local", "requires": ["b"]}, [])})
    comps = load_merged({"a": [tmp_path / "up/a", tmp_path / "local/a"], "b": [tmp_path / "up/b"]})
    assert comps["a"].description == "local" and comps["a"].requires == ("b",) and comps["a"].skills == {}
    assert ".claude/skills/s/SKILL.md" in comps["a"].files
    with pytest.raises(ComponentError, match="unknown requires 'b'"):
        load_merged({"a": [tmp_path / "up/a", tmp_path / "local/a"]})


def test_the_components_tree_is_valid():
    comps = load_dir(TOOLING / "components")
    assert len(comps) >= 16
    # task #0130: every copied file is a declared template; no seed/ or root/ convention dir is left
    assert sorted(p.relative_to(TOOLING).as_posix() for d in ("seed", "root")
                  for p in (TOOLING / "components").glob(f"*/{d}")) == []
    seeds = {dest for c in comps.values() for dest, (kind, _) in c.files.items() if kind == "seed"}
    assert seeds == {"docs/project-map.md", "Makefile"}
    assert comps["tasks"].files["angon-get-fresh-main.sh"] == ("managed", "templates/angon-get-fresh-main.sh")


def test_every_section_in_the_components_tree_names_a_component():
    """ADR 0022: render dies on an unknown section name only in enabled texts; this catches typos in all of them."""
    import re
    from angon.render.context import CONFIG_SECTIONS
    names = {p.parent.name for p in (TOOLING / "components").glob("*/component.json")} | CONFIG_SECTIONS
    found = {(str(f.relative_to(TOOLING)), n) for root in ("components", "stacks")
             for f in (TOOLING / root).rglob("*.md") for n in re.findall(r"\{\{[#/]([a-z0-9-]+)\}\}", f.read_text())}
    assert found and not [(f, n) for f, n in found if n not in names]
