"""Monorepo v1 end to end (ADR 0026, task #0173): one git repo `mono` with two parts, apps/api and apps/web, each
with its own manifest. Render, the scheduler, the part-scoped gate and a contract between the parts."""
import json

import pytest

from angon.contracts import check as ck
from angon.tasks import gate, ops, store
from conftest import git_repo
from test_contracts_check import SPEC, SPEC2, branch, commit

PARTS = [
    {"name": "mono-api", "alias": "api", "path": "mono/apps/api", "tech": ["python"], "stacks": ["python-uv"],
     "test_command": "true"},
    {"name": "mono-web", "alias": "web", "path": "mono/apps/web", "tech": ["react"], "stacks": ["react-vite-ts"],
     "test_command": "true"},
]
CONTRACTS = {"items": {"type": "openapi", "provider": "api", "source": "openapi.json",
                       "consumers": [{"repo": "web", "copy": "api.json"}]}}


@pytest.fixture
def mono(project):
    git_repo(project.root / "mono", {"apps/api/pyproject.toml": "[project]\nname = 'api'\n",
                                     "apps/api/openapi.json": SPEC, "apps/api/src/app.py": "x = 1\n",
                                     "apps/web/package.json": '{"name": "web"}\n', "apps/web/api.json": SPEC,
                                     "apps/web/src/app.ts": "export {}\n"})
    project.config(components=["core", "tasks", "specialists"], conventions={"base_branch": "main"},
                   repos=[dict(r) for r in PARTS], contracts=CONTRACTS)
    project.angon("render")
    return project


def new(project, slug, repos, status="planned"):
    project.tasks("new", "--slug", slug, "--type", "feature", "--status", status, "--repos", repos)


def test_render_gives_each_part_a_specialist_and_a_path_rule(mono):
    for alias, path in (("api", "mono/apps/api"), ("web", "mono/apps/web")):
        assert mono.exists(f".claude/agents/angon-{alias}-specialist.md")
        assert f'  - "{path}/**"' in mono.read(f".claude/rules/angon-repo-{alias}.md")


def test_next_holds_a_task_on_the_other_part_of_the_root(mono):
    new(mono, "a", "api", status="in_progress")
    new(mono, "b", "web")
    out = json.loads(mono.tasks("next").stdout)
    assert out["held"] == {"0002": "git root mono busy (0001 in progress)"}


def test_the_gate_of_a_part_ignores_a_change_in_the_other_part(mono):
    root = mono.root
    meta = ops.new_task(root / "tasks", root, slug="a", type="feature", repos=["mono-api"])
    branch(root / "mono", meta["branch"])
    (root / "mono/apps/api/src/app.py").write_text("x = 2\n")
    (root / "mono/apps/web/src/app.ts").write_text("export const y = 1\n")
    commit(root / "mono")
    cfg = store.load_config(root)
    meta = store.read_meta(store.find_task(root / "tasks", "1"))
    assert gate.changed_paths(root, cfg, meta) == {"mono-api": ["src/app.py"]}
    assert ops.test_task(root / "tasks", root, "1")["ok"]


def test_a_contract_between_two_parts(mono):
    root = mono.root
    cfg = store.load_config(root)
    assert ck.binding_check(root, cfg) == {"items": {"mono-web": "ok"}}
    (root / "mono/apps/api/openapi.json").write_text(SPEC2)
    commit(root / "mono")
    assert ck.binding_check(root, store.load_config(root)) == {"items": {"mono-web": "drift"}}
