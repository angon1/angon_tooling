import json
import shutil

import pytest

from angon.components import Component, ComponentError, load_dir, owned_files, parse_component, validate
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
])
def test_parse_rejects(data, text):
    with pytest.raises(ComponentError, match=text):
        parse_component("a", data)


def test_parse_normalizes_dest_and_keeps_skills_and_renamed():
    c = parse_component("a", {"description": "x", "requires": [], "skills": {"s": "when"}, "renamed": {"o": "n"},
                              "templates": {"t": {"dest": "./d//x.md", "kind": "seed"}}})
    assert list(c.files) == ["d/x.md"] and c.skills == {"s": "when"} and c.renamed == {"o": "n"}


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


def test_undeclared_template_file_and_code_dir_clash(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": [], "templates": {
        "t.md": {"dest": ".claude/angon/bin/tool.py", "kind": "managed"}}},
        ["templates/t.md", "templates/extra/u.md", "bin/tool.py"])})
    c = parse_component("a", json.loads((tmp_path / "a" / "component.json").read_text()))
    _, findings = owned_files(tmp_path / "a", c)
    assert "a: template file not declared: templates/extra/u.md" in findings
    assert "a: file owned twice: .claude/angon/bin/tool.py" in findings


def test_githooks_is_not_an_owned_dir(tmp_path):
    make_tree(tmp_path, {"a": ({"description": "x", "requires": []}, ["githooks/pre-push"])})
    c = parse_component("a", {"description": "x", "requires": []})
    assert owned_files(tmp_path / "a", c) == ({}, [])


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


def component_json(mdir):
    """Rehearsal of the M5 conversion: today's module.json + dirs as a component.json dict, with
    templates/ and root/ managed and seed/ seed, dests as render computes them (scripts/angon.py plan_outputs)."""
    data = json.loads((mdir / "component.json").read_text())
    data.setdefault("requires", [])
    templates = {}
    for entry, dest, kind in (("templates", ".claude/angon/templates/", "managed"), ("root", "", "managed"),
                              ("seed", "", "seed")):
        base = mdir / entry
        for src in sorted(base.rglob("*")) if base.is_dir() else []:
            if src.is_file() and "__pycache__" not in src.parts:
                rel = src.relative_to(base).as_posix()
                assert rel not in templates, f"{mdir.name}: {rel} in two template dirs"
                templates[rel] = {"dest": dest + rel, "kind": kind}
    data["templates"] = templates
    return data


def converted_tree(tmp_path, mdir, data):
    """The module as a component dir: code dirs as they are, templates/root/seed files under templates/."""
    dst = tmp_path / mdir.name
    for entry in ("skills", "agents", "rules", "bin", "hooks"):
        if (mdir / entry).is_dir():
            shutil.copytree(mdir / entry, dst / entry, ignore=shutil.ignore_patterns("__pycache__"))
    for rel in data["templates"]:
        src = next(p for e in ("templates", "root", "seed") if (p := mdir / e / rel).is_file())
        (dst / "templates" / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, dst / "templates" / rel)
    return dst


def test_every_module_json_converts_cleanly(tmp_path):
    dirs = sorted(p.parent for p in (TOOLING / "components").glob("*/component.json"))
    assert dirs
    comps = {}
    for mdir in dirs:
        data = component_json(mdir)
        c = parse_component(mdir.name, data)
        files, findings = owned_files(converted_tree(tmp_path, mdir, data), c)
        assert findings == []
        comps[mdir.name] = Component(c.name, c.description, c.requires, c.skills, c.renamed, files)
    assert validate(comps) == []
