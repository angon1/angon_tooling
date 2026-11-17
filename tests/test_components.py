import json

import pytest

from angon.components import Component, ComponentError, load_dir, owned_files, parse_component, validate
from conftest import TOOLING


def comp(name, requires=(), optional=(), files=None):
    return Component(name, "d", tuple(requires), tuple(optional), files or {})


def test_parse_minimal_and_templates():
    c = parse_component("a", {"description": "x", "requires": ["b"], "templates": {
        "t.md": {"dest": "docs/__repo__.md", "kind": "seed"}}})
    assert c.requires == ("b",) and c.optional_uses == ()
    assert c.files == {"docs/__repo__.md": ("seed", "templates/t.md")}


@pytest.mark.parametrize("data, text", [
    ({"description": "x"}, "requires"),
    ({"requires": []}, "description"),
    ({"description": "x", "requires": "b"}, "requires"),
    ({"description": "x", "requires": [], "bogus": 1}, "unknown key 'bogus'"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "d", "kind": "weird"}}}, "kind"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "/abs", "kind": "seed"}}}, "dest"),
    ({"description": "x", "requires": [], "templates": {"t": {"dest": "a/../b", "kind": "seed"}}}, "dest"),
])
def test_parse_rejects(data, text):
    with pytest.raises(ComponentError, match=text):
        parse_component("a", data)


def test_valid_set_has_no_findings():
    assert validate({"a": comp("a", ["b"], ["c"]), "b": comp("b"), "c": comp("c", [], ["a"])}) == []


def test_unknown_requires_and_optional():
    f = validate({"a": comp("a", ["zz"], ["yy"])})
    assert "a: unknown requires 'zz'" in f and "a: unknown optional_uses 'yy'" in f


def test_self_and_overlap():
    f = validate({"a": comp("a", ["a"]), "b": comp("b", ["c"], ["c"]), "c": comp("c")})
    assert any("a: requires itself" in x for x in f)
    assert any("b: 'c' is in requires and optional_uses" in x for x in f)


def test_cycles_show_the_path():
    two = validate({"a": comp("a", ["b"]), "b": comp("b", ["a"])})
    three = validate({"a": comp("a", ["b"]), "b": comp("b", ["c"]), "c": comp("c", ["a"])})
    assert any("requires cycle: a -> b -> a" in x for x in two)
    assert any("requires cycle: a -> b -> c -> a" in x for x in three)


def test_double_owner_and_all_findings_reported():
    f = validate({"a": comp("a", files={"x.md": ("seed", "t")}), "b": comp("b", ["zz"], files={"x.md": ("managed", "u")})})
    assert "file owned by two components: x.md (a, b)" in f
    assert "b: unknown requires 'zz'" in f


def test_repo_placeholder_dest_collides_only_when_equal():
    ok = validate({"a": comp("a", files={"d/__repo__.md": ("seed", "t")}), "b": comp("b", files={"d/x.md": ("seed", "u")})})
    assert ok == []


def make_tree(tmp_path, comps):
    for name, (data, files) in comps.items():
        d = tmp_path / name
        d.mkdir()
        (d / "component.json").write_text(json.dumps(data))
        for rel in files:
            (d / rel).parent.mkdir(parents=True, exist_ok=True)
            (d / rel).write_text("x")


def test_owned_files_convention_dirs_and_missing_template(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": [], "templates": {
        "t.md": {"dest": "docs/t.md", "kind": "seed"}, "gone.md": {"dest": "docs/g.md", "kind": "seed"}}},
        ["skills/s/SKILL.md", "bin/tool.py", "hooks/h.py", "templates/t.md"])})
    c = parse_component("a", json.loads((tmp_path / "a" / "component.json").read_text()))
    files, findings = owned_files(tmp_path / "a", c)
    assert files[".claude/skills/s/SKILL.md"][0] == "managed"
    assert ".claude/angon/bin/tool.py" in files and ".claude/angon/hooks/h.py" in files
    assert files["docs/t.md"] == ("seed", "templates/t.md")
    assert findings == ["a: template 'templates/gone.md' not found"]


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


def from_module(mdir):
    """Today's module.json + directory layout as a Component (test-only adapter, goes away with module.json)."""
    meta = json.loads((mdir / "module.json").read_text())
    dests = {"skills": ".claude/skills", "agents": ".claude/agents", "rules": ".claude/rules",
             "bin": ".claude/angon/bin", "hooks": ".claude/angon/hooks",
             "templates": ".claude/angon/templates", "root": ".", "seed": "."}
    files = {}
    for entry, dest in dests.items():
        root = mdir / entry
        for src in sorted(root.rglob("*")) if root.is_dir() else []:
            if src.is_file() and "__pycache__" not in src.parts:
                files[str(dest + "/" + str(src.relative_to(root))).removeprefix("./")] = (
                    "seed" if entry == "seed" else "managed", str(src.relative_to(mdir)))
    return Component(mdir.name, meta["description"], tuple(meta.get("requires", [])), (), files)


def test_every_module_json_maps_cleanly():
    mods = {p.parent.name: from_module(p.parent) for p in sorted((TOOLING / "modules").glob("*/module.json"))}
    assert len(mods) == 15
    assert validate(mods) == []
