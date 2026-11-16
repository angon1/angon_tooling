import json
import os
import stat
import subprocess
import sys

import pytest

from conftest import TWO_REPOS, git_repo


@pytest.fixture
def proj(project):
    git_repo(project.root / "svc-api", {".env.example": "DATABASE_URL=postgresql://localhost/dev\nAPI_KEY=\n",
                                        ".gitignore": ".env\n"})
    git_repo(project.root / "svc-web")
    project.config(modules=["core", "env"], repos=TWO_REPOS,
                   system_env={"qa_db_url": "QA_DB_URL", "maps_key": "MAPS_API_KEY"})
    project.angon("render")
    return project


def envrun(proj, *args, check=True, env=None):
    proc = subprocess.run([str(proj.root / ".claude/angon/bin/envrun"), *args], capture_output=True, text=True,
                          env={**os.environ, **(env or {})})
    if check and proc.returncode not in (0, 1):
        raise AssertionError(proc.stderr)
    return proc


def test_no_envs_dir_and_system_env_in_claude_md(proj):
    assert not proj.exists("envs")
    claude = proj.read("CLAUDE.md")
    assert "- `qa_db_url` → `QA_DB_URL`" in claude and "envs/" not in claude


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


@pytest.mark.parametrize("tool,inp,blocked", [
    ("Read", {"file_path": "PROJECT/svc-api/.env"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.env.local"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/prod.env"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.env.example"}, False),
    ("Read", {"file_path": "PROJECT/svc-api/app/environment.py"}, False),
    ("Write", {"file_path": "PROJECT/svc-api/x.env"}, True),
    ("Grep", {"pattern": "KEY", "glob": "*.env"}, True),
    ("Grep", {"pattern": "KEY", "glob": "*.py"}, False),
    ("Glob", {"pattern": "**/.env"}, True),
    ("Bash", {"command": "cat svc-api/.env"}, True),
    ("Bash", {"command": "source svc-api/.env && pytest"}, True),
    ("Bash", {"command": "grep KEY .env"}, True),
    ("Bash", {"command": "cp svc-api/.env.example svc-api/.env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- uv run pytest"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun --names api"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- printenv"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- pytest && cat svc-api/.env"}, True),
    ("Bash", {"command": "cat svc-api/.env.example"}, False),
    ("Bash", {"command": "uv run pytest --envfile-free tests/"}, False),
    ("Bash", {"command": "python -m venv .venv && ls environment/"}, False),
    # false positives seen in playground (feedback 2026-10-01): mentions are not paths
    ("Bash", {"command": "cat >> notes/angon_feedback.md <<'EOF'\n- envs/ and .env files are blocked\nEOF"}, False),
    ("Bash", {"command": "python3 .claude/angon/bin/tasks.py new --slug x --description \"copy .env.example to .env\""}, False),
    ("Bash", {"command": "grep -rn import.meta.env svc-web/src"}, False),
    ("Bash", {"command": "grep -rn '\\.env' svc-api --include=*.py"}, False),
    ("Bash", {"command": "rg -e 'process.env' svc-web"}, False),
    ("Bash", {"command": "echo 'set DATABASE_URL in svc-api/.env'"}, False),
    # naming a path is not reading it (feedback 2026-10-05)
    ("Bash", {"command": "python3 .claude/angon/bin/tasks.py update 3 --touch svc-api/.env svc-api/.env.example"}, False),
    ("Bash", {"command": "ls -la svc-api/.env && test -f svc-infra/.env"}, False),
    ("Bash", {"command": "git -C svc-api check-ignore -q .env"}, False),
    ("Bash", {"command": "git -C svc-api status --short .env"}, False),
    ("Bash", {"command": "ls svc-api/.env > out.txt && cat svc-api/.env"}, True),
    ("Bash", {"command": "git -C svc-api show HEAD:.env"}, True),
    ("Bash", {"command": "python3 read.py svc-api/.env"}, True),
    # still blocked
    ("Bash", {"command": "echo X=1 >> svc-api/.env"}, True),
    ("Bash", {"command": "cat < svc-api/.env"}, True),
    ("Bash", {"command": "sh -c 'cat svc-api/.env'"}, True),
    ("Bash", {"command": "cat > .env <<EOF\nA=1\nEOF"}, True),
    ("Bash", {"command": "grep KEY svc-api/.env"}, True),
    ("Bash", {"command": "cat 'unbalanced .env"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- cat svc-api/.env"}, True),
    # the system env holds remote secrets: no dumps, no printing a mapped variable
    ("Bash", {"command": "env"}, True),
    ("Bash", {"command": "env | grep QA"}, True),
    ("Bash", {"command": "printenv"}, True),
    ("Bash", {"command": "printenv QA_DB_URL"}, True),
    ("Bash", {"command": "echo \"$QA_DB_URL\""}, True),
    ("Bash", {"command": "printf '%s' ${MAPS_API_KEY}"}, True),
    ("Bash", {"command": "export -p"}, True),
    ("Bash", {"command": "set"}, True),
    ("Bash", {"command": "set -euo pipefail; echo ok"}, False),
    ("Bash", {"command": "export FOO=1 && env FOO=2 python3 -c 'pass'"}, False),
    ("Bash", {"command": "printenv HOME"}, False),
    ("Bash", {"command": "echo $HOME"}, False),
    ("Bash", {"command": "curl -fsS -H \"X-Api-Key: $MAPS_API_KEY\" https://maps.example.com/q"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun --system"}, False),
    ("Bash", {"command": "docker compose --env-file=svc-api/.env up"}, True),
    # F8 (task 0028): compose prints resolved values; repo .env names under envrun; .envrc; /proc/*/environ
    ("Bash", {"command": ".claude/angon/bin/envrun api -- docker compose config"}, True),
    ("Bash", {"command": "docker compose config"}, True),
    ("Bash", {"command": "docker-compose -f a.yml config"}, True),
    ("Bash", {"command": "docker compose convert"}, True),
    ("Bash", {"command": "docker compose config --services"}, False),
    ("Bash", {"command": "docker compose up -d"}, False),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- sh -c 'echo $API_KEY'"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- bash -c 'printf %s \"$DATABASE_URL\"'"}, True),
    ("Bash", {"command": ".claude/angon/bin/envrun api -- sh -c 'curl -H \"X-Key: $API_KEY\" http://localhost'"},
     False),
    ("Bash", {"command": ".claude/angon/bin/envrun web -- sh -c 'echo $API_KEY'"}, False),
    ("Bash", {"command": "cat .envrc"}, True),
    ("Read", {"file_path": "PROJECT/svc-api/.envrc"}, True),
    ("Bash", {"command": "cat /proc/self/environ"}, True),
    ("Bash", {"command": "tr '\\0' '\\n' < /proc/1234/environ"}, True),
    ("Read", {"file_path": "/proc/self/environ"}, True),
    ("Grep", {"pattern": "KEY", "path": "/proc/self/environ"}, True),
    # glob words (task 0049): the shell expands them, so they count when they can hit an env file
    ("Bash", {"command": "cat svc-*/.env"}, True),
    ("Bash", {"command": "cat */.env"}, True),
    ("Bash", {"command": "cat svc-api/.e*"}, True),
    ("Bash", {"command": "head **/.env*"}, True),
    ("Bash", {"command": "cat svc-api/.env[.]local"}, True),   # nothing matches yet: lexical check
    ("Bash", {"command": "cat svc-api/.env.l*"}, True),
    ("Bash", {"command": "cat svc-api/.env?"}, False),         # `.env?` names no env file
    ("Bash", {"command": "cat svc-api/*.env"}, True),
    ("Bash", {"command": "cat svc-api/.env.exam*"}, False),
    ("Bash", {"command": "ls svc-api/.e*"}, False),
    ("Bash", {"command": "ls *.py"}, False),
    ("Bash", {"command": "cat *.md"}, False),
    ("Bash", {"command": "grep -r foo svc-api/*"}, False),
    ("Bash", {"command": "grep -r foo src/*.env.example"}, False),
    # task 0050: judged by name only, no filesystem expansion
    ("Bash", {"command": "du -ch /usr/lib/**/*.so"}, False),
    ("Bash", {"command": "grep -l foo **/*.ts"}, False),
    ("Bash", {"command": "wc -l src/**/*"}, False),
    ("Bash", {"command": "cat ~/.e*"}, True),                    # outside the repos: project default
    ("Glob", {"pattern": "**/.env*"}, True),
    ("Bash", {"command": "ls /proc/self/"}, False),
])
def test_env_guard(proj, tool, inp, blocked):
    (proj.root / "svc-api/.env").write_text("DATABASE_URL=postgresql://localhost/dev\nexport API_KEY=x\n")
    inp = {k: v.replace("PROJECT", str(proj.root)) for k, v in inp.items()}
    proc = proj.hook("env_guard.py", {"tool_name": tool, "tool_input": inp})
    assert proc.returncode == (2 if blocked else 0), (inp, proc.stderr)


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


@pytest.mark.parametrize("cfg,tool,inp,cwd,blocked", [
    # A: api allowed
    ("A", "Read", {"file_path": "PROJECT/svc-api/.env"}, "", False),
    ("A", "Edit", {"file_path": "PROJECT/svc-api/.env"}, "", False),
    ("A", "Bash", {"command": "cat svc-api/.env.production"}, "", False),
    ("A", "Bash", {"command": ".claude/angon/bin/envrun api -- sh -c 'echo $API_KEY'"}, "", False),
    ("A", "Bash", {"command": ".claude/angon/bin/envrun api -- env"}, "", True),   # process env: default forbidden
    ("A", "Bash", {"command": "env"}, "", True),
    ("A", "Bash", {"command": "cat .env"}, "svc-api", False),                      # event cwd is the base
    ("A", "Bash", {"command": "git -C svc-api show HEAD:.env"}, "", False),        # -C is the base
    ("A", "Grep", {"pattern": "KEY", "glob": "*.env", "path": "PROJECT/svc-api"}, "", False),
    ("A", "Grep", {"pattern": "KEY", "glob": "*.env"}, "", True),                  # spans repos: strictest
    ("A", "Bash", {"command": "cat svc-api/.e*"}, "", False),
    ("A", "Bash", {"command": "cat svc-api/.env*"}, "", False),
    ("A", "Bash", {"command": "cat svc-*/.env"}, "", True),                        # glob in the dir: strictest
    ("A", "Bash", {"command": "cd ../svc-web && cat .en*"}, "svc-api", True),      # cd + relative glob: strictest
    ("A", "Bash", {"command": "cd ../svc-web && cat .e[n]v"}, "svc-api", True),
    ("A", "Bash", {"command": "cat .en*"}, "svc-api", False),                      # no cd: the cwd's repo
    ("A", "Bash", {"command": "cat svc-web/.env.l*"}, "", True),                   # local: name .env.local literally
    ("B", "Bash", {"command": "cat */.env"}, "", True),                            # glob in the dir: strictest
    ("B", "Bash", {"command": "cat .e*"}, "", False),                              # outside repos: default allowed
    ("A", "Bash", {"command": "cat svc-web/.e*"}, "", True),
    # task 0051: a literal `.env` in the glob's name makes it an env glob (.env.prod*, prod*.env ...)
    ("A", "Bash", {"command": "cat svc-web/.env.prod*"}, "", True),
    ("A", "Bash", {"command": "cat svc-web/.env.p*"}, "", True),
    ("A", "Bash", {"command": "cat svc-web/.env.[dp]*"}, "", True),
    ("A", "Bash", {"command": "cat svc-web/prod*.env"}, "", True),
    ("A", "Bash", {"command": "cd ../svc-web && cat .env.prod*"}, "svc-api", True),
    ("A", "Bash", {"command": "cat svc-api/.env.prod*"}, "", False),               # allowed repo
    ("A", "Bash", {"command": "cat svc-api/prod*.env"}, "", False),
    ("A", "Bash", {"command": "cat svc-web/.env.prod*.example"}, "", False),       # example suffix still passes
    ("A", "Bash", {"command": "cat svc-web/*.env.example"}, "", False),
    ("C", "Bash", {"command": "cat */.env"}, "", False),
    ("C", "Bash", {"command": "cat svc-api/.env.l*"}, "", False),
    # A: web local
    ("A", "Read", {"file_path": "PROJECT/svc-web/.env.local"}, "", False),
    ("A", "Write", {"file_path": "PROJECT/svc-web/.env.local"}, "", False),
    ("A", "Bash", {"command": "echo A=1 >> svc-web/.env.local"}, "", False),
    ("A", "Read", {"file_path": "PROJECT/svc-web/.env"}, "", True),
    ("A", "Read", {"file_path": "PROJECT/svc-web/.env.production"}, "", True),
    ("A", "Read", {"file_path": "PROJECT/svc-web/sub/.env.local"}, "", True),      # top level only
    ("A", "Bash", {"command": "cp svc-web/.env svc-web/.env.local"}, "", True),
    ("A", "Bash", {"command": ".claude/angon/bin/envrun web -- sh -c 'echo $WEB_KEY'"}, "", True),
    # A: outside repos, cd, unparseable, compose
    ("A", "Read", {"file_path": "PROJECT/.env"}, "", True),
    ("A", "Bash", {"command": "cd svc-api && cat .env"}, "", True),                # cd: strictest
    ("A", "Bash", {"command": "cd svc-api && cat PROJECT/svc-api/.env"}, "", False),  # absolute path is placed
    ("A", "Bash", {"command": "cat 'unbalanced svc-api/.env"}, "", True),
    ("A", "Bash", {"command": "docker compose config"}, "svc-api", False),
    ("A", "Bash", {"command": "docker compose config"}, "", True),
    # B: default allowed, api forbidden
    ("B", "Bash", {"command": "env"}, "", False),
    ("B", "Bash", {"command": "echo \"$QA_DB_URL\""}, "", False),
    ("B", "Bash", {"command": "printenv QA_DB_URL"}, "", False),
    ("B", "Bash", {"command": "cat /proc/self/environ"}, "", False),
    ("B", "Read", {"file_path": "PROJECT/.env"}, "", False),
    ("B", "Read", {"file_path": "PROJECT/svc-web/.env"}, "", False),
    ("B", "Bash", {"command": "cat svc-api/.env"}, "", True),
    ("B", "Bash", {"command": "cd svc-api && cat .env"}, "", True),                # the cd fallback
    ("B", "Bash", {"command": "cd svc-web && cat .env"}, "", True),
    ("B", "Bash", {"command": ".claude/angon/bin/envrun api -- env"}, "", True),
    ("B", "Bash", {"command": ".claude/angon/bin/envrun api -- sh -c 'echo $API_KEY'"}, "", True),
    ("B", "Glob", {"pattern": "**/.env"}, "", True),
    # C: all allowed
    ("C", "Bash", {"command": "cd svc-api && cat .env"}, "", False),
    ("C", "Glob", {"pattern": "**/.env"}, "", False),
    ("C", "Bash", {"command": ".claude/angon/bin/envrun api -- env"}, "", False),
])
def test_env_guard_modes(modes, cfg, tool, inp, cwd, blocked):
    set_modes(modes, cfg)
    inp = {k: v.replace("PROJECT", str(modes.root)) for k, v in inp.items()}
    event = {"tool_name": tool, "tool_input": inp, "cwd": str(modes.root / cwd)}
    proc = modes.hook("env_guard.py", event)
    assert proc.returncode == (2 if blocked else 0), (cfg, inp, proc.stderr)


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
    assert "- Project default (`env.access`): `forbidden`" in claude
    set_modes(proj, "A")
    proj.angon("render")
    claude = proj.read("CLAUDE.md")
    assert "- `svc-api/` (api): `allowed`" in claude and "- `svc-web/` (web): `local`" in claude


def test_envrun_layers_env_local(proj):
    (proj.root / "svc-api/.env").write_text("X=base\nY=only-base\n")
    probe = [sys.executable, "-c", "import os; print(os.environ['X'], os.environ['Y'])"]
    assert envrun(proj, "api", "--", *probe).stdout.strip() == "base only-base"
    (proj.root / "svc-api/.env.local").write_text("X=local\nZ=1\n")
    assert envrun(proj, "api", "--", *probe).stdout.strip() == "local only-base"
    names = envrun(proj, "--names", "api").stdout
    assert "Z=<set> (.env.local)" in names and "local" not in names.replace(".env.local", "")
