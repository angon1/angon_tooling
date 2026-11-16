import os
import subprocess
import sys

import pytest

from conftest import TOOLING, run

sys.path.insert(0, str(TOOLING / "scripts"))
import make_fixture as mf  # noqa: E402

REPOS = ("api", "web", "worker")


@pytest.fixture(scope="module")
def isolated_git(tmp_path_factory):
    """No user git config can leak into (or be changed by) the fixture build."""
    home = tmp_path_factory.mktemp("home")
    saved = {k: os.environ.get(k) for k in ("HOME", "GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG_NOSYSTEM")}
    os.environ.update(HOME=str(home), GIT_CONFIG_GLOBAL=str(home / "gitconfig"), GIT_CONFIG_NOSYSTEM="1")
    yield home
    for k, v in saved.items():
        os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)


@pytest.fixture(scope="module")
def built(tmp_path_factory, isolated_git):
    return mf.make_fixture(tmp_path_factory.mktemp("shop") / "p", render=True)


def unittest_in(repo):
    return run([sys.executable, "-m", "unittest", "discover", "-s", "tests", "-t", "."],
               cwd=repo, env={"PYTHONDONTWRITEBYTECODE": "1"})


def test_repos_are_git_repos_with_one_clean_commit(built):
    for name, path in built["repos"].items():
        assert run(["git", "-C", str(path), "status", "--porcelain"]).stdout == ""
        log = run(["git", "-C", str(path), "log", "--format=%an|%s"]).stdout.split("\n")[:-1]
        assert log == ["fixture|initial"], name
    assert set(built["repos"]) == set(REPOS)


def test_global_git_config_untouched(built, isolated_git):
    assert not (isolated_git / "gitconfig").exists()


def test_web_contract_copy_equals_api_source(built):
    r = built["repos"]
    assert (r["web"] / "openapi/api.openapi.json").read_bytes() == (r["api"] / "openapi.json").read_bytes()
    assert run([sys.executable, "scripts/sync_contract.py", "--check"], cwd=r["web"]).returncode == 0


def test_each_repo_tests_pass(built):
    for path in built["repos"].values():
        unittest_in(path)


def test_generated_files_are_current(built):
    r = built["repos"]
    run([sys.executable, "export_openapi.py", "--check"], cwd=r["api"])
    run([sys.executable, "gen_types.py", "--check"], cwd=r["web"])


def test_route_change_is_detected_as_drift(built, tmp_path):
    p = mf.make_fixture(tmp_path / "p")
    app = p["repos"]["api"] / "app.py"
    app.write_text(app.read_text().replace('("get", "/items", "list_items"', '("get", "/products", "list_items"'))
    assert run([sys.executable, "export_openapi.py", "--check"], cwd=p["repos"]["api"], check=False).returncode == 1
    run([sys.executable, "export_openapi.py"], cwd=p["repos"]["api"])
    assert run([sys.executable, "scripts/sync_contract.py", "--check"], cwd=p["repos"]["web"], check=False).returncode == 1
    run([sys.executable, "scripts/sync_contract.py"], cwd=p["repos"]["web"])
    assert run([sys.executable, "gen_types.py", "--check"], cwd=p["repos"]["web"], check=False).returncode == 1
    run([sys.executable, "gen_types.py"], cwd=p["repos"]["web"])
    run([sys.executable, "scripts/sync_contract.py", "--check"], cwd=p["repos"]["web"])
    unittest_in(p["repos"]["web"])


def test_sync_contract_source_option(built, tmp_path):
    other = tmp_path / "other.json"
    other.write_text("{}")
    web = built["repos"]["web"]
    assert run([sys.executable, "scripts/sync_contract.py", "--check", "--source", str(other)], cwd=web,
               check=False).returncode == 1


def test_install_and_render(built):
    root = built["project_dir"]
    assert (root / ".claude/skills/angon-init/SKILL.md").exists()
    for rel in ("CLAUDE.md", ".claude/agents/angon-web-specialist.md", "tasks/tasks_map.json"):
        assert (root / rel).exists(), rel
    out = run([sys.executable, str(TOOLING / "scripts/angon.py"), "--project-dir", str(root), "render"]).stdout
    assert "0 written/updated, 0 removed" in out


def test_without_render_stays_installed_only(tmp_path):
    p = mf.make_fixture(tmp_path / "p")["project_dir"]
    assert (p / ".claude/skills/angon-init").is_dir() and not (p / "CLAUDE.md").exists()


def test_non_empty_target_is_refused(built, tmp_path):
    with pytest.raises(FileExistsError):
        mf.make_fixture(built["project_dir"])
    (tmp_path / "x").write_text("")
    assert mf.main([str(tmp_path)]) == 1


def test_builds_are_deterministic(built, tmp_path):
    p = mf.make_fixture(tmp_path / "p")
    for name in REPOS:
        sha = lambda d: run(["git", "-C", str(d), "rev-parse", "HEAD"]).stdout
        assert sha(p["repos"][name]) == sha(built["repos"][name])


def test_bare_has_same_repos_and_no_tooling(built, tmp_path):
    p = mf.make_fixture(tmp_path / "p", bare=True)
    root = p["project_dir"]
    assert sorted(x.name for x in root.iterdir()) == sorted(REPOS)
    sha = lambda d: run(["git", "-C", str(d), "rev-parse", "HEAD"]).stdout
    for name in REPOS:
        assert sha(p["repos"][name]) == sha(built["repos"][name])


def test_bare_with_render_is_rejected(tmp_path, capsys):
    with pytest.raises(ValueError):
        mf.make_fixture(tmp_path / "a", render=True, bare=True)
    with pytest.raises(SystemExit) as e:
        mf.main([str(tmp_path / "b"), "--bare", "--render"])
    assert e.value.code == 2
