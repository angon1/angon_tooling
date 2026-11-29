"""Every recipes/<name>/ is well formed and renders as a project skill on the shop fixture (task #0163)."""
import json
import os
import re
import sys

import pytest

import make_fixture as mf
from conftest import TOOLING, run

RECIPES = TOOLING / "recipes"
SAMPLE = {"component": "shop-skills", "skill-name": "shop-run", "routing-row": "run the shop check",
          "description": "Run the shop check", "repo": "api", "command": "python3 export_openapi.py",
          "server": "demo", "tool": "ping"}
PLACEHOLDER = re.compile(r"<([a-z][a-z-]*)>")


def recipe_problems(root):
    """One problem string per recipe dir under root that lacks its frontmatter keys or files/."""
    problems = []
    for d in sorted(p for p in root.iterdir() if p.is_dir()):
        readme = d / "README.md"
        head = readme.read_text().split("---")[1] if readme.is_file() and readme.read_text().startswith("---") else ""
        missing = [k for k in ("name", "description", "signal") if not re.search(rf"^{k}: \S", head, re.M)]
        if missing:
            problems.append(f"recipe {d.name}: README.md frontmatter lacks {', '.join(missing)}")
        if not any(p.is_file() for p in (d / "files").rglob("*")):
            problems.append(f"recipe {d.name}: no files/ skeleton")
    return problems


def fill(text):
    return PLACEHOLDER.sub(lambda m: SAMPLE[m.group(1)], text)


def test_every_recipe_is_well_formed():
    assert [d.name for d in RECIPES.iterdir() if d.is_dir()], "no recipes"
    assert recipe_problems(RECIPES) == []


def test_a_broken_recipe_fails_naming_it(tmp_path):
    (tmp_path / "no-files").mkdir()
    (tmp_path / "no-files/README.md").write_text("---\nname: no-files\ndescription: d\nsignal: s\n---\n")
    (tmp_path / "no-head/files").mkdir(parents=True)
    (tmp_path / "no-head/files/x").write_text("x")
    (tmp_path / "no-head/README.md").write_text("# no frontmatter\n")
    assert recipe_problems(tmp_path) == ["recipe no-files: no files/ skeleton",
                                         "recipe no-head: README.md frontmatter lacks name, description, signal"]


@pytest.fixture(scope="module")
def isolated_git(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    saved = {k: os.environ.get(k) for k in ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_NOSYSTEM")}
    os.environ.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    yield
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


@pytest.mark.parametrize("recipe", sorted(p.name for p in RECIPES.iterdir() if p.is_dir()))
def test_recipe_renders_as_a_project_skill(recipe, tmp_path, isolated_git):
    proj = mf.make_fixture(tmp_path / "p", render=True)["project_dir"]
    for src in sorted((RECIPES / recipe / "files").rglob("*")):
        if src.is_file():
            dest = proj / fill(str(src.relative_to(RECIPES / recipe / "files")))
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_text(fill(src.read_text()))
    assert not [p for p in (proj / "angon_local").rglob("*") if PLACEHOLDER.search(str(p.relative_to(proj)))]
    cfg = json.loads((proj / ".claude/angon.config.json").read_text())
    cfg["components"] = cfg.get("components", []) + [SAMPLE["component"]]
    draft = proj / "notes/angon.config.draft.json"  # the documented path: draft -> apply-config -> render
    draft.parent.mkdir(exist_ok=True)
    draft.write_text(json.dumps(cfg, indent=2))
    angon = lambda *args: run([sys.executable, str(TOOLING / "scripts/angon.py"), "--project-dir", str(proj), *args], cwd=proj)
    assert "updated from notes/angon.config.draft.json" in angon("apply-config", str(draft)).stdout
    render = lambda: angon("render")
    render()
    skill = proj / ".claude/skills" / SAMPLE["skill-name"] / "SKILL.md"
    assert skill.is_file() and f"name: {SAMPLE['skill-name']}" in skill.read_text()
    assert f"| `/{SAMPLE['skill-name']}` | {SAMPLE['routing-row']} |" in (proj / "CLAUDE.md").read_text()
    before = skill.read_text()
    out = render()
    assert "0 written/updated, 0 removed" in out.stdout
    assert skill.read_text() == before
