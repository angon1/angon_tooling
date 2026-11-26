"""Adopt/wizard propose monorepo parts (ADR 0026, task #0172)."""
import json

import pytest

from angon.config import discover
from angon.config.discover import guess_test_command, propose_parts, subprojects
from angon.render.context import load_stacks
from conftest import git_repo
from test_wizard import DRAFT, drive, written

MONO = {
    "backend/pyproject.toml": "[project]\nname='b'\ndependencies=['fastapi']\n", "backend/uv.lock": "",
    "frontend/package.json": '{"scripts": {"test": "vitest"}, "dependencies": {"react": "19"}}',
    "docs/README.md": "x",
}


def discovered(project):
    return json.loads(project.angon("discover").stdout)["repos"][0]


def test_two_subprojects_are_proposed_as_parts(project):
    git_repo(project.root / "mono", MONO)
    repo = discovered(project)
    assert [(p["name"], p["path"], p["test_command"]) for p in repo["parts"]] == [
        ("mono-backend", "mono/backend", "uv run pytest"), ("mono-frontend", "mono/frontend", "npm test")]
    back, front = repo["parts"]
    assert {"python", "uv", "fastapi"} <= set(back["tech"]) and "python-uv" in back["suggested_stacks"]
    assert {"node", "react"} <= set(front["tech"])
    assert "root_manifest" not in repo


@pytest.mark.parametrize("files", [
    {"pyproject.toml": "[project]\nname='a'\n"},
    {"pyproject.toml": "[project]\nname='a'\n", "web/package.json": "{}"},
])
def test_below_two_subprojects_the_repo_stays_one_entry(project, files):
    git_repo(project.root / "svc", files)
    assert "parts" not in discovered(project)


def test_a_root_manifest_is_never_a_part_next_to_its_subprojects(project):
    git_repo(project.root / "mono", {**MONO, "package.json": '{"workspaces": ["frontend"]}'})
    repo = discovered(project)
    assert [p["path"] for p in repo["parts"]] == ["mono/backend", "mono/frontend"]
    assert repo["root_manifest"] is True


def test_a_dir_without_a_manifest_is_scanned_one_level_deeper(tmp_path):
    for rel in ("apps/web/package.json", "apps/api/go.mod", "packages/web/package.json", "tools/package.json",
                "apps/web/sub/pyproject.toml", "node_modules/x/package.json", "docs/a/b/package.json"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("{}")
    assert [str(d.relative_to(tmp_path)) for d in subprojects(tmp_path)] == [
        "apps/api", "apps/web", "packages/web", "tools"]
    names = [(p["name"], p["path"]) for p in propose_parts(tmp_path, load_stacks())]
    mono = tmp_path.name
    assert names == [(f"{mono}-api", f"{mono}/apps/api"), (f"{mono}-apps-web", f"{mono}/apps/web"),
                     (f"{mono}-packages-web", f"{mono}/packages/web"), (f"{mono}-tools", f"{mono}/tools")]


@pytest.mark.parametrize("files, command", [
    ({"package.json": '{"scripts": {"test": "jest"}}'}, "npm test"),
    ({"package.json": '{"scripts": {"test": "jest"}}', "pnpm-lock.yaml": ""}, "pnpm test"),
    ({"package.json": '{"scripts": {"test": "jest"}}', "yarn.lock": ""}, "yarn test"),
    ({"package.json": '{"scripts": {"dev": "vite"}}'}, None),
    ({"pyproject.toml": "", "uv.lock": ""}, "uv run pytest"),
    ({"pyproject.toml": "", "poetry.lock": ""}, "poetry run pytest"),
    ({"requirements.txt": ""}, "pytest"),
    ({"go.mod": ""}, "go test ./..."),
    ({"Cargo.toml": ""}, "cargo test"),
    ({"pom.xml": ""}, "mvn test"),
    ({"build.gradle": "", "gradlew": ""}, "./gradlew test"),
    ({"build.gradle": ""}, "gradle test"),
    ({"README.md": ""}, None),
])
def test_guess_test_command(tmp_path, files, command):
    for rel, content in files.items():
        (tmp_path / rel).write_text(content)
    assert guess_test_command(tmp_path) == command


def test_the_wizard_drafts_the_parts_and_the_draft_passes_apply_config(project):
    git_repo(project.root / "mono", MONO)
    _, out = drive(project.root, [], preset="recommended")
    repos = written(project)["repos"]
    assert [(r["name"], r["path"], r.get("test_command")) for r in repos] == [
        ("mono-backend", "mono/backend", "uv run pytest"), ("mono-frontend", "mono/frontend", "npm test")]
    assert "mono: 2 parts (mono/backend, mono/frontend)" in out
    assert "created from notes/angon.config.draft.json" in project.angon("apply-config", str(project.root / DRAFT)).stdout
