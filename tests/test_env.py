import json
import os
import stat
import subprocess
import sys

import pytest

from conftest import TWO_REPOS, git_repo
from guard_variants import ENV_GUARD_ROWS, ENV_MODE_ROWS, check_row, guard_event


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {".env.example": "DATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\n",
                                        ".gitignore": ".env\n"})
    git_repo(project.root / "svc-web")
    project.config(components=["core", "env"], repos=TWO_REPOS,
                   system_env={"qa_db_url": "QA_DB_URL", "maps_key": "MAPS_API_KEY"})
    project.angon("render")
    return project


def envrun(proj, *args, check=True, env=None):
    proc = subprocess.run([str(proj.root / ".claude/angon/bin/envrun"), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and proc.returncode not in (0, 1):
        raise AssertionError(proc.stderr)
    return proc


def test_no_envs_dir_and_system_env_names_on_demand(proj):
    """Task #0139: the system env names are listed by `envrun --system`, not in the always-loaded CLAUDE.md."""
    assert not proj.exists("envs")
    claude = proj.read("CLAUDE.md")
    assert "QA_DB_URL" not in claude and "envs/" not in claude and "envrun --help" in claude
    assert "QA_DB_URL: MISSING (system_env.qa_db_url)" in envrun(proj, "--system").stdout
    rule = proj.read(".claude/rules/angon-env.md")
    assert "Missing variable" in rule and "envrun --sync" in rule


def test_check_says_what_to_do_with_missing_names(proj):
    (proj.root / "svc-api/.env").write_text("DATABASE_URL=x\n")
    out = envrun(proj, "--check", "api")
    assert out.returncode == 1 and "missing ['API_KEY']" in out.stdout
    assert "run `envrun --sync api`" in out.stdout and "fills in a real secret" in out.stdout
    (proj.root / "svc-api/.env").write_text("DATABASE_URL=x\nAPI_KEY=y\n")
    assert "--sync" not in envrun(proj, "--check", "api").stdout


def test_sync_creates_repo_dotenv_check_names_and_run(proj):
    assert envrun(proj, "--check", "api").returncode == 1               # no .env yet
    out = envrun(proj, "--sync", "api").stdout
    assert "svc-api/.env: created; added ['DATABASE_URL', 'API_KEY']" in out and "still empty" in out
    f = proj.root / "svc-api/.env"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    assert f.read_text() == "DATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\n"
    f.write_text(f.read_text().replace("API_KEY=", "API_KEY='s3cret value'"))
    assert envrun(proj, "--check", "svc-api").returncode == 0           # repo name works too
    names = envrun(proj, "--names", "api").stdout
    assert "API_KEY=<set>" in names and "s3cret" not in names
    run = envrun(proj, "api", "--", sys.executable, "-c",
                 "import os; print(os.environ['API_KEY'] == 's3cret value', os.environ['FROM_SHELL'])",
                 env={"FROM_SHELL": "1"}).stdout
    assert run.strip() == "True 1"
    assert envrun(proj, "nope", "--", "true", check=False).returncode == 2
    assert envrun(proj, "--export", "api", check=False).returncode != 0  # gone: values are never printed


def test_sync_fills_empty_names_and_keeps_set_values(proj):
    f = proj.root / "svc-api/.env"
    f.write_text("# mine\nDATABASE_URL=\nAPI_KEY=\nOWN=x\n")
    out = envrun(proj, "--sync", "api").stdout
    assert "filled empty ['DATABASE_URL']" in out and "added nothing" in out
    assert f.read_text() == "# mine\nDATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\nOWN=x\n"
    f.write_text("DATABASE_URL=postgresql://real/db\n")
    envrun(proj, "--sync", "api")
    assert f.read_text().startswith("DATABASE_URL=postgresql://real/db\n")


def test_sync_refuses_a_dotenv_git_does_not_ignore(proj):
    (proj.root / "svc-web/.env.example").write_text("X=1\n")
    out = envrun(proj, "--sync", "web")
    assert out.returncode == 1 and "is not ignored by git" in out.stderr
    assert not (proj.root / "svc-web/.env").exists()


def test_system_names_are_checked_without_values(proj):
    out = envrun(proj, "--system", env={"QA_DB_URL": "postgresql://qa-secret"})
    assert out.returncode == 1
    assert "QA_DB_URL: <set> (system_env.qa_db_url)" in out.stdout
    assert "MAPS_API_KEY: MISSING (system_env.maps_key)" in out.stdout and "~/.bashrc" in out.stdout
    assert "qa-secret" not in out.stdout


@pytest.mark.parametrize("row", ENV_GUARD_ROWS, ids=lambda row: row.id)
def test_env_guard(proj, row):
    (proj.root / "svc-api/.env").write_text("DATABASE_URL=postgresql://localhost/dev\nexport API_KEY=x\n")
    check_row(proj, "env_guard.py", guard_event(proj.root, row, with_cwd=False), row.expect)


def test_settings(proj):
    s = json.loads(proj.read(".claude/settings.json"))
    assert "Read(./**/.env)" in s["permissions"]["deny"]
    assert "Bash(.claude/angon/bin/envrun --system)" in s["permissions"]["allow"]
    env_hook = [h for h in s["hooks"]["PreToolUse"] if "env_guard.py" in h["hooks"][0]["command"]]
    assert env_hook[0]["matcher"].startswith("Bash|Read")


def test_prune_lists_then_removes_names_not_in_example(proj):
    f = proj.root / "svc-api/.env"
    f.write_text("# mine\nDATABASE_URL=x\nAPI_KEY=k\nexport OLD_TOKEN=secret-old\nLEGACY=1\n")
    out = envrun(proj, "--prune", "api").stdout
    assert "['OLD_TOKEN', 'LEGACY']" in out and "--yes" in out and "secret-old" not in out
    assert "LEGACY" in f.read_text()  # dry run
    assert "removed ['OLD_TOKEN', 'LEGACY']" in envrun(proj, "--prune", "api", "--yes").stdout
    assert f.read_text() == "# mine\nDATABASE_URL=x\nAPI_KEY=k\n"
    assert "nothing to prune" in envrun(proj, "--prune", "api").stdout


# env access modes (task 0048, ADR 0007)
MODE_CONFIGS = {
    # project default forbidden; api allowed, web local
    "A": ({}, {"api": "allowed", "web": "local"}),
    # project default allowed; api forbidden, web inherits allowed
    "B": ({"access": "allowed"}, {"api": "forbidden"}),
    # everything allowed
    "C": ({"access": "allowed"}, {}),
}


def set_modes(proj, which):
    env, overrides = MODE_CONFIGS[which]
    repos = [dict(r, **({"env_access": overrides[r["alias"]]} if r["alias"] in overrides else {}))
             for r in TWO_REPOS]
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    cfg["repos"] = repos
    if env:
        cfg["env"] = env
    (proj.root / ".claude/angon.config.json").write_text(json.dumps(cfg))


@pytest.fixture
def modes(proj):
    (proj.root / "svc-api/.env").write_text("DATABASE_URL=postgresql://localhost/dev\nexport API_KEY=x\n")
    (proj.root / "svc-web/.env").write_text("WEB_KEY=w\n")
    (proj.root / "svc-web/.gitignore").write_text(".env\n.env.local\n")
    return proj


@pytest.mark.parametrize("row", ENV_MODE_ROWS, ids=lambda row: row.id)
def test_env_guard_modes(modes, row):
    set_modes(modes, row.cfg)
    check_row(modes, "env_guard.py", guard_event(modes.root, row), row.expect)


def test_glob_words_need_no_filesystem(modes):
    """S2 (task 0050): a glob word is judged by its name, never expanded: no walk, decisions do not depend on files."""
    import time
    hook = modes.root / ".claude/angon/hooks/env_guard.py"
    assert "import glob" not in hook.read_text()
    (modes.root / "svc-api/.env").unlink()
    for command, blocked in (("du -ch /usr/lib/**/*.so", False), ("cat svc-api/.e*", True)):
        start = time.monotonic()
        proc = modes.hook("env_guard.py", {"tool_name": "Bash", "tool_input": {"command": command},
                                           "cwd": str(modes.root)})
        assert time.monotonic() - start < 2
        assert proc.returncode == (2 if blocked else 0), (command, proc.stderr)


def test_block_message_names_repo_and_mode(modes):
    set_modes(modes, "A")
    proc = modes.hook("env_guard.py", {"tool_name": "Read", "tool_input": {"file_path": str(modes.root / "svc-web/.env")}})
    assert proc.returncode == 2 and "`web`" in proc.stderr and "`local`" in proc.stderr
    assert "svc-web/.env.local" in proc.stderr
    proc = modes.hook("env_guard.py", {"tool_name": "Bash", "tool_input": {"command": "cd svc-api && cat .env"}})
    assert proc.returncode == 2 and "strictest" in proc.stderr


def test_local_env_file_must_be_gitignored(modes):
    set_modes(modes, "A")
    (modes.root / "svc-web/.gitignore").write_text(".env\n")
    for tool in ("Read", "Write"):
        proc = modes.hook("env_guard.py", {"tool_name": tool,
                                           "tool_input": {"file_path": str(modes.root / "svc-web/.env.local")}})
        assert proc.returncode == 2 and ".gitignore" in proc.stderr


def test_invalid_mode_in_hand_edited_config_counts_as_forbidden(modes):
    cfg = json.loads(modes.read(".claude/angon.config.json"))
    cfg["env"] = {"access": "open"}
    (modes.root / ".claude/angon.config.json").write_text(json.dumps(cfg))
    proc = modes.hook("env_guard.py", {"tool_name": "Bash", "tool_input": {"command": "env"}})
    assert proc.returncode == 2


@pytest.mark.parametrize("env,repo_mode", [
    ({"access": "open"}, None), ("allowed", None), ({"acces": "allowed"}, None), ({}, "yes")])
def test_env_access_validation(proj, env, repo_mode):
    cfg = json.loads(proj.read(".claude/angon.config.json"))
    cfg["env"] = env
    if repo_mode:
        cfg["repos"][0]["env_access"] = repo_mode
    draft = proj.root / "notes/draft.json"
    draft.parent.mkdir(exist_ok=True)
    draft.write_text(json.dumps(cfg))
    proc = proj.angon("apply-config", str(draft), check=False)
    assert proc.returncode == 1 and "forbidden" in proc.stderr, proc.stderr


def test_env_deny_rules_follow_modes(proj):
    assert json.loads(proj.read(".claude/settings.json"))["permissions"]["deny"] == ["Read(./**/.env)"]
    set_modes(proj, "A")
    proj.angon("render")
    deny = json.loads(proj.read(".claude/settings.json"))["permissions"]["deny"]
    assert "Read(./**/.env)" not in deny and "Read(./svc-api/**/.env)" not in deny
    assert "Read(./svc-web/**/.env)" in deny


def test_env_access_list_rendered(proj):
    claude = proj.read("CLAUDE.md")
    assert "- Env access: `forbidden` for the project and every repo" in claude and "  - `local`:" not in claude
    set_modes(proj, "A")
    proj.angon("render")
    claude = proj.read("CLAUDE.md")
    assert "`svc-api/` `allowed`, `svc-web/` `local`." in claude
    assert "  - `allowed`: the repo's env files" in claude and "  - `local`: only the repo's" in claude


def test_envrun_layers_env_local(proj):
    (proj.root / "svc-api/.env").write_text("X=base\nY=only-base\n")
    probe = [sys.executable, "-c", "import os; print(os.environ['X'], os.environ['Y'])"]
    assert envrun(proj, "api", "--", *probe).stdout.strip() == "base only-base"
    (proj.root / "svc-api/.env.local").write_text("X=local\nZ=1\n")
    assert envrun(proj, "api", "--", *probe).stdout.strip() == "local only-base"
    names = envrun(proj, "--names", "api").stdout
    assert "Z=<set> (.env.local)" in names and "local" not in names.replace(".env.local", "")
