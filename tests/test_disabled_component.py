"""A disabled component leaves nothing behind (exit criterion Z8, ADR 0022): render every upstream component, then the
same set without one component and the components that require it; nothing of them may remain."""
import json
import re
from fnmatch import fnmatchcase

import pytest

from angon.components import CODE_DIRS, load_dir
from conftest import TOOLING, git_repo

COMPONENTS = load_dir(TOOLING / "components")
OPTIONAL = sorted(set(COMPONENTS) - {"core"})
# core's setup skills offer every package by name on purpose: the user picks the packages there
SETUP_SKILLS = ("angon-init", "angon-adopt", "angon-start", "angon-get-setup-script")
ALIASES = ("api", "web")
REPOS = [
    {"name": "svc-api", "alias": "api", "path": "svc-api", "description": "API", "tech": ["python"],
     "stacks": ["python-uv"], "test_command": "uv run pytest", "spec": "openspec"},
    {"name": "svc-web", "alias": "web", "path": "svc-web", "description": "Web", "tech": ["react"],
     "stacks": ["react-vite-ts"], "test_command": "npm test"},
]
DATABASES = {"local": {"engine": "postgres", "local": True, "access": "read_write", "url_env": "DATABASE_URL",
                       "owner_repo": "api"}}
STATE = ".claude/angon/state"


def without(name):
    """`name` plus every component that requires it, transitively."""
    out, grew = {name}, True
    while grew:
        grew = False
        for n, c in COMPONENTS.items():
            if n not in out and out & set(c.requires):
                out.add(n)
                grew = True
    return out


# outputs that code writes for a component, not a file of its tree (angon/render/plan.py)
GENERATED = {"db": {"docs/db/"}}
# the git hooks render installs in a branch repo, and the components each one needs (angon/render/githooks.py)
GIT_HOOKS = {"pre-push": {"git-guard"}, "commit-msg": {"git-guard"}, "pre-commit": {"git-guard", "tasks"}}


def markers(names):
    """Names an enabled text would use to point at these components: skills, agents, rules, bin and hook files,
    managed template destinations and code-generated outputs."""
    out = set()
    for name in names:
        out |= set(COMPONENTS[name].skills) | GENERATED.get(name, set())
        for dest, (kind, src) in COMPONENTS[name].files.items():
            entry = next((e for e, d in CODE_DIRS.items() if dest.startswith(d + "/")), None)
            if entry in ("agents", "rules"):
                out |= {dest.rsplit("/", 1)[-1].removesuffix(".md").replace("__repo__", a) for a in ALIASES}
            elif entry in ("bin", "hooks"):
                out.add(dest.rsplit("/", 1)[-1])
            elif kind == "managed" and src.startswith("templates/"):
                out.add(dest)
    return out


def named(marker, text):
    """`marker` as a whole name: not part of a longer name (`angon-ops` is not in `angon-ops-setup`)."""
    right = "" if marker.endswith("/") else r"(?![\w-])"
    return re.search(r"(?<![\w-])" + re.escape(marker) + right, text) is not None


def manifest(project):
    return set(json.loads(project.read(".claude/angon/manifest.json"))["files"])


def render(project, names):
    project.config(packages=[], components=sorted(names), repos=REPOS, databases=DATABASES)
    return project.angon("render").stdout


@pytest.mark.parametrize("name", OPTIONAL)
def test_a_disabled_component_leaves_nothing(project, name):
    for repo in REPOS:
        git_repo(project.root / repo["path"])
    render(project, COMPONENTS)
    first = manifest(project)
    pycs = {}
    for rel in first:
        if rel.startswith((".claude/angon/bin/", ".claude/angon/hooks/")) and rel.endswith(".py"):
            pyc = project.root / rel.rsplit("/", 1)[0] / "__pycache__" / (rel.rsplit("/", 1)[1][:-3] + ".cpython-313.pyc")
            pyc.parent.mkdir(exist_ok=True)
            pyc.write_bytes(b"")
            pycs[rel] = pyc
    state = {p.replace("*", "s1") for c in COMPONENTS.values() for p in c.state}
    for rel in state:
        (project.root / STATE / rel).parent.mkdir(parents=True, exist_ok=True)
        (project.root / STATE / rel).write_text("{}")

    gone = without(name)
    kept = set(COMPONENTS) - gone
    out = render(project, kept)
    now = manifest(project)

    assert not [rel for rel in first - now if (project.root / rel).exists()]
    assert not [str(pyc) for rel, pyc in pycs.items() if rel not in now and pyc.exists()]
    declared = [p for n in kept for p in COMPONENTS[n].state]
    assert {rel for rel in state if (project.root / STATE / rel).exists()} == {
        rel for rel in state if any(fnmatchcase(rel, p) for p in declared)}
    found = []
    for rel in sorted(now):
        if "/lib/" in rel or any(f"/skills/{s}/" in rel for s in SETUP_SKILLS):
            continue
        text = (project.root / rel).read_text(errors="replace")
        found += [f"{rel}: {m}" for m in sorted(markers(gone)) if named(m, text)]
    assert not found, "\n".join(found)
    for repo in REPOS:
        hooks = project.root / repo["path"] / ".git/hooks"
        assert {h for h in GIT_HOOKS if (hooks / h).exists()} == {h for h, need in GIT_HOOKS.items() if need <= kept}
    claude = project.read("CLAUDE.md")
    for n in gone:
        fragment = TOOLING / "components" / n / "claude.md"
        if fragment.exists():
            heading = next(line for line in fragment.read_text().splitlines() if line.startswith("## "))
            assert heading not in claude, heading
    seeds = [(n, dest) for n in sorted(gone) for dest, (kind, _) in COMPONENTS[n].files.items() if kind == "seed"]
    for n, dest in seeds:
        assert (project.root / dest).exists(), dest
        assert f"kept (project-owned): {dest} — seeded by {n}" in out
