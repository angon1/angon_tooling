import json
import os
import stat
import subprocess
import sys

import pytest

from conftest import TWO_REPOS, git_repo


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {".env.example": "DATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\n"})
    git_repo(project.root / "svc-web")
    project.config(modules=["core", "env"], repos=TWO_REPOS)
    project.angon("render")
    return project


def envrun(proj, *args, check=True):
    proc = subprocess.run([str(proj.root / ".claude/angon/bin/envrun"), *args], capture_output=True, text=True)
    if check and proc.returncode not in (0, 1):
        raise AssertionError(proc.stderr)
    return proc


def test_render_creates_private_envs_dir(proj):
    assert stat.S_IMODE(os.stat(proj.root / "envs").st_mode) == 0o700


def test_sync_check_names_and_run(proj):
    assert envrun(proj, "--check", "api").returncode == 1               # nothing defined yet
    out = envrun(proj, "--sync", "api").stdout
    assert "DATABASE_URL" in out and "API_KEY" in out
    f = proj.root / "envs/api.env"
    assert stat.S_IMODE(os.stat(f).st_mode) == 0o600
    f.write_text(f.read_text().replace("API_KEY=", "API_KEY='s3cret value'"))
    (proj.root / "envs/shared.env").write_text("export SHARED=1  # comment\n")
    assert envrun(proj, "--check", "svc-api").returncode == 0           # repo name works as alias
    names = envrun(proj, "--names", "api").stdout
    assert "API_KEY=<set>" in names and "s3cret" not in names
    run = envrun(proj, "api", "--", sys.executable, "-c",
                 "import os; print(os.environ['API_KEY'] == 's3cret value', os.environ['SHARED'])").stdout
    assert run.strip() == "True 1"
    assert "export API_KEY='s3cret value'" in envrun(proj, "--export", "api").stdout
    assert envrun(proj, "nope", "--", "true", check=False).returncode == 2


def test_sync_fills_empty_names_and_keeps_set_values(proj):
    f = proj.root / "envs/api.env"
    f.write_text("# from the setup script\nDATABASE_URL=\nAPI_KEY=\nOWN=x\n")
    out = envrun(proj, "--sync", "api").stdout
    assert "filled empty ['DATABASE_URL']" in out and "added nothing" in out
    assert f.read_text() == "# from the setup script\nDATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\nOWN=x\n"
    f.write_text("DATABASE_URL=postgresql://real/db\n")
    envrun(proj, "--sync", "api")
    assert f.read_text().startswith("DATABASE_URL=postgresql://real/db\n")


def test_sync_database_alias_uses_owner_repo_example(project):
    git_repo(project.root / "svc-api", {".env.example": "DATABASE_URL=postgresql://u:p@localhost:5432/dev\nAPI_KEY=k\n"})
    git_repo(project.root / "svc-web")
    project.config(modules=["core", "env", "db"], repos=TWO_REPOS, databases={
        "local": {"engine": "postgres", "env_alias": "db_local", "local": True, "access": "read_write",
                  "url_env": "DATABASE_URL", "owner_repo": "api"}})
    project.angon("render")
    out = envrun(project, "--sync", "db_local").stdout
    assert "added ['DATABASE_URL']" in out
    assert "DATABASE_URL=postgresql://u:p@localhost:5432/dev" in (project.root / "envs/db_local.env").read_text()
    assert "API_KEY" not in (project.root / "envs/db_local.env").read_text()


@pytest.mark.parametrize("tool,inp,blocked", [
    ("Read", {"file_path": "PROJECT/envs/api.env"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.env"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.env.local"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/prod.env"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.env.example"}, False),
    ("Read", {"file_path": "PROJECT/svc-api/app/environment.py"}, False),
    ("Write", {"file_path": "PROJECT/envs/x.env"}, True),
    ("Grep", {"pattern": "KEY", "path": "envs"}, True),
    ("Grep", {"pattern": "KEY", "glob": "*.env"}, True),
    ("Grep", {"pattern": "KEY", "glob": "*.py"}, False),
    ("Glob", {"pattern": "**/.env"}, True),
    ("Bash", {"command": "cat envs/api.env"}, True),
    ("Bash", {"command": "source svc-api/.env && pytest"}, True),
    ("Bash", {"command": "grep KEY .env"}, True),
    ("Bash", {"command": "cp svc-api/.env.example svc-api/.env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- uv run pytest"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun --names api"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun --export api"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- printenv"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- pytest && cat envs/api.env"}, True),
    ("Bash", {"command": "cat svc-api/.env.example"}, False),
    ("Bash", {"command": "uv run pytest --envfile-free tests/"}, False),
    ("Bash", {"command": "python -m venv .venv && ls environment/"}, False),
    # false positives seen in playground (feedback 2026-10-01): mentions are not paths
    ("Bash", {"command": "cat >> notes/angon_feedback.md <<'EOF'\n- envs/ and .env files are blocked\nEOF"}, False),
    ("Bash", {"command": "python3 .claude/angon/bin/tasks.py new --slug x --description \"copy .env.example to .env\""}, False),
    ("Bash", {"command": "grep -rn import.meta.env svc-web/src"}, False),
    ("Bash", {"command": "grep -rn '\\.env' svc-api --include=*.py"}, False),
    ("Bash", {"command": "rg -e 'process.env' svc-web"}, False),
    ("Bash", {"command": "echo 'set DATABASE_URL in envs/db_local.env'"}, False),
    # still blocked
    ("Bash", {"command": "echo X=1 >> svc-api/.env"}, True),
    ("Bash", {"command": "cat < envs/api.env"}, True),
    ("Bash", {"command": "ls envs"}, True),
    ("Bash", {"command": "sh -c 'cat svc-api/.env'"}, True),
    ("Bash", {"command": "cat > .env <<EOF\nA=1\nEOF"}, True),
    ("Bash", {"command": "grep KEY svc-api/.env"}, True),
    ("Bash", {"command": "cat 'unbalanced .env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- cat envs/api.env"}, True),
    ("Bash", {"command": "docker compose --env-file=svc-api/.env up"}, True),
])
def test_env_guard(proj, tool, inp, blocked):
    inp = {k: v.replace("PROJECT", str(proj.root)) for k, v in inp.items()}
    proc = proj.hook("env_guard.py", {"tool_name": tool, "tool_input": inp})
    assert proc.returncode == (2 if blocked else 0), (inp, proc.stderr)


def test_settings(proj):
    s = json.loads(proj.read(".claude/settings.json"))
    assert "Read(./envs/**)" in s["permissions"]["deny"]
    env_hook = [h for h in s["hooks"]["PreToolUse"] if "env_guard.py" in h["hooks"][0]["command"]]
    assert env_hook[0]["matcher"].startswith("Bash|Read")
